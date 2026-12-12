# -*- coding: utf-8 -*-
"""Phase 2 PoC benchmark: Japanese lightweight Embedding (multilingual-e5-small) on ORT CPU vs OpenVINO CPU/GPU/NPU."""

from __future__ import annotations

import argparse
import difflib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import onnxruntime as ort
import openvino as ov
import psutil
from tokenizers import Tokenizer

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

from donor_name_normalizer import norm_donor_match_key, normalize_org_or_corp_name

DEFAULT_DB = Path(r"D:\dev\Giin\data\private\political_funds_private.db")
DEFAULT_MODEL_DIR = REPO_ROOT / ".ov_cache" / "models" / "multilingual-e5-small" / "onnx"
DEFAULT_CACHE_DIR = REPO_ROOT / ".ov_cache" / "phase2_emb"
DEFAULT_OUT_JSON = Path(
    r"C:\Users\m03k0\.gemini\antigravity\brain\a183d8a9-595e-4816-b5a3-d5624020ac96\scratch\poc_npu_embedding_bench_result.json"
)


def resolve_igpu_device(core: ov.Core, avail_devices: Sequence[str]) -> Optional[str]:
    if "GPU" in avail_devices:
        return "GPU"
    gpu_devs = [d for d in avail_devices if d.startswith("GPU")]
    for d in gpu_devs:
        try:
            if "Intel" in str(core.get_property(d, "FULL_DEVICE_NAME")):
                return d
        except Exception:
            pass
    return gpu_devs[0] if gpu_devs else None


def _cpu_pct_metrics(cpu_time_sec: float, wall_sec: float) -> Tuple[float, float]:
    wall = max(1e-6, wall_sec)
    proc_pct = (cpu_time_sec / wall) * 100.0
    logical_cores = max(1, os.cpu_count() or 1)
    return round(proc_pct, 1), round(proc_pct / logical_cores, 1)


