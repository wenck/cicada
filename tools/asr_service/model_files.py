"""The model on disk: its directory, its identity and the files that make it complete.

This is the only copy of the required-file list and of the model directory. The daemon checks both
at startup and reports them on /health and through `--required-files`; the app reads that instead
of keeping its own copies, so a half-copied directory fails in one place with one answer.
"""

import os
import sys

# 4-bit MLX, ~675 MB. The 1.7B 8-bit model was tried and rejected for disk size.
MODEL_DIR = os.path.expanduser("~/.cache/asr_models/qwen3-asr-0.6b-4bit")
MODEL_NAME = "qwen3-asr-0.6b-4bit"

# config.json alone does not prove the model can load: the weights have to be there too, or the
# service comes up healthy and 500s every request.
REQUIRED_FILES = ("config.json", "model.safetensors", "tokenizer_config.json")


def model_manifest():
    """Where the model lives and which files make it complete, as one dict for `--required-files`."""
    return {"dir": MODEL_DIR, "files": list(REQUIRED_FILES)}


def missing_files(model_dir=MODEL_DIR):
    return [f for f in REQUIRED_FILES if not os.path.exists(os.path.join(model_dir, f))]


def check_model_files(model_dir=MODEL_DIR):
    """True when the model is complete; otherwise says what is missing and returns False."""
    missing = missing_files(model_dir)
    if missing:
        print(f"Error: model incomplete at {model_dir}: missing {', '.join(missing)}", file=sys.stderr)
        return False
    return True
