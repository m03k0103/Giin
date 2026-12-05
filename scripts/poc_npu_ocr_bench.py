# -*- coding: utf-8 -*-
"""Phase 1 PoC benchmark: ndlocr-lite (DEIM + PARSEQ) on ORT CPU vs OpenVINO CPU/GPU/NPU."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import difflib
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import json

import cv2
import numpy as np
import onnxruntime as ort
import openvino as ov
import psutil
import pypdfium2 as pdfium
import yaml
from PIL import Image, ImageDraw, ImageFont

# Windows環境におけるコンソール文字化け（CP932 / UTF-8）対策
if sys.platform == "win32":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.extractor import (
    _clean_parseq_tail_loops,
    _has_dark_ink,
    _is_ocr_hallucination,
    _split_horizontal_text_bands,
    detect_table_cells,
    remove_dashed_vertical_lines,
)

DEFAULT_PDF = Path(r"D:\dev\Giin\seijishikin_reports\SS20251128\pdfs\001010_0026.pdf")
DEFAULT_CACHE_DIR = REPO_ROOT / ".ov_cache"
DEFAULT_OUT_JSON = Path(
    r"C:\Users\m03k0\.gemini\antigravity\brain\a183d8a9-595e-4816-b5a3-d5624020ac96\scratch\poc_npu_ocr_bench_result.json"
)

PARSEQ_SPECS: Dict[str, Tuple[str, int]] = {
    "rec30": ("parseq-ndl-24x256-30-tiny-499epoch-261124.onnx", 256),
    "rec50": ("parseq-ndl-24x384-50-tiny-278epoch-261124.onnx", 384),
    "rec100": ("parseq-ndl-24x768-100-tiny-153epoch-261124.onnx", 768),
}
DEIM_MODEL_NAME = "deim-s-1024x1024-261124.onnx"

_DEIM_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_DEIM_INV_STD = np.reciprocal(np.array([0.229, 0.224, 0.225], dtype=np.float32))


def resolve_ndlocr_paths(explicit_model_dir: Optional[str]) -> Tuple[Path, Path]:
    """Locate ndlocr-lite ONNX model directory and NDLmoji.yaml."""
    candidates: List[Path] = []
    if explicit_model_dir:
        candidates.append(Path(explicit_model_dir))
    candidates.extend(
        [
            REPO_ROOT / ".venv" / "Lib" / "site-packages" / "model",
            REPO_ROOT / ".venv_npu" / "Lib" / "site-packages" / "model",
        ]
    )
    try:
        from model_download import model_cache_dir

        candidates.append(model_cache_dir())
    except Exception:
        pass
    try:
        import ocr as ndl_ocr

        candidates.append(Path(ndl_ocr.__file__).resolve().parent / "model")
    except Exception:
        pass

    model_dir: Optional[Path] = None
    for cand in candidates:
        if (cand / DEIM_MODEL_NAME).is_file():
            model_dir = cand
            break
    if model_dir is None:
        raise FileNotFoundError(f"Could not locate {DEIM_MODEL_NAME} in {candidates}")

    yaml_candidates = [
        model_dir.parent / "config" / "NDLmoji.yaml",
        REPO_ROOT / ".venv" / "Lib" / "site-packages" / "config" / "NDLmoji.yaml",
        REPO_ROOT / ".venv_npu" / "Lib" / "site-packages" / "config" / "NDLmoji.yaml",
    ]
    moji_yaml: Optional[Path] = None
    for ycand in yaml_candidates:
        if ycand.is_file():
            moji_yaml = ycand
            break
    if moji_yaml is None:
        raise FileNotFoundError(f"Could not locate NDLmoji.yaml in {yaml_candidates}")
    return model_dir, moji_yaml


def load_charlist(moji_yaml: Path) -> List[str]:
    with moji_yaml.open("r", encoding="utf-8") as f:
        obj = yaml.safe_load(f)
    return list(obj["model"]["charset_train"])


def preprocess_parseq(img_bgr: np.ndarray, input_width: int, input_height: int = 24) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    if h > w * 0.8:
        img_bgr = cv2.rotate(img_bgr, cv2.ROTATE_90_COUNTERCLOCKWISE)
    resized = cv2.resize(img_bgr, (input_width, input_height), interpolation=cv2.INTER_LINEAR)
    input_image = np.ascontiguousarray(resized[:, :, ::-1]).astype(np.float32)
    input_image /= 127.5
    input_image -= 1.0
    input_image = input_image.transpose(2, 0, 1)
    return np.ascontiguousarray(input_image[np.newaxis, :, :, :])


def preprocess_deim(img_bgr: np.ndarray, input_size: int = 800) -> Tuple[np.ndarray, np.ndarray]:
    img_rgb = img_bgr[:, :, ::-1]
    max_wh = max(img_rgb.shape[0], img_rgb.shape[1])
    padded = np.zeros((max_wh, max_wh, 3), dtype=np.uint8)
    padded[: img_rgb.shape[0], : img_rgb.shape[1], :] = img_rgb
    pil_resized = Image.fromarray(padded).resize((input_size, input_size))
    arr = np.asarray(pil_resized, dtype=np.float32)
    arr *= np.float32(1.0 / 255.0)
    arr -= _DEIM_MEAN
    arr *= _DEIM_INV_STD
    tensor = np.ascontiguousarray(arr.transpose(2, 0, 1)[np.newaxis, :, :, :])
    orig_target_sizes = np.array([[input_size, input_size]], dtype=np.int64)
    return tensor, orig_target_sizes


def decode_parseq_logits(logits_3d: np.ndarray, charlist: Sequence[str]) -> Tuple[str, float]:
    """Decode PARSEQ output logits [1, seq, vocab] into cleaned text and confidence."""
    logits = logits_3d[0]
    indices = np.argmax(logits, axis=1)
    stop_idx = np.where(indices == 0)[0]
    end_pos = int(stop_idx[0]) if stop_idx.size > 0 else len(indices)
    if end_pos == 0:
        return "", 1.0

    sub_logits = logits[:end_pos]
    shifted = sub_logits - np.max(sub_logits, axis=1, keepdims=True)
    exp_vals = np.exp(shifted)
    probs = exp_vals / np.sum(exp_vals, axis=1, keepdims=True)
    token_probs = probs[np.arange(end_pos), indices[:end_pos]]
    mean_conf = float(np.mean(token_probs))

    resval = indices[:end_pos].tolist()
    resstr = "".join(charlist[i - 1] for i in resval)
    for punct in ("、", "。"):
        resstr = resstr.replace(f" {punct}", punct).replace(f"{punct} ", punct)
    raw_txt = resstr.strip()
    if _is_ocr_hallucination(raw_txt, mean_conf):
        return "", 1.0
    txt = _clean_parseq_tail_loops(raw_txt)
    if not txt or _is_ocr_hallucination(txt, mean_conf):
        return "", 1.0
    return txt, mean_conf


def count_deim_detections(outputs: Sequence[np.ndarray], conf_threshold: float = 0.25) -> int:
    """Count detections above threshold from DEIM outputs."""
    if len(outputs) >= 3:
        scores = np.asarray(outputs[2]).reshape(-1)
        return int(np.sum(scores > conf_threshold))
    return 0


def build_synthetic_table_pages() -> List[Tuple[str, np.ndarray]]:
    """Create 2 synthetic ruled table images equivalent to testing/test_pipeline_batch.py."""
    font_path = r"C:\Windows\Fonts\msgothic.ttc"
    if not os.path.isfile(font_path):
        return []
    font = ImageFont.truetype(font_path, 34)
    pages_spec = [
        (
            "synthetic_p1",
            [
                ["年月日", "支出の目的", "氏名", "金額"],
                ["令和7年5月1日", "会議費", "山田商事", "100,000円"],
                ["令和7年5月2日", "印刷費", "鈴木印刷", "50,000円"],
                ["合計", "", "", "150,000円"],
            ],
        ),
        (
            "synthetic_p2",
            [
                ["年月日", "支出の目的", "氏名", "金額"],
                ["令和7年6月10日", "事務用品費", "東京文具", "30,000円"],
                ["合計", "", "", "30,000円"],
            ],
        ),
    ]
    out: List[Tuple[str, np.ndarray]] = []
    for label, rows_text in pages_spec:
        w, h = 1600, 900
        img = Image.new("RGB", (w, h), "white")
        draw = ImageDraw.Draw(img)
        col_xs = [60, 340, 860, 1220, 1540]
        row_ys = [80 + i * 110 for i in range(len(rows_text) + 1)]
        for y in row_ys:
            draw.line([(col_xs[0], y), (col_xs[-1], y)], fill="black", width=3)
        for x in col_xs:
            draw.line([(x, row_ys[0]), (x, row_ys[-1])], fill="black", width=3)
        for r_idx, row in enumerate(rows_text):
            y_top = row_ys[r_idx]
            for c_idx, cell_txt in enumerate(row):
                draw.text((col_xs[c_idx] + 18, y_top + 32), cell_txt, fill="black", font=font)
        img_bgr = np.ascontiguousarray(np.array(img)[:, :, ::-1])
        out.append((label, img_bgr))
    return out


def prepare_workload(
    pdf_path: Path,
    max_pages: int,
    dpi: int,
    include_synthetic: bool,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float]:
    """Render pages and extract identical DEIM + PARSEQ inputs once for fair comparison."""
    t0 = time.perf_counter()
    page_images: List[Tuple[str, np.ndarray]] = []

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        n_pages = min(max_pages, len(doc))
        for idx in range(n_pages):
            page = doc[idx]
            bitmap = page.render(scale=dpi / 72.0)
            pil_img = bitmap.to_pil().convert("RGB")
            img_bgr = np.ascontiguousarray(np.array(pil_img)[:, :, ::-1])
            page_images.append((f"pdf_p{idx + 1}", img_bgr))
    finally:
        doc.close()

    if include_synthetic:
        page_images.extend(build_synthetic_table_pages())

    deim_items: List[Dict[str, Any]] = []
    parseq_items: List[Dict[str, Any]] = []

    for page_label, img_bgr in page_images:
        deim_img, deim_sizes = preprocess_deim(img_bgr, input_size=800)
        deim_items.append(
            {
                "page_label": page_label,
                "images": deim_img,
                "orig_target_sizes": deim_sizes,
            }
        )

        cells_grid = detect_table_cells(img_bgr)
        if cells_grid and len(cells_grid) <= 80 and max(len(r) for r in cells_grid) <= 25:
            cell_idx = 0
            for r_idx, row_boxes in enumerate(cells_grid):
                for c_idx, (x1, y1, x2, y2) in enumerate(row_boxes):
                    cell_idx += 1
                    cell_bgr = img_bgr[y1:y2, x1:x2]
                    if not _has_dark_ink(cell_bgr):
                        continue
                    clean_cell = remove_dashed_vertical_lines(cell_bgr)
                    line_crops = _split_horizontal_text_bands(clean_cell)
                    for b_idx, crop in enumerate(line_crops):
                        ch, cw = crop.shape[:2]
                        aspect = cw / max(1.0, float(ch))
                        rec_key = "rec30" if aspect <= 14.0 else ("rec50" if aspect <= 24.0 else "rec100")
                        _, input_w = PARSEQ_SPECS[rec_key]
                        tensor = preprocess_parseq(crop, input_w, 24)
                        parseq_items.append(
                            {
                                "crop_id": f"{page_label}:r{r_idx}c{c_idx}b{b_idx}",
                                "page_label": page_label,
                                "rec_key": rec_key,
                                "tensor": tensor,
                            }
                        )

    prep_sec = time.perf_counter() - t0
    return deim_items, parseq_items, prep_sec


def _create_ort_session(onnx_path: str, single_thread: bool = True) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if single_thread:
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
    return ort.InferenceSession(onnx_path, opts, providers=["CPUExecutionProvider"])


def _cpu_pct_metrics(cpu_time_sec: float, wall_sec: float) -> Tuple[float, float]:
    wall = max(1e-6, wall_sec)
    proc_pct = (cpu_time_sec / wall) * 100.0
    logical_cores = max(1, os.cpu_count() or 1)
    sys_pct = proc_pct / logical_cores
    return round(proc_pct, 1), round(sys_pct, 1)


def run_ort_single(
    model_dir: Path,
    charlist: List[str],
    deim_items: List[Dict[str, Any]],
    parseq_items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    proc = psutil.Process()
    t_init0 = time.perf_counter()
    deim_sess = _create_ort_session(str(model_dir / DEIM_MODEL_NAME), single_thread=True)
    deim_in = [i.name for i in deim_sess.get_inputs()]
    deim_out = [o.name for o in deim_sess.get_outputs()]

    rec_sessions: Dict[str, Tuple[ort.InferenceSession, str, str]] = {}
    for key, (fname, _) in PARSEQ_SPECS.items():
        sess = _create_ort_session(str(model_dir / fname), single_thread=True)
        rec_sessions[key] = (sess, sess.get_inputs()[0].name, sess.get_outputs()[0].name)
    cold_init_sec = time.perf_counter() - t_init0

    cpu_t0 = proc.cpu_times()
    wall0 = time.perf_counter()

    t_deim0 = time.perf_counter()
    deim_counts: List[int] = []
    for item in deim_items:
        outs = deim_sess.run(
            deim_out,
            {deim_in[0]: item["images"], deim_in[1]: item["orig_target_sizes"]},
        )
        deim_counts.append(count_deim_detections(outs))
    deim_sec = time.perf_counter() - t_deim0

    t_par0 = time.perf_counter()
    texts: List[str] = []
    for item in parseq_items:
        sess, in_name, out_name = rec_sessions[item["rec_key"]]
        logits = sess.run([out_name], {in_name: item["tensor"]})[0]
        txt, _ = decode_parseq_logits(logits, charlist)
        texts.append(txt)
    parseq_sec = time.perf_counter() - t_par0

    wall_sec = time.perf_counter() - wall0
    cpu_t1 = proc.cpu_times()
    cpu_delta = (cpu_t1.user - cpu_t0.user) + (cpu_t1.system - cpu_t0.system)
    proc_pct, sys_pct = _cpu_pct_metrics(cpu_delta, wall_sec)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

    return {
        "name": "ort_cpu_1t",
        "label": "ORT CPU (1-thread 現行)",
        "cold_init_sec": round(cold_init_sec, 3),
        "warm_init_sec": None,
        "deim_sec": round(deim_sec, 3),
        "parseq_sec": round(parseq_sec, 3),
        "total_infer_sec": round(wall_sec, 3),
        "pages_per_min": round(len(deim_items) / max(1e-6, wall_sec) * 60.0, 2),
        "ms_per_crop": round((parseq_sec / max(1, len(parseq_items))) * 1000.0, 3),
        "cpu_proc_pct": proc_pct,
        "cpu_sys_pct": sys_pct,
        "rss_mb": rss_mb,
        "deim_counts": deim_counts,
        "texts": texts,
        "notes": "Baseline",
    }


def _ort_worker_chunk(args: Tuple[str, List[str], List[Dict[str, Any]], List[Dict[str, Any]]]) -> Dict[str, Any]:
    model_dir_str, charlist, deim_chunk, parseq_chunk = args
    model_dir = Path(model_dir_str)
    proc = psutil.Process()
    t0 = time.perf_counter()
    deim_sess = _create_ort_session(str(model_dir / DEIM_MODEL_NAME), single_thread=True)
    deim_in = [i.name for i in deim_sess.get_inputs()]
    deim_out = [o.name for o in deim_sess.get_outputs()]
    rec_sessions: Dict[str, Tuple[ort.InferenceSession, str, str]] = {}
    for key, (fname, _) in PARSEQ_SPECS.items():
        sess = _create_ort_session(str(model_dir / fname), single_thread=True)
        rec_sessions[key] = (sess, sess.get_inputs()[0].name, sess.get_outputs()[0].name)
    init_sec = time.perf_counter() - t0

    cpu0 = proc.cpu_times()
    t_deim0 = time.perf_counter()
    deim_res: List[Tuple[str, int]] = []
    for item in deim_chunk:
        outs = deim_sess.run(
            deim_out,
            {deim_in[0]: item["images"], deim_in[1]: item["orig_target_sizes"]},
        )
        deim_res.append((item["page_label"], count_deim_detections(outs)))
    deim_sec = time.perf_counter() - t_deim0

    t_par0 = time.perf_counter()
    par_res: List[Tuple[int, str]] = []
    for item in parseq_chunk:
        sess, in_name, out_name = rec_sessions[item["rec_key"]]
        logits = sess.run([out_name], {in_name: item["tensor"]})[0]
        txt, _ = decode_parseq_logits(logits, charlist)
        par_res.append((item["idx"], txt))
    parseq_sec = time.perf_counter() - t_par0

    cpu1 = proc.cpu_times()
    cpu_delta = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    rss_mb = proc.memory_info().rss / (1024 * 1024)
    return {
        "init_sec": init_sec,
        "deim_sec": deim_sec,
        "parseq_sec": parseq_sec,
        "cpu_delta": cpu_delta,
        "rss_mb": rss_mb,
        "deim_res": deim_res,
        "par_res": par_res,
    }


def run_ort_parallel4(
    model_dir: Path,
    charlist: List[str],
    deim_items: List[Dict[str, Any]],
    parseq_items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    n_workers = 4
    indexed_parseq = [{**it, "idx": i} for i, it in enumerate(parseq_items)]
    deim_chunks = [deim_items[i::n_workers] for i in range(n_workers)]
    parseq_chunks = [indexed_parseq[i::n_workers] for i in range(n_workers)]
    tasks = [(str(model_dir), charlist, deim_chunks[i], parseq_chunks[i]) for i in range(n_workers)]

    wall0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=n_workers) as pool:
        results = list(pool.map(_ort_worker_chunk, tasks))
    total_wall_with_init = time.perf_counter() - wall0

    max_init = max(r["init_sec"] for r in results)
    max_deim = max(r["deim_sec"] for r in results)
    max_par = max(r["parseq_sec"] for r in results)
    infer_wall_approx = max(1e-6, total_wall_with_init - max_init)
    total_cpu_delta = sum(r["cpu_delta"] for r in results)
    total_rss_mb = round(sum(r["rss_mb"] for r in results), 1)
    proc_pct, sys_pct = _cpu_pct_metrics(total_cpu_delta, total_wall_with_init)

    texts_by_idx: Dict[int, str] = {}
    for r in results:
        for idx, txt in r["par_res"]:
            texts_by_idx[idx] = txt
    texts = [texts_by_idx[i] for i in range(len(parseq_items))]

    deim_map: Dict[str, int] = {}
    for r in results:
        for lbl, cnt in r["deim_res"]:
            deim_map[lbl] = cnt
    deim_counts = [deim_map[it["page_label"]] for it in deim_items]

    return {
        "name": "ort_cpu_4p",
        "label": "ORT CPU (4並列プロセス)",
        "cold_init_sec": round(max_init, 3),
        "warm_init_sec": None,
        "deim_sec": round(max_deim, 3),
        "parseq_sec": round(max_par, 3),
        "total_infer_sec": round(infer_wall_approx, 3),
        "total_with_spawn_sec": round(total_wall_with_init, 3),
        "pages_per_min": round(len(deim_items) / max(1e-6, total_wall_with_init) * 60.0, 2),
        "ms_per_crop": round((infer_wall_approx / max(1, len(parseq_items))) * 1000.0, 3),
        "cpu_proc_pct": proc_pct,
        "cpu_sys_pct": sys_pct,
        "rss_mb": total_rss_mb,
        "deim_counts": deim_counts,
        "texts": texts,
        "notes": f"ProcessPool(4), total_with_spawn={total_wall_with_init:.3f}s",
    }


def _compile_ov_deim(core: ov.Core, onnx_path: Path, device: str) -> ov.CompiledModel:
    model = core.read_model(str(onnx_path))
    model.reshape({"images": [1, 3, 800, 800], "orig_target_sizes": [1, 2]})
    return core.compile_model(model, device)


def _compile_ov_parseq(core: ov.Core, onnx_path: Path, device: str) -> ov.CompiledModel:
    model = core.read_model(str(onnx_path))
    return core.compile_model(model, device)


def run_openvino_variant(
    variant_name: str,
    label: str,
    deim_device: str,
    parseq_device: str,
    model_dir: Path,
    cache_root: Path,
    charlist: List[str],
    deim_items: List[Dict[str, Any]],
    parseq_items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    proc = psutil.Process()
    sub_cache = cache_root / variant_name
    if sub_cache.exists():
        shutil.rmtree(sub_cache, ignore_errors=True)
    sub_cache.mkdir(parents=True, exist_ok=True)

    notes_parts: List[str] = []

    # 1) Cold compile (empty cache)
    core_cold = ov.Core()
    core_cold.set_property({"CACHE_DIR": str(sub_cache)})

    t_cold0 = time.perf_counter()
    actual_deim_dev = deim_device
    try:
        deim_compiled = _compile_ov_deim(core_cold, model_dir / DEIM_MODEL_NAME, deim_device)
    except Exception as exc:
        err_msg = str(exc).splitlines()[0]
        notes_parts.append(f"DEIM({deim_device}) failed: {err_msg}")
        if deim_device == "NPU":
            try:
                actual_deim_dev = "HETERO:NPU,CPU"
                deim_compiled = _compile_ov_deim(core_cold, model_dir / DEIM_MODEL_NAME, actual_deim_dev)
                notes_parts.append("DEIM fallback -> HETERO:NPU,CPU")
            except Exception as exc2:
                notes_parts.append(f"DEIM(HETERO:NPU,CPU) failed: {str(exc2).splitlines()[0]}")
                actual_deim_dev = "CPU"
                deim_compiled = _compile_ov_deim(core_cold, model_dir / DEIM_MODEL_NAME, "CPU")
                notes_parts.append("DEIM fallback -> CPU")
        else:
            raise

    rec_compiled: Dict[str, ov.CompiledModel] = {}
    for key, (fname, _) in PARSEQ_SPECS.items():
        rec_compiled[key] = _compile_ov_parseq(core_cold, model_dir / fname, parseq_device)
    cold_init_sec = time.perf_counter() - t_cold0

    # 2) Warm load (from CACHE_DIR)
    del deim_compiled
    del rec_compiled
    del core_cold

    core_warm = ov.Core()
    core_warm.set_property({"CACHE_DIR": str(sub_cache)})
    t_warm0 = time.perf_counter()
    deim_compiled = _compile_ov_deim(core_warm, model_dir / DEIM_MODEL_NAME, actual_deim_dev)
    rec_compiled = {
        key: _compile_ov_parseq(core_warm, model_dir / fname, parseq_device)
        for key, (fname, _) in PARSEQ_SPECS.items()
    }
    warm_init_sec = time.perf_counter() - t_warm0

    deim_req = deim_compiled.create_infer_request()
    rec_reqs = {k: m.create_infer_request() for k, m in rec_compiled.items()}

    # Warm-up 1 call per model (excluded from timed loop)
    if deim_items:
        deim_req.infer(
            {
                "images": deim_items[0]["images"],
                "orig_target_sizes": deim_items[0]["orig_target_sizes"],
            }
        )
    for k, req in rec_reqs.items():
        _, w = PARSEQ_SPECS[k]
        req.infer(np.zeros((1, 3, 24, w), dtype=np.float32))

    # Timed inference
    cpu_t0 = proc.cpu_times()
    wall0 = time.perf_counter()

    t_deim0 = time.perf_counter()
    deim_counts: List[int] = []
    n_deim_outs = len(deim_compiled.outputs)
    for item in deim_items:
        deim_req.infer(
            {
                "images": item["images"],
                "orig_target_sizes": item["orig_target_sizes"],
            }
        )
        outs = [deim_req.get_output_tensor(i).data.copy() for i in range(n_deim_outs)]
        deim_counts.append(count_deim_detections(outs))
    deim_sec = time.perf_counter() - t_deim0

    t_par0 = time.perf_counter()
    texts: List[str] = []
    for item in parseq_items:
        req = rec_reqs[item["rec_key"]]
        req.infer(item["tensor"])
        logits = req.get_output_tensor(0).data
        txt, _ = decode_parseq_logits(logits, charlist)
        texts.append(txt)
    parseq_sec = time.perf_counter() - t_par0

    wall_sec = time.perf_counter() - wall0
    cpu_t1 = proc.cpu_times()
    cpu_delta = (cpu_t1.user - cpu_t0.user) + (cpu_t1.system - cpu_t0.system)
    proc_pct, sys_pct = _cpu_pct_metrics(cpu_delta, wall_sec)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

    return {
        "name": variant_name,
        "label": label,
        "deim_device_actual": actual_deim_dev,
        "parseq_device_actual": parseq_device,
        "cold_init_sec": round(cold_init_sec, 3),
        "warm_init_sec": round(warm_init_sec, 3),
        "deim_sec": round(deim_sec, 3),
        "parseq_sec": round(parseq_sec, 3),
        "total_infer_sec": round(wall_sec, 3),
        "pages_per_min": round(len(deim_items) / max(1e-6, wall_sec) * 60.0, 2),
        "ms_per_crop": round((parseq_sec / max(1, len(parseq_items))) * 1000.0, 3),
        "cpu_proc_pct": proc_pct,
        "cpu_sys_pct": sys_pct,
        "rss_mb": rss_mb,
        "deim_counts": deim_counts,
        "texts": texts,
        "notes": "; ".join(notes_parts) if notes_parts else f"DEIM={actual_deim_dev}, PARSEQ={parseq_device}",
    }


_NUM_CELL_RE = re.compile(r"\d{2,}")


def compare_with_baseline(
    baseline_texts: List[str],
    target_texts: List[str],
    parseq_items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    total = len(baseline_texts)
    if total == 0:
        return {
            "exact_match_rate": 100.0,
            "char_similarity_rate": 100.0,
            "numeric_exact_match_rate": 100.0,
            "numeric_total": 0,
            "diff_count": 0,
            "diff_samples": [],
        }

    exact = 0
    num_total = 0
    num_exact = 0
    diffs: List[Dict[str, Any]] = []
    sim_sum = 0.0

    for i, (b, t) in enumerate(zip(baseline_texts, target_texts)):
        if b == t:
            exact += 1
            sim_sum += 1.0
        else:
            sim_sum += difflib.SequenceMatcher(None, b, t).ratio()
            if len(diffs) < 30:
                diffs.append(
                    {
                        "crop_idx": i,
                        "crop_id": parseq_items[i]["crop_id"],
                        "rec_key": parseq_items[i]["rec_key"],
                        "baseline": b,
                        "target": t,
                    }
                )
        if _NUM_CELL_RE.search(b) or _NUM_CELL_RE.search(t):
            num_total += 1
            if b == t:
                num_exact += 1

    return {
        "exact_match_rate": round((exact / total) * 100.0, 2),
        "char_similarity_rate": round((sim_sum / total) * 100.0, 2),
        "numeric_exact_match_rate": round((num_exact / num_total) * 100.0, 2) if num_total else 100.0,
        "numeric_total": num_total,
        "diff_count": total - exact,
        "diff_samples": diffs,
    }


def resolve_igpu_device(core: ov.Core, avail_devices: Sequence[str]) -> Optional[str]:
    """Select the Intel integrated GPU device ID (handles multi-GPU systems with GPU.0 / GPU.1)."""
    if "GPU" in avail_devices:
        return "GPU"
    gpu_devs = [d for d in avail_devices if d.startswith("GPU")]
    for d in gpu_devs:
        try:
            full_name = str(core.get_property(d, "FULL_DEVICE_NAME"))
            if "Intel" in full_name:
                return d
        except Exception:
            pass
    return gpu_devs[0] if gpu_devs else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 1 PoC: ndlocr-lite CPU vs iGPU vs NPU benchmark")
    parser.add_argument("--pdf", default=str(DEFAULT_PDF), help="Target PDF path")
    parser.add_argument("--pages", type=int, default=10, help="Number of pages from PDF start")
    parser.add_argument("--dpi", type=int, default=300, help="Rasterization DPI")
    parser.add_argument("--model-dir", default=None, help="Directory containing ndlocr-lite ONNX files")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR), help="OpenVINO CACHE_DIR")
    parser.add_argument("--out-json", default=str(DEFAULT_OUT_JSON), help="Output JSON report path")
    parser.add_argument("--no-synthetic", action="store_true", help="Skip synthetic table pages")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    model_dir, moji_yaml = resolve_ndlocr_paths(args.model_dir)
    charlist = load_charlist(moji_yaml)
    core_probe = ov.Core()
    avail_devices = core_probe.available_devices
    igpu_device = resolve_igpu_device(core_probe, avail_devices)
    device_names: Dict[str, str] = {}
    for d in avail_devices:
        try:
            device_names[d] = str(core_probe.get_property(d, "FULL_DEVICE_NAME"))
        except Exception:
            device_names[d] = d

    print(f"OpenVINO: {ov.__version__} | Available devices: {device_names} (iGPU={igpu_device})")
    print(f"Models: {model_dir}")
    print(f"PDF: {pdf_path} (first {args.pages} pages @ {args.dpi} DPI, synthetic={not args.no_synthetic})")

    deim_items, parseq_items, prep_sec = prepare_workload(
        pdf_path=pdf_path,
        max_pages=args.pages,
        dpi=args.dpi,
        include_synthetic=not args.no_synthetic,
    )
    rec_counts = {k: sum(1 for x in parseq_items if x["rec_key"] == k) for k in PARSEQ_SPECS}
    print(
        f"Workload prepared in {prep_sec:.2f}s: {len(deim_items)} pages, "
        f"{len(parseq_items)} line crops {rec_counts}"
    )

    cache_root = Path(args.cache_dir)
    runs: List[Dict[str, Any]] = []

    runs.append(run_ort_single(model_dir, charlist, deim_items, parseq_items))
    runs.append(run_ort_parallel4(model_dir, charlist, deim_items, parseq_items))

    if "CPU" in avail_devices:
        runs.append(
            run_openvino_variant(
                "ov_cpu", "OpenVINO CPU", "CPU", "CPU", model_dir, cache_root, charlist, deim_items, parseq_items
            )
        )
    if igpu_device is not None:
        runs.append(
            run_openvino_variant(
                "ov_gpu",
                f"OpenVINO GPU ({device_names.get(igpu_device, igpu_device)})",
                igpu_device,
                igpu_device,
                model_dir,
                cache_root,
                charlist,
                deim_items,
                parseq_items,
            )
        )
    if "NPU" in avail_devices:
        ov_npu_res = run_openvino_variant(
            "ov_npu", "OpenVINO NPU", "NPU", "NPU", model_dir, cache_root, charlist, deim_items, parseq_items
        )
        runs.append(ov_npu_res)
        # If DEIM fell back, also explicitly measure hybrid (DEIM=CPU + PARSEQ=NPU) for clarity
        if ov_npu_res.get("deim_device_actual") != "CPU":
            runs.append(
                run_openvino_variant(
                    "ov_hybrid_cpu_npu",
                    "OpenVINO Hybrid (DEIM=CPU, PARSEQ=NPU)",
                    "CPU",
                    "NPU",
                    model_dir,
                    cache_root,
                    charlist,
                    deim_items,
                    parseq_items,
                )
            )

    baseline_texts = runs[0]["texts"]
    baseline_deim = runs[0]["deim_counts"]
    speed_base = runs[0]["total_infer_sec"]

    summary_rows: List[Dict[str, Any]] = []
    for r in runs:
        acc = compare_with_baseline(baseline_texts, r["texts"], parseq_items)
        deim_exact = sum(1 for a, b in zip(baseline_deim, r["deim_counts"]) if a == b)
        speedup = round(speed_base / max(1e-6, r["total_infer_sec"]), 2)
        entry = {
            k: v
            for k, v in r.items()
            if k not in ("texts", "deim_counts")
        }
        entry["speedup_vs_ort1t"] = speedup
        entry["deim_count_match"] = f"{deim_exact}/{len(baseline_deim)}"
        entry["accuracy"] = acc
        summary_rows.append(entry)

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_payload = {
        "openvino_version": ov.__version__,
        "available_devices": avail_devices,
        "device_names": device_names,
        "igpu_device": igpu_device,
        "onnxruntime_version": ort.__version__,
        "pdf_path": str(pdf_path),
        "pages_count": len(deim_items),
        "crops_count": len(parseq_items),
        "rec_distribution": rec_counts,
        "prep_sec": round(prep_sec, 3),
        "results": summary_rows,
    }
    out_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n### Benchmark Summary")
    print(
        "| 構成 | Cold起動(s) | Warm起動(s) | DEIM(s) | PARSEQ(s) | 推論合計(s) | 倍率 | pages/min | ms/crop | CPU%(Proc/Sys) | RSS(MB) | 完全一致率 | 金額一致率 | 備考 |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for e in summary_rows:
        acc = e["accuracy"]
        warm_s = f"{e['warm_init_sec']:.3f}" if e["warm_init_sec"] is not None else "-"
        print(
            f"| {e['name']} | {e['cold_init_sec']:.3f} | {warm_s} | {e['deim_sec']:.3f} | "
            f"{e['parseq_sec']:.3f} | {e['total_infer_sec']:.3f} | {e['speedup_vs_ort1t']:.2f}x | "
            f"{e['pages_per_min']:.1f} | {e['ms_per_crop']:.2f} | "
            f"{e['cpu_proc_pct']}% / {e['cpu_sys_pct']}% | {e['rss_mb']} | "
            f"{acc['exact_match_rate']}% | {acc['numeric_exact_match_rate']}% | {e['notes']} |"
        )
    print(f"\nSaved JSON report to: {out_path}")


if __name__ == "__main__":
    main()