def load_dataset(
    db_path: Path, org_limit: int
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        org_rows = [
            {
                "id": int(r["org_id"]),
                "name": str(r["org_name"] or "").strip(),
                "pref": str(r["pref_code"] or "00").strip(),
                "type": "organizations",
            }
            for r in conn.execute(
                "SELECT org_id, org_name, pref_code FROM organizations WHERE org_name IS NOT NULL ORDER BY org_id LIMIT ?",
                (org_limit,),
            ).fetchall()
            if str(r["org_name"] or "").strip()
        ]
        donor_rows = [
            {
                "id": int(r["donor_id"]),
                "name": str(r["donor_name"] or "").strip(),
                "pref": str(r["prefecture"] or "不明").strip(),
                "type": str(r["donor_type"] or ""),
            }
            for r in conn.execute(
                "SELECT donor_id, donor_type, donor_name, prefecture FROM donors "
                "WHERE donor_type IN ('政治団体', '法人その他の団体') AND donor_name IS NOT NULL ORDER BY donor_id"
            ).fetchall()
            if str(r["donor_name"] or "").strip()
        ]
    finally:
        conn.close()
    return org_rows, donor_rows


def tokenize_texts(
    tokenizer_json: Path, texts: Sequence[str], seq_len: int, prefix: str = "query: "
) -> Tuple[np.ndarray, np.ndarray]:
    tok = Tokenizer.from_file(str(tokenizer_json))
    tok.enable_truncation(max_length=seq_len)
    tok.enable_padding(length=seq_len, pad_id=1)
    prefixed = [f"{prefix}{t}" for t in texts]
    encoded = tok.encode_batch(prefixed)
    input_ids = np.array([e.ids for e in encoded], dtype=np.int64)
    attention_mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
    return input_ids, attention_mask


def pool_and_normalize(last_hidden: np.ndarray, attention_mask: np.ndarray) -> np.ndarray:
    if last_hidden.ndim == 2:
        emb = last_hidden.astype(np.float32)
    else:
        mask = attention_mask.astype(np.float32)[:, :, None]
        summed = np.sum(last_hidden.astype(np.float32) * mask, axis=1)
        counts = np.clip(np.sum(mask, axis=1), a_min=1e-9, a_max=None)
        emb = summed / counts
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    norms = np.clip(norms, a_min=1e-12, a_max=None)
    return emb / norms


def run_ort_embedding(
    onnx_path: Path,
    input_ids: np.ndarray,
    attention_mask: np.ndarray,
    batch_size: int,
) -> Dict[str, Any]:
    proc = psutil.Process()
    t0 = time.perf_counter()
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(str(onnx_path), opts, providers=["CPUExecutionProvider"])
    in_names = [i.name for i in sess.get_inputs()]
    out_names = [o.name for o in sess.get_outputs()]
    init_sec = time.perf_counter() - t0

    n = input_ids.shape[0]
    has_tti = "token_type_ids" in in_names

    cpu0 = proc.cpu_times()
    wall0 = time.perf_counter()
    chunks: List[np.ndarray] = []
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        b_ids = input_ids[start:end]
        b_mask = attention_mask[start:end]
        feed: Dict[str, np.ndarray] = {"input_ids": b_ids, "attention_mask": b_mask}
        if has_tti:
            feed["token_type_ids"] = np.zeros_like(b_ids, dtype=np.int64)
        out = sess.run([out_names[0]], feed)[0]
        chunks.append(pool_and_normalize(out, b_mask))
    wall_sec = time.perf_counter() - wall0
    cpu1 = proc.cpu_times()

    embs = np.vstack(chunks)
    cpu_delta = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    proc_pct, sys_pct = _cpu_pct_metrics(cpu_delta, wall_sec)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    return {
        "name": f"ort_cpu_b{batch_size}",
        "device": "CPU (ORT)",
        "batch_size": batch_size,
        "cold_init_sec": round(init_sec, 3),
        "warm_init_sec": None,
        "encode_sec": round(wall_sec, 3),
        "items_per_sec": round(n / max(1e-6, wall_sec), 1),
        "ms_per_item": round((wall_sec / max(1, n)) * 1000.0, 3),
        "cpu_proc_pct": proc_pct,
        "cpu_sys_pct": sys_pct,
        "rss_mb": rss_mb,
        "embeddings": embs,
    }


def _compile_ov_emb(
    core: ov.Core, onnx_path: Path, device: str, batch_size: int, seq_len: int
) -> Tuple[ov.CompiledModel, List[str]]:
    model = core.read_model(str(onnx_path))
    in_names = [inp.get_any_name() for inp in model.inputs]
    reshape_map = {name: [batch_size, seq_len] for name in in_names}
    model.reshape(reshape_map)
    compiled = core.compile_model(model, device)
    return compiled, in_names


def run_ov_embedding(
    name: str,
    device: str,
    onnx_path: Path,
    cache_root: Path,
    input_ids: np.ndarray,
    attention_mask: np.ndarray,
    batch_size: int,
    seq_len: int,
    clean_cache: bool = True,
) -> Dict[str, Any]:
    proc = psutil.Process()
    sub_cache = cache_root / name
    if clean_cache and sub_cache.exists():
        shutil.rmtree(sub_cache, ignore_errors=True)
    sub_cache.mkdir(parents=True, exist_ok=True)

    # 1) Cold compile
    core_cold = ov.Core()
    core_cold.set_property({"CACHE_DIR": str(sub_cache)})
    t_cold0 = time.perf_counter()
    compiled, in_names = _compile_ov_emb(core_cold, onnx_path, device, batch_size, seq_len)
    cold_sec = time.perf_counter() - t_cold0

    # 2) Warm load
    del compiled
    del core_cold
    core_warm = ov.Core()
    core_warm.set_property({"CACHE_DIR": str(sub_cache)})
    t_warm0 = time.perf_counter()
    compiled, in_names = _compile_ov_emb(core_warm, onnx_path, device, batch_size, seq_len)
    warm_sec = time.perf_counter() - t_warm0

    req = compiled.create_infer_request()
    # Warm-up 1 batch
    dummy_ids = np.zeros((batch_size, seq_len), dtype=np.int64)
    dummy_feed = {nm: dummy_ids for nm in in_names}
    req.infer(dummy_feed)

    n = input_ids.shape[0]
    has_tti = "token_type_ids" in in_names

    cpu0 = proc.cpu_times()
    wall0 = time.perf_counter()
    chunks: List[np.ndarray] = []
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        valid = end - start
        b_ids = input_ids[start:end]
        b_mask = attention_mask[start:end]
        if valid < batch_size:
            pad_rows = batch_size - valid
            b_ids_pad = np.vstack([b_ids, np.ones((pad_rows, seq_len), dtype=np.int64)])
            b_mask_pad = np.vstack([b_mask, np.zeros((pad_rows, seq_len), dtype=np.int64)])
        else:
            b_ids_pad = b_ids
            b_mask_pad = b_mask
        feed: Dict[str, np.ndarray] = {"input_ids": b_ids_pad, "attention_mask": b_mask_pad}
        if has_tti:
            feed["token_type_ids"] = np.zeros_like(b_ids_pad, dtype=np.int64)
        req.infer(feed)
        out = req.get_output_tensor(0).data[:valid]
        chunks.append(pool_and_normalize(out, b_mask))
    wall_sec = time.perf_counter() - wall0
    cpu1 = proc.cpu_times()

    embs = np.vstack(chunks)
    cpu_delta = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    proc_pct, sys_pct = _cpu_pct_metrics(cpu_delta, wall_sec)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)

    return {
        "name": name,
        "device": device,
        "batch_size": batch_size,
        "cold_init_sec": round(cold_sec, 3),
        "warm_init_sec": round(warm_sec, 3),
        "encode_sec": round(wall_sec, 3),
        "items_per_sec": round(n / max(1e-6, wall_sec), 1),
        "ms_per_item": round((wall_sec / max(1, n)) * 1000.0, 3),
        "cpu_proc_pct": proc_pct,
        "cpu_sys_pct": sys_pct,
        "rss_mb": rss_mb,
        "embeddings": embs,
    }


