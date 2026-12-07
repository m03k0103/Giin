# -*- coding: utf-8 -*-
"""OpenVINO hybrid inference backend (DEIM=CPU, PARSEQ=NPU) for ndlocr-lite."""

from __future__ import annotations

import argparse
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
import yaml

from deim import DEIM
from parseq import PARSEQ

DEFAULT_OV_CACHE_DIR = Path(__file__).resolve().parent.parent / ".ov_cache" / "ndlocr_npu"
DEFAULT_OV_GPU_CACHE_DIR = Path(__file__).resolve().parent.parent / ".ov_cache" / "ndlocr_gpu"


def is_openvino_npu_available() -> bool:
    """Return True when OpenVINO is importable and an Intel NPU device is available."""
    try:
        import openvino as ov

        core = ov.Core()
        return "NPU" in core.available_devices
    except Exception:
        return False


def is_openvino_gpu_available() -> bool:
    """Return True when OpenVINO is importable and an Intel GPU (iGPU) device is available."""
    try:
        import openvino as ov

        core = ov.Core()
        return "GPU.0" in core.available_devices or "GPU" in core.available_devices
    except Exception:
        return False


class _OpenVinoSessionAdapter:
    """Minimal onnxruntime.InferenceSession-compatible wrapper around an OpenVINO InferRequest."""

    def __init__(self, compiled_model: Any) -> None:
        self._compiled = compiled_model
        self._infer_request = compiled_model.create_infer_request()
        self._num_outputs = len(compiled_model.outputs)
        self._lock = threading.Lock()

    def run(self, _output_names: Optional[Sequence[str]], input_feed: Dict[str, np.ndarray]) -> List[np.ndarray]:
        with self._lock:
            self._infer_request.infer(input_feed)
            return [self._infer_request.get_output_tensor(i).data.copy() for i in range(self._num_outputs)]


class OpenVinoDeimDetector(DEIM):
    """DEIM text-line detector running via OpenVINO (static N=1 reshape on CPU)."""

    def __init__(
        self,
        ov_core: Any,
        model_path: str,
        class_mapping_path: str,
        score_threshold: float = 0.2,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.2,
        overlap_threshold: float = 0.9,
        ov_device: str = "CPU",
    ) -> None:
        self._ov_core = ov_core
        self._ov_device = ov_device
        super().__init__(
            model_path=model_path,
            class_mapping_path=class_mapping_path,
            score_threshold=score_threshold,
            conf_threshold=conf_threshold,
            iou_threshold=iou_threshold,
            device=ov_device,
            overlap_threshold=overlap_threshold,
        )

    def create_session(self) -> None:
        model = self._ov_core.read_model(str(self.model_path))
        model.reshape({"images": [1, 3, 800, 800], "orig_target_sizes": [1, 2]})
        compiled = self._ov_core.compile_model(model, self._ov_device)

        self.session = _OpenVinoSessionAdapter(compiled)
        self.input_names = [inp.get_any_name() for inp in compiled.inputs]
        self.output_names = [out.get_any_name() for out in compiled.outputs]
        self.input_shape = list(compiled.inputs[0].shape)
        self.input_height, self.input_width = int(self.input_shape[2]), int(self.input_shape[3])

        if self.class_mapping_path is not None:
            with open(self.class_mapping_path, "r", encoding="utf-8") as file:
                yaml_file = yaml.safe_load(file)
                self.classes = yaml_file["names"]
                self.markdown_styles = yaml_file.get("markdown", {})
                self.color_palette = np.random.uniform(0, 255, size=(len(self.classes), 3))
        else:
            self.markdown_styles = {}


class OpenVinoParseqRecognizer(PARSEQ):
    """PARSEQ text-line recognizer running via OpenVINO NPU."""

    def __init__(
        self,
        ov_core: Any,
        model_path: str,
        charlist: List[str],
        ov_device: str = "NPU",
    ) -> None:
        self._ov_core = ov_core
        self._ov_device = ov_device
        super().__init__(model_path=model_path, charlist=charlist, device=ov_device)

    def create_session(self) -> None:
        model = self._ov_core.read_model(str(self.model_path))
        compiled = self._ov_core.compile_model(model, self._ov_device)

        self.session = _OpenVinoSessionAdapter(compiled)
        self.input_names = [inp.get_any_name() for inp in compiled.inputs]
        self.output_names = [out.get_any_name() for out in compiled.outputs]
        self.input_shape = list(compiled.inputs[0].shape)
        self.input_height, self.input_width = int(self.input_shape[2]), int(self.input_shape[3])

    def preprocess(self, img: np.ndarray) -> np.ndarray:
        """Enforce horizontal LTR orientation without 90-degree rotation for vertical classical texts."""
        resized = cv2.resize(img, (self.input_width, self.input_height), interpolation=cv2.INTER_LINEAR)
        input_image = np.ascontiguousarray(resized[:, :, ::-1]).astype(np.float32)
        input_image /= 127.5
        input_image -= 1.0
        input_image = input_image.transpose(2, 0, 1)
        return input_image[np.newaxis, :, :, :]


