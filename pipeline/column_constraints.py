# -*- coding: utf-8 -*-
"""Column-specific vocabulary logit constraints for ndlocr-lite (PARSEQ ONNX) feasibility & decoding."""

import json
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

_OCCUPATIONS_JSON = (
    Path(__file__).resolve().parent / "cleansing" / "dictionaries" / "occupations.json"
)

_AMOUNT_CHARS = set(" 0123456789０１２３４５６７８９,.円¥￥千万百億拾壱弐参")
_DATE_CHARS = set(" 0123456789０１２３４５６７８９RHSrhs令和平成昭和元年年月日/.-ー")
_OCCUPATION_EXTRA_CHARS = set(" 〃同上ー―、・")


def get_allowed_chars(profile: str) -> Optional[Set[str]]:
    """Return allowed character set for a column profile, or None for unconstrained ('free')."""
    p = (profile or "free").strip().lower()
    if p == "free":
        return None
    if p == "amount":
        return set(_AMOUNT_CHARS)
    if p == "date":
        return set(_DATE_CHARS)
    if p == "occupation":
        chars: Set[str] = set(_OCCUPATION_EXTRA_CHARS)
        if _OCCUPATIONS_JSON.exists():
            with open(_OCCUPATIONS_JSON, "r", encoding="utf-8") as f:
                for occ in json.load(f).get("occupations", []):
                    chars.update(str(occ))
        return chars
    raise ValueError(f"Unknown column constraint profile: {profile!r}")


def build_allowed_indices(charlist: Sequence[str], profile: str) -> Optional[List[int]]:
    """Build 1-based PARSEQ vocabulary indices allowed for profile (plus index 0 = EOS)."""
    allowed = get_allowed_chars(profile)
    if allowed is None:
        return None
    indices = [0]
    for zero_idx, ch in enumerate(charlist):
        if ch in allowed:
            indices.append(zero_idx + 1)
    return indices


def apply_logit_mask_and_decode(
    logits: Any,
    charlist: Sequence[str],
    profile: str,
) -> Tuple[str, float]:
    """Apply vocabulary mask to PARSEQ step logits (seq_len, vocab) and decode text + confidence."""
    import numpy as np

    logits_arr = np.asarray(logits, dtype=np.float32)
    if logits_arr.ndim == 3:
        logits_arr = logits_arr[0]

    allowed_idxs = build_allowed_indices(charlist, profile)
    if allowed_idxs is not None:
        vocab_size = logits_arr.shape[1]
        mask = np.zeros(vocab_size, dtype=bool)
        for idx in allowed_idxs:
            if 0 <= idx < vocab_size:
                mask[idx] = True
        masked = np.where(mask[None, :], logits_arr, np.float32(-1e9))
    else:
        masked = logits_arr

    step_indices = np.argmax(masked, axis=1)
    stop_pos = np.where(step_indices == 0)[0]
    end_pos = int(stop_pos[0]) if stop_pos.size > 0 else len(step_indices)
    kept = step_indices[:end_pos].tolist()
    text = "".join(charlist[i - 1] for i in kept if 1 <= i <= len(charlist))

    # Mean softmax probability across decoded steps
    if end_pos > 0:
        sub = masked[:end_pos]
        sub_max = np.max(sub, axis=1, keepdims=True)
        exps = np.exp(sub - sub_max)
        probs = exps / np.sum(exps, axis=1, keepdims=True)
        top_probs = [float(probs[t, idx]) for t, idx in enumerate(kept)]
        conf = sum(top_probs) / len(top_probs) if top_probs else 0.0
    else:
        conf = 1.0
    return text.strip(), round(conf, 4)


def decode_parseq_with_profile(
    parseq_model: Any,
    img_bgr: Any,
    profile: str = "free",
) -> Tuple[str, float, float]:
    """Run PARSEQ ONNX inference on BGR crop and decode under profile constraint.

    Returns (decoded_text, mean_prob, elapsed_ms).
    """
    t0 = time.perf_counter()
    if img_bgr is None or getattr(img_bgr, "size", 0) == 0:
        return "", 1.0, 0.0
    img_rgb = img_bgr[:, :, ::-1]
    input_tensor = parseq_model.preprocess(img_rgb)
    outputs = parseq_model.session.run(
        parseq_model.output_names,
        {parseq_model.input_names[0]: input_tensor},
    )[0]
    text, conf = apply_logit_mask_and_decode(outputs[0], parseq_model.charlist, profile)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return text, conf, round(elapsed_ms, 2)