def encode_with_compiled(
    compiled: ov.CompiledModel,
    in_names: List[str],
    input_ids: np.ndarray,
    attention_mask: np.ndarray,
    batch_size: int,
    seq_len: int,
) -> np.ndarray:
    req = compiled.create_infer_request()
    n = input_ids.shape[0]
    has_tti = "token_type_ids" in in_names
    chunks: List[np.ndarray] = []
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        valid = end - start
        b_ids = input_ids[start:end]
        b_mask = attention_mask[start:end]
        if valid < batch_size:
            pad_rows = batch_size - valid
            b_ids_pad = np.vstack([b_ids, np.ones((pad_rows, seq_len), dtype=np.int64)])
            b_mask_pad = np.vstack([b_mask, np.zeros((pad_rows, seq_len), dtype=np.int64)])
        else:
            b_ids_pad = b_ids
            b_mask_pad = b_mask
        feed: Dict[str, np.ndarray] = {"input_ids": b_ids_pad, "attention_mask": b_mask_pad}
        if has_tti:
            feed["token_type_ids"] = np.zeros_like(b_ids_pad, dtype=np.int64)
        req.infer(feed)
        out = req.get_output_tensor(0).data[:valid]
        chunks.append(pool_and_normalize(out, b_mask))
    return np.vstack(chunks)


