#!/usr/bin/env python3
"""Reproducible Maia-2 Blitz ONNX exporter & PyTorch-vs-ORT numerical parity verifier.

Primary-source facts:
- Official upstream CSSLab/maia2 (MIT License) ships PyTorch checkpoints only (no `.onnx`).
- Official Blitz checkpoint: `blitz_model.pt`
  SHA-256: 5090d5d0d49dc29787c08d13febbed5b2da81a18c2ddcd8a90070cd3b43c44b2
- Exports `maia2_blitz.onnx` matching JChess's exact ONNX tensor contract:
    Inputs : `boards` float32 [1, 18, 8, 8], `elo_self` int64 [1], `elo_oppo` int64 [1]
    Outputs: `logits_maia` float32 [1, 1880], `logits_value` float32 [1]

Requires optional `torch`, `onnx`, `onnxruntime`, `numpy`, and `maia2` packages when executed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any

OFFICIAL_BLITZ_PT_SHA256 = "5090d5d0d49dc29787c08d13febbed5b2da81a18c2ddcd8a90070cd3b43c44b2"
OFFICIAL_BLITZ_LICENSE = "MIT"
EXPECTED_LOGITS_LEN = 1880


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def verify_official_checkpoint(checkpoint_path: Path, expected_sha256: str = OFFICIAL_BLITZ_PT_SHA256) -> str:
    if not checkpoint_path.is_file():
        raise FileNotFoundError(f"Checkpoint file not found: {checkpoint_path}")
    actual = sha256_file(checkpoint_path)
    if actual.lower() != expected_sha256.lower():
        raise ValueError(
            f"Checkpoint SHA-256 mismatch for {checkpoint_path.name}: "
            f"got {actual}, expected official MIT CSSLab/maia2 digest {expected_sha256}"
        )
    return actual


def export_and_verify_onnx(
    checkpoint_path: Path,
    output_onnx: Path,
    *,
    opset: int = 17,
    atol: float = 1e-4,
) -> dict[str, Any]:
    actual_pt_sha = verify_official_checkpoint(checkpoint_path)

    torch: Any = importlib.import_module("torch")
    np: Any = importlib.import_module("numpy")
    ort: Any = importlib.import_module("onnxruntime")
    maia2_model: Any = importlib.import_module("maia2.model")

    cfg = getattr(maia2_model, "parse_args", None)
    net_cls = getattr(maia2_model, "MAIA2Model", None)
    if net_cls is None:
        raise RuntimeError("Installed `maia2` package does not expose `MAIA2Model`")

    # Load verified MIT checkpoint strictly on CPU
    ckpt = torch.load(str(checkpoint_path), map_location="cpu", weights_only=True)
    if callable(cfg):
        model = net_cls(1880, 11, cfg())
    else:
        model = net_cls(1880, 11)
    state_dict = ckpt.get("model_state_dict", ckpt) if isinstance(ckpt, dict) else ckpt
    cleaned_sd = {k.removeprefix("module."): v for k, v in state_dict.items()}
    model.load_state_dict(cleaned_sd)
    model.eval()

    class _ExportWrapper(torch.nn.Module):  # type: ignore[misc]
        def __init__(self, inner: Any) -> None:
            super().__init__()
            self.inner = inner

        def forward(self, boards: Any, elo_self: Any, elo_oppo: Any) -> tuple[Any, Any]:
            out = self.inner(boards, elo_self, elo_oppo)
            logits_maia = out[0]
            logits_value = out[2] if len(out) >= 3 else out[1]
            return logits_maia, logits_value.reshape(-1)

    wrapper = _ExportWrapper(model).eval()
    sample_boards = torch.zeros((1, 18, 8, 8), dtype=torch.float32)
    sample_boards[0, 0, 1, 4] = 1.0  # e2 pawn bit
    sample_elo_self = torch.tensor([5], dtype=torch.int64)
    sample_elo_oppo = torch.tensor([5], dtype=torch.int64)

    output_onnx.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        wrapper,
        (sample_boards, sample_elo_self, sample_elo_oppo),
        str(output_onnx),
        input_names=["boards", "elo_self", "elo_oppo"],
        output_names=["logits_maia", "logits_value"],
        opset_version=opset,
        do_constant_folding=True,
    )

    # Verify CPU numerical parity between PyTorch and ONNX Runtime across 3 Elo pairs
    sess = ort.InferenceSession(str(output_onnx), providers=["CPUExecutionProvider"])
    max_logits_err = 0.0
    max_val_err = 0.0
    for es, eo in ((1, 1), (5, 5), (9, 7)):
        b_t = torch.zeros((1, 18, 8, 8), dtype=torch.float32)
        b_t[0, es % 12, es % 8, eo % 8] = 1.0
        es_t = torch.tensor([es], dtype=torch.int64)
        eo_t = torch.tensor([eo], dtype=torch.int64)
        with torch.no_grad():
            pt_logits, pt_val = wrapper(b_t, es_t, eo_t)
        ort_logits, ort_val = sess.run(
            ["logits_maia", "logits_value"],
            {
                "boards": b_t.numpy().astype(np.float32),
                "elo_self": es_t.numpy().astype(np.int64),
                "elo_oppo": eo_t.numpy().astype(np.int64),
            },
        )
        if ort_logits.reshape(-1).shape[0] != EXPECTED_LOGITS_LEN:
            raise RuntimeError(f"Unexpected logits_maia length: {ort_logits.shape}")
        if ort_val.reshape(-1).shape[0] != 1:
            raise RuntimeError(f"Unexpected logits_value shape: {ort_val.shape}")
        max_logits_err = max(max_logits_err, float(np.max(np.abs(pt_logits.numpy() - ort_logits))))
        max_val_err = max(max_val_err, float(np.max(np.abs(pt_val.numpy() - ort_val))))

    if max_logits_err > atol or max_val_err > atol:
        raise RuntimeError(
            f"PyTorch vs ORT parity check failed: max_logits_err={max_logits_err:.6g}, "
            f"max_val_err={max_val_err:.6g} (atol={atol})"
        )

    onnx_sha = sha256_file(output_onnx)
    onnx_size = output_onnx.stat().st_size
    return {
        "model": "maia2_blitz",
        "license": OFFICIAL_BLITZ_LICENSE,
        "source_checkpoint_sha256": actual_pt_sha,
        "onnx_filename": output_onnx.name,
        "onnx_size_bytes": onnx_size,
        "onnx_sha256": onnx_sha,
        "opset": opset,
        "max_logits_abs_err": max_logits_err,
        "max_value_abs_err": max_val_err,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True, help="Path to official CSSLab blitz_model.pt")
    parser.add_argument("--output", type=Path, default=Path("build/maia2/maia2_blitz.onnx"), help="Output ONNX path")
    parser.add_argument("--opset", type=int, default=17)
    parser.add_argument("--atol", type=float, default=1e-4)
    parser.add_argument("--verify-checkpoint-only", action="store_true")
    args = parser.parse_args(argv[1:])

    if args.verify_checkpoint_only:
        sha = verify_official_checkpoint(args.checkpoint)
        print(json.dumps({"verified_checkpoint_sha256": sha, "license": OFFICIAL_BLITZ_LICENSE}, indent=2))
        return 0

    meta = export_and_verify_onnx(args.checkpoint, args.output, opset=args.opset, atol=args.atol)
    print(json.dumps(meta, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