def _load_charlist(classes_path: str) -> List[str]:
    with open(classes_path, "r", encoding="utf-8") as f:
        charobj = yaml.safe_load(f)
    return list(charobj["model"]["charset_train"])


def build_hybrid_npu_models(
    ns: argparse.Namespace,
    cache_dir: Optional[str] = None,
) -> Tuple[OpenVinoDeimDetector, OpenVinoParseqRecognizer, OpenVinoParseqRecognizer, OpenVinoParseqRecognizer]:
    """Build OpenVINO hybrid ndlocr-lite models (DEIM=CPU, PARSEQ=NPU) with persistent model caching."""
    if not is_openvino_npu_available():
        raise RuntimeError(
            "OpenVINO NPU device is not available. Ensure 'openvino' is installed and Intel NPU drivers are active, "
            "or run with '--device cpu' / '--device auto'."
        )

    import openvino as ov

    cache_path = Path(cache_dir) if cache_dir else DEFAULT_OV_CACHE_DIR
    cache_path.mkdir(parents=True, exist_ok=True)
    if not any(cache_path.glob("*.blob")):
        print(
            f"[NPU] First-time OpenVINO NPU compilation into {cache_path} (this takes ~2 min once)...",
            flush=True,
        )

    core = ov.Core()
    core.set_property({"CACHE_DIR": str(cache_path)})

    charlist = _load_charlist(ns.rec_classes)
    detector = OpenVinoDeimDetector(
        ov_core=core,
        model_path=ns.det_weights,
        class_mapping_path=ns.det_classes,
        score_threshold=ns.det_score_threshold,
        conf_threshold=ns.det_conf_threshold,
        iou_threshold=ns.det_iou_threshold,
        overlap_threshold=getattr(ns, "det_overlap_threshold", 0.9),
        ov_device="CPU",
    )
    rec30 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights30, charlist=charlist, ov_device="NPU")
    rec50 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights50, charlist=charlist, ov_device="NPU")
    rec100 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights, charlist=charlist, ov_device="NPU")
    return detector, rec30, rec50, rec100


def build_hybrid_gpu_models(
    ns: argparse.Namespace,
    cache_dir: Optional[str] = None,
) -> Tuple[OpenVinoDeimDetector, OpenVinoParseqRecognizer, OpenVinoParseqRecognizer, OpenVinoParseqRecognizer]:
    """Build OpenVINO hybrid ndlocr-lite models (DEIM=CPU, PARSEQ=GPU.0 iGPU) with model caching."""
    if not is_openvino_gpu_available():
        raise RuntimeError(
            "OpenVINO GPU device is not available. Run with '--device cpu' or '--device auto'."
        )

    import openvino as ov

    cache_path = Path(cache_dir) if cache_dir else DEFAULT_OV_GPU_CACHE_DIR
    cache_path.mkdir(parents=True, exist_ok=True)
    core = ov.Core()
    core.set_property({"CACHE_DIR": str(cache_path)})
    gpu_dev = "GPU.0" if "GPU.0" in core.available_devices else "GPU"

    charlist = _load_charlist(ns.rec_classes)
    detector = OpenVinoDeimDetector(
        ov_core=core,
        model_path=ns.det_weights,
        class_mapping_path=ns.det_classes,
        score_threshold=ns.det_score_threshold,
        conf_threshold=ns.det_conf_threshold,
        iou_threshold=ns.det_iou_threshold,
        overlap_threshold=getattr(ns, "det_overlap_threshold", 0.9),
        ov_device="CPU",
    )
    rec30 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights30, charlist=charlist, ov_device=gpu_dev)
    rec50 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights50, charlist=charlist, ov_device=gpu_dev)
    rec100 = OpenVinoParseqRecognizer(ov_core=core, model_path=ns.rec_weights, charlist=charlist, ov_device=gpu_dev)
    return detector, rec30, rec50, rec100
