"""Internal offline inference process for research_laya.py (JSON on stdin/stdout)."""

import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys


def main():
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    import laya
    import torch

    request = json.load(sys.stdin)
    model_dir = Path(request["model_dir"]).resolve()
    with (model_dir / "model.safetensors").open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != request["weights_sha256"]:
        raise ValueError("unexpected Laya multilingual weights")
    max_len = request.get("max_len", 8192)
    if not isinstance(max_len, int) or isinstance(max_len, bool) or max_len < 1:
        raise ValueError("max_len must be a positive integer")
    torch.set_num_threads(4)
    agent = laya.load(str(model_dir), device="cpu")
    predictions = [
        agent.predict(text, request["questions"], max_len=max_len)
        for text in request["texts"]
    ]
    json.dump(
        {
            "predictions": predictions,
            "laya_version": version("laya"),
            "torch_version": torch.__version__,
        },
        sys.stdout,
        allow_nan=False,
    )


if __name__ == "__main__":
    main()
