# -*- coding: utf-8 -*-
"""Embedding encoder abstraction supporting OpenVINO (iGPU/NPU/CPU) and ORT CPU (CR-ER-02)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional, Protocol, Sequence, Tuple

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_EMBEDDING_MODEL_DIR = _REPO_ROOT / ".ov_cache" / "models" / "multilingual-e5-small" / "onnx"
DEFAULT_EMBEDDING_CACHE_DIR = _REPO_ROOT / ".ov_cache" / "er_emb"


class EmbedderProtocol(Protocol):
    """Protocol for normalized dense text embedding encoders."""

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        ...


def _pool_and_normalize(last_hidden: np.ndarray, attention_mask: np.ndarray) -> np.ndarray:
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


def _resolve_igpu_device(core: Any, avail_devices: Sequence[str]) -> Optional[str]:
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


class OnnxEmbeddingModel:
    """multilingual-e5-small ONNX wrapper with OpenVINO (GPU/NPU/CPU) -> ORT CPU fallback."""

    def __init__(
        self,
        model_dir: str | Path = DEFAULT_EMBEDDING_MODEL_DIR,
        device: str = "auto",
        seq_len: int = 64,
        batch_size: int = 16,
        prefix: str = "query: ",
        cache_dir: str | Path = DEFAULT_EMBEDDING_CACHE_DIR,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.onnx_path = self.model_dir / "model.onnx"
        self.tokenizer_path = self.model_dir / "tokenizer.json"
        if not self.onnx_path.is_file() or not self.tokenizer_path.is_file():
            raise FileNotFoundError(
                f"Embedding model files (model.onnx, tokenizer.json) not found in: {self.model_dir}"
            )

        self.requested_device = (device or "auto").lower().strip()
        if self.requested_device not in ("auto", "gpu", "npu", "cpu", "ort_cpu"):
            raise ValueError(f"Unsupported embedding device: {device!r}")

        self.seq_len = int(seq_len)
        self.batch_size = int(batch_size)
        self.prefix = str(prefix)
        self.cache_dir = Path(cache_dir)

        self._tokenizer = self._load_tokenizer()
        self.active_backend, self._runner = self._init_backend()

    def _load_tokenizer(self) -> Any:
        from tokenizers import Tokenizer

        tok = Tokenizer.from_file(str(self.tokenizer_path))
        tok.enable_truncation(max_length=self.seq_len)
        tok.enable_padding(length=self.seq_len, pad_id=1)
        return tok

    def _init_backend(self) -> Tuple[str, Any]:
        if self.requested_device == "ort_cpu":
            return "ort_cpu", self._build_ort_session()

        ov_candidates: List[str] = []
        try:
            import openvino as ov

            core = ov.Core()
            avail = list(core.available_devices)
            igpu = _resolve_igpu_device(core, avail)
            if self.requested_device == "auto":
                if igpu:
                    ov_candidates.append(igpu)
                if "NPU" in avail:
                    ov_candidates.append("NPU")
                if "CPU" in avail:
                    ov_candidates.append("CPU")
            elif self.requested_device == "gpu":
                if not igpu:
                    raise RuntimeError(f"Requested GPU device unavailable (available={avail})")
                ov_candidates.append(igpu)
            elif self.requested_device == "npu":
                if "NPU" not in avail:
                    raise RuntimeError(f"Requested NPU device unavailable (available={avail})")
                ov_candidates.append("NPU")
            elif self.requested_device == "cpu":
                if "CPU" in avail:
                    ov_candidates.append("CPU")

            for ov_dev in ov_candidates:
                try:
                    sub_cache = self.cache_dir / f"{ov_dev.replace('.', '_')}_b{self.batch_size}_s{self.seq_len}"
                    sub_cache.mkdir(parents=True, exist_ok=True)
                    ov_core = ov.Core()
                    ov_core.set_property({"CACHE_DIR": str(sub_cache)})
                    model = ov_core.read_model(str(self.onnx_path))
                    in_names = [inp.get_any_name() for inp in model.inputs]
                    model.reshape({nm: [self.batch_size, self.seq_len] for nm in in_names})
                    compiled = ov_core.compile_model(model, ov_dev)
                    req = compiled.create_infer_request()
                    return f"ov_{ov_dev}", ("ov", req, in_names)
                except Exception:
                    if self.requested_device != "auto":
                        raise
        except ImportError:
            if self.requested_device in ("gpu", "npu"):
                raise

        return "ort_cpu", self._build_ort_session()

    def _build_ort_session(self) -> Any:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(str(self.onnx_path), opts, providers=["CPUExecutionProvider"])
        in_names = [i.name for i in sess.get_inputs()]
        out_names = [o.name for o in sess.get_outputs()]
        return ("ort", sess, in_names, out_names)

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)

        prefixed = [f"{self.prefix}{t}" for t in texts]
        encoded = self._tokenizer.encode_batch(prefixed)
        input_ids = np.array([e.ids for e in encoded], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)

        n = input_ids.shape[0]
        chunks: List[np.ndarray] = []
        kind = self._runner[0]
        if kind == "ov":
            _, req, in_names = self._runner
            has_tti = "token_type_ids" in in_names
            for start in range(0, n, self.batch_size):
                end = min(start + self.batch_size, n)
                valid = end - start
                b_ids = input_ids[start:end]
                b_mask = attention_mask[start:end]
                if valid < self.batch_size:
                    pad_rows = self.batch_size - valid
                    b_ids_in = np.vstack([b_ids, np.ones((pad_rows, self.seq_len), dtype=np.int64)])
                    b_mask_in = np.vstack([b_mask, np.zeros((pad_rows, self.seq_len), dtype=np.int64)])
                else:
                    b_ids_in = b_ids
                    b_mask_in = b_mask
                feed = {"input_ids": b_ids_in, "attention_mask": b_mask_in}
                if has_tti:
                    feed["token_type_ids"] = np.zeros_like(b_ids_in, dtype=np.int64)
                out_dict = req.infer(feed)
                out = next(iter(out_dict.values()))[:valid]
                chunks.append(_pool_and_normalize(out, b_mask))
        else:
            _, sess, in_names, out_names = self._runner
            has_tti = "token_type_ids" in in_names
            for start in range(0, n, self.batch_size):
                end = min(start + self.batch_size, n)
                b_ids = input_ids[start:end]
                b_mask = attention_mask[start:end]
                feed = {"input_ids": b_ids, "attention_mask": b_mask}
                if has_tti:
                    feed["token_type_ids"] = np.zeros_like(b_ids, dtype=np.int64)
                out = sess.run([out_names[0]], feed)[0]
                chunks.append(_pool_and_normalize(out, b_mask))

        return np.vstack(chunks)