def evaluate_entity_resolution_candidates(
    records: List[Dict[str, Any]],
    embeddings: np.ndarray,
    group_label: str,
    ignore_unknown_pref: bool = True,
) -> Dict[str, Any]:
    """Find same-prefecture pairs missed by rule-based norm/difflib (<0.90) with high embedding cosine."""
    by_pref: Dict[str, List[int]] = {}
    norm_keys: List[str] = []
    for idx, r in enumerate(records):
        dtype = r["type"] if r["type"] in ("政治団体", "法人その他の団体") else "政治団体"
        cleaned = normalize_org_or_corp_name(r["name"], donor_type=dtype)
        norm_keys.append(norm_donor_match_key(cleaned))
        pref = r["pref"]
        if ignore_unknown_pref and pref in ("", "不明", "00"):
            continue
        by_pref.setdefault(pref, []).append(idx)

    cnt_ge_92 = 0
    cnt_90_92 = 0
    candidates: List[Dict[str, Any]] = []

    for pref, idxs in by_pref.items():
        if len(idxs) < 2:
            continue
        sub_emb = embeddings[idxs]
        sim_mat = sub_emb @ sub_emb.T
        # Upper triangle with cos >= 0.90
        m = len(idxs)
        r_idx, c_idx = np.where(np.triu(sim_mat, k=1) >= 0.90)
        for ri, ci in zip(r_idx.tolist(), c_idx.tolist()):
            ia, ib = idxs[ri], idxs[ci]
            na, nb = records[ia]["name"], records[ib]["name"]
            ka, kb = norm_keys[ia], norm_keys[ib]
            if not ka or not kb or ka == kb:
                continue
            rule_ratio = difflib.SequenceMatcher(None, ka, kb).ratio()
            if rule_ratio >= 0.90:
                continue
            cos_sim = float(sim_mat[ri, ci])
            if cos_sim >= 0.92:
                cnt_ge_92 += 1
            else:
                cnt_90_92 += 1
            candidates.append(
                {
                    "group": group_label,
                    "pref": pref,
                    "name_a": na,
                    "name_b": nb,
                    "cos_sim": round(cos_sim, 4),
                    "difflib_ratio": round(rule_ratio, 4),
                }
            )

    candidates.sort(key=lambda x: x["cos_sim"], reverse=True)
    return {
        "group": group_label,
        "total_records": len(records),
        "missed_pairs_cos_ge_092": cnt_ge_92,
        "missed_pairs_cos_090_092": cnt_90_92,
        "top_candidates": candidates[:30],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 2 PoC: Japanese Embedding CPU vs iGPU vs NPU benchmark")
    parser.add_argument("--db-path", default=str(DEFAULT_DB))
    parser.add_argument("--model-dir", default=str(DEFAULT_MODEL_DIR))
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--org-limit", type=int, default=10000)
    parser.add_argument("--seq-len", type=int, default=64)
    parser.add_argument(
        "--prefix",
        default="query: ",
        help="Prefix for multilingual-e5 inputs (default: 'query: ' per model card FAQ for similarity tasks)",
    )
    parser.add_argument("--batch-sizes", default="1,16")
    parser.add_argument("--devices", default="ort_cpu,ov_cpu,ov_gpu,ov_npu", help="Comma-separated backends")
    parser.add_argument("--skip-part-b", action="store_true", help="Skip Part B candidate extraction")
    parser.add_argument(
        "--base-emb-npy",
        default=str(DEFAULT_CACHE_DIR / "base_ort_cpu_b16.npy"),
        help="Path to save/load baseline ORT CPU embeddings",
    )
    parser.add_argument("--out-json", default=str(DEFAULT_OUT_JSON))
    args = parser.parse_args()

    db_path = Path(args.db_path)
    model_dir = Path(args.model_dir)
    onnx_path = model_dir / "model.onnx"
    tok_json = model_dir / "tokenizer.json"
    if not onnx_path.is_file() or not tok_json.is_file():
        raise FileNotFoundError(f"Missing model.onnx or tokenizer.json in {model_dir}")

    batch_sizes = [int(x.strip()) for x in args.batch_sizes.split(",") if x.strip()]
    core_probe = ov.Core()
    avail = core_probe.available_devices
    igpu = resolve_igpu_device(core_probe, avail)
    print(f"OpenVINO: {ov.__version__} | Devices: {avail} (iGPU={igpu})", flush=True)

    org_rows, donor_rows = load_dataset(db_path, args.org_limit)
    print(f"Loaded organizations={len(org_rows)}, non-individual donors={len(donor_rows)}", flush=True)

    t_tok0 = time.perf_counter()
    org_ids, org_mask = tokenize_texts(tok_json, [r["name"] for r in org_rows], args.seq_len, prefix=args.prefix)
    tok_sec = time.perf_counter() - t_tok0
    print(f"Tokenized {len(org_rows)} org names (seq_len={args.seq_len}, prefix={args.prefix!r}) in {tok_sec:.3f}s", flush=True)

    cache_root = Path(args.cache_dir)
    cache_root.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out_json)
    base_npy_path = Path(args.base_emb_npy)
    selected_devices = {d.strip() for d in args.devices.split(",") if d.strip()}

    existing_payload: Dict[str, Any] = {}
    if out_path.is_file():
        try:
            existing_payload = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            existing_payload = {}

    runs: List[Dict[str, Any]] = []
    base_embs: Optional[np.ndarray] = None
    base_sec: Optional[float] = None

    if "ort_cpu" in selected_devices:
        print("Running ort_cpu_b16 (CPU ORT, batch=16)...", flush=True)
        base_res = run_ort_embedding(onnx_path, org_ids, org_mask, batch_size=16)
        runs.append(base_res)
        base_embs = base_res["embeddings"]
        base_sec = base_res["encode_sec"]
        base_npy_path.parent.mkdir(parents=True, exist_ok=True)
        np.save(base_npy_path, base_embs)
    else:
        if base_npy_path.is_file():
            base_embs = np.load(base_npy_path)
        for row in existing_payload.get("part_a_benchmark", []):
            if row.get("name") == "ort_cpu_b16":
                base_sec = float(row["encode_sec"])
                break

    for dev_key, dev_id in [("ov_cpu", "CPU"), ("ov_gpu", igpu), ("ov_npu", "NPU")]:
        if dev_key not in selected_devices:
            continue
        if dev_id is None or (dev_id not in avail):
            continue
        for bs in batch_sizes:
            run_name = f"{dev_key}_b{bs}"
            print(f"Running {run_name} ({dev_id}, batch={bs})...", flush=True)
            res = run_ov_embedding(
                name=run_name,
                device=dev_id,
                onnx_path=onnx_path,
                cache_root=cache_root,
                input_ids=org_ids,
                attention_mask=org_mask,
                batch_size=bs,
                seq_len=args.seq_len,
                clean_cache=True,
            )
            runs.append(res)

    if base_sec is None and runs:
        base_sec = runs[0]["encode_sec"]
    if base_embs is None and runs:
        base_embs = runs[0]["embeddings"]

    new_rows_by_name: Dict[str, Dict[str, Any]] = {}
    for r in runs:
        entry = {k: v for k, v in r.items() if k != "embeddings"}
        entry["speedup_vs_ort_b16"] = round((base_sec or r["encode_sec"]) / max(1e-6, r["encode_sec"]), 2)
        if base_embs is not None:
            cos_vec = np.sum(base_embs * r["embeddings"], axis=1)
            entry["mean_cos_vs_base"] = round(float(np.mean(cos_vec)), 6)
            entry["min_cos_vs_base"] = round(float(np.min(cos_vec)), 6)
        else:
            entry["mean_cos_vs_base"] = 1.0
            entry["min_cos_vs_base"] = 1.0
        new_rows_by_name[entry["name"]] = entry

    merged_rows_by_name: Dict[str, Dict[str, Any]] = {
        row["name"]: row for row in existing_payload.get("part_a_benchmark", []) if "name" in row
    }
    merged_rows_by_name.update(new_rows_by_name)
    order_pref = ["ort_cpu_b16", "ov_cpu_b1", "ov_cpu_b16", "ov_gpu_b1", "ov_gpu_b16", "ov_npu_b1", "ov_npu_b16"]
    summary_rows: List[Dict[str, Any]] = [merged_rows_by_name[k] for k in order_pref if k in merged_rows_by_name]
    for k, v in merged_rows_by_name.items():
        if k not in order_pref:
            summary_rows.append(v)

    part_b_result: Any = existing_payload.get("part_b_candidates")
    if not args.skip_part_b:
        npu_runs = [r for r in runs if r["device"] == "NPU"]
        best_run = min(npu_runs, key=lambda x: x["encode_sec"]) if npu_runs else (runs[0] if runs else None)
        if best_run is not None:
            print(f"Part B using {best_run['name']} embeddings for candidate extraction...", flush=True)
            donor_ids, donor_mask = tokenize_texts(
                tok_json, [r["name"] for r in donor_rows], args.seq_len, prefix=args.prefix
            )
            if npu_runs:
                core_partb = ov.Core()
                core_partb.set_property({"CACHE_DIR": str(cache_root / best_run["name"])})
                comp_b, in_names_b = _compile_ov_emb(
                    core_partb, onnx_path, "NPU", best_run["batch_size"], args.seq_len
                )
                donor_embs = encode_with_compiled(
                    comp_b, in_names_b, donor_ids, donor_mask, best_run["batch_size"], args.seq_len
                )
            else:
                donor_embs = run_ort_embedding(onnx_path, donor_ids, donor_mask, batch_size=16)["embeddings"]

            donor_eval_groups: List[Dict[str, Any]] = []
            for dtype in ("政治団体", "法人その他の団体"):
                idxs = [i for i, r in enumerate(donor_rows) if r["type"] == dtype]
                sub_recs = [donor_rows[i] for i in idxs]
                sub_embs = donor_embs[idxs]
                donor_eval_groups.append(
                    evaluate_entity_resolution_candidates(
                        sub_recs, sub_embs, f"donors:{dtype}", ignore_unknown_pref=True
                    )
                )

            org_eval = evaluate_entity_resolution_candidates(
                org_rows, best_run["embeddings"], "organizations(first_10k)", ignore_unknown_pref=True
            )
            part_b_result = {
                "embedding_source": best_run["name"],
                "groups": donor_eval_groups + [org_eval],
            }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "openvino_version": ov.__version__,
        "available_devices": avail,
        "model": "intfloat/multilingual-e5-small",
        "prefix": args.prefix,
        "seq_len": args.seq_len,
        "org_count": len(org_rows),
        "donor_non_individual_count": len(donor_rows),
        "tokenize_sec": round(tok_sec, 3),
        "part_a_benchmark": summary_rows,
        "part_b_candidates": part_b_result,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n### Part A: 10,000 Organizations Embedding Benchmark")
    print("| 構成 | Cold起動(s) | Warm起動(s) | 推論(s) | 倍率 | items/s | ms/item | CPU%(Proc/Sys) | RSS(MB) | MeanCos | MinCos |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for e in summary_rows:
        warm_s = f"{e['warm_init_sec']:.3f}" if e["warm_init_sec"] is not None else "-"
        print(
            f"| {e['name']} | {e['cold_init_sec']:.3f} | {warm_s} | {e['encode_sec']:.3f} | "
            f"{e['speedup_vs_ort_b16']:.2f}x | {e['items_per_sec']:.1f} | {e['ms_per_item']:.3f} | "
            f"{e['cpu_proc_pct']}% / {e['cpu_sys_pct']}% | {e['rss_mb']} | "
            f"{e['mean_cos_vs_base']:.6f} | {e['min_cos_vs_base']:.6f} |"
        )

    if part_b_result:
        print("\n### Part B: Missed Entity-Resolution Candidates (difflib < 0.90, same prefecture)")
        for g in part_b_result["groups"]:
            print(
                f"- {g['group']} (n={g['total_records']}): "
                f"cos>=0.92: {g['missed_pairs_cos_ge_092']}, cos[0.90..0.92): {g['missed_pairs_cos_090_092']}"
            )
            for c in g["top_candidates"][:10]:
                print(
                    f"  [{c['pref']}] cos={c['cos_sim']:.4f} difflib={c['difflib_ratio']:.3f} | "
                    f"{c['name_a']}  <->  {c['name_b']}"
                )

    print(f"\nSaved JSON report to: {out_path}")


if __name__ == "__main__":
    main()
