"""A stand-in for `mlx_qwen3_asr`, first on PYTHONPATH when a verification daemon runs.

The daemon's real code imports this exactly as it imports the library, so the split's imports,
lazy-loading and error paths are exercised. The engine itself is deterministic and records what it
was asked, so a test can assert what actually reached the model.

Control (environment):
  STUB_DELAY       seconds each transcribe takes (default 0)
  STUB_LOAD_FAIL   1: Session(...) raises, as a corrupt weights file does
  STUB_INFER_FAIL  1: transcribe raises, as a decode failure inside the model does
  STUB_TEXT        the text returned (default "stub transcript")
  STUB_LANGUAGE    the language returned (default "zh")
  STUB_MARKER      file to append `load <time>` / `infer-start <time>` / `infer-end <time>` lines to
  STUB_RECORD      file to append one JSON object per transcribe call (what reached the model)
"""

import json
import os
import time


def _mark(kind):
    path = os.environ.get("STUB_MARKER")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{kind} {time.monotonic()}\n")


class _Result:
    def __init__(self, text, language):
        self.text = text
        self.language = language


class Session:
    def __init__(self, model=None, **kw):
        _mark("load")
        if os.environ.get("STUB_LOAD_FAIL") == "1":
            raise RuntimeError("stub: model weights are corrupt")
        self.model = model

    def transcribe(self, audio, language=None, context="", **kw):
        samples, rate = audio
        _mark("infer-start")
        try:
            if os.environ.get("STUB_RECORD"):
                with open(os.environ["STUB_RECORD"], "a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "samples": int(len(samples)),
                        "sample_rate": int(rate),
                        "language": language,
                        "context": context,
                    }) + "\n")
            delay = float(os.environ.get("STUB_DELAY", "0"))
            if delay:
                time.sleep(delay)
            if os.environ.get("STUB_INFER_FAIL") == "1":
                raise RuntimeError("stub: transcription failed inside the model")
            return _Result(os.environ.get("STUB_TEXT", "stub transcript"),
                           os.environ.get("STUB_LANGUAGE", "zh"))
        finally:
            _mark("infer-end")


def canonicalize_language(lang):
    """The library's alias table, as far as the daemon uses it."""
    aliases = {
        "zh": "Chinese", "zh-cn": "Chinese", "chinese": "Chinese",
        "en": "English", "en-us": "English", "english": "English",
        "ja": "Japanese", "japanese": "Japanese", "ko": "Korean", "korean": "Korean",
    }
    key = str(lang).strip().lower().replace("_", "-")
    if key in aliases:
        return aliases[key]
    raise ValueError(f"stub: unsupported language {lang!r}")
