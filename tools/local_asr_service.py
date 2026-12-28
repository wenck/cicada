# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#     "fastapi",
#     "uvicorn",
#     "python-multipart",
#     "mlx-qwen3-asr",
#     "wetext",
#     "soundfile",
#     "numpy",
# ]
# ///

import io
import os
import re
import sys
import threading
import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, UploadFile, Form
from fastapi.responses import JSONResponse
from mlx_qwen3_asr import Session
from wetext import Normalizer

app = FastAPI(title="Local Qwen3-ASR (8-bit MLX) Server for Cicada")

PORT = int(os.environ.get("CICADA_ASR_PORT", "8000"))

MODEL_DIR = os.path.expanduser("~/.cache/asr_models/qwen3-asr-1.7b-8bit")
if not os.path.exists(os.path.join(MODEL_DIR, "config.json")):
    print(f"Error: Model not found at {MODEL_DIR}", file=sys.stderr)
    sys.exit(1)

# Owner PIDs (Cicada apps that want this service up). The watchdog exits the process when every
# owner is gone, however it went away: a quit, SIGTERM, kill -9 or a crash all end the owner PID.
# Started without an owner (run by hand) it never exits on its own.
owners = set()
had_owner = False
owners_lock = threading.Lock()


def add_owner(pid: int):
    global had_owner
    with owners_lock:
        owners.add(pid)
        had_owner = True


def del_owner(pid: int):
    with owners_lock:
        owners.discard(pid)


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def watch_owners():
    while True:
        threading.Event().wait(2)
        with owners_lock:
            dead = [p for p in owners if not pid_alive(p)]
            for p in dead:
                owners.discard(p)
                print(f"owner {p} is gone", file=sys.stderr)
            empty_after_owner = had_owner and not owners
        if empty_after_owner:
            print("last owner gone, exiting", file=sys.stderr)
            os._exit(0)


initial_owner = os.environ.get("CICADA_OWNER_PID")
if initial_owner:
    add_owner(int(initial_owner))

threading.Thread(target=watch_owners, daemon=True).start()

print(f"Loading Qwen3-ASR-1.7B (8-bit MLX) model from {MODEL_DIR}...")
session = Session(model=MODEL_DIR)
zh_itn = Normalizer(lang="zh", operator="itn")
infer_lock = threading.Lock()
print("Qwen3-ASR-1.7B (8-bit MLX) model loaded successfully!")

LANG_IN_MAP = {
    "zh": "Chinese",
    "zh-cn": "Chinese",
    "zh-tw": "Chinese",
    "chinese": "Chinese",
    "en": "English",
    "english": "English",
    "yue": "Cantonese",
    "cantonese": "Cantonese",
    "ja": "Japanese",
    "japanese": "Japanese",
    "ko": "Korean",
    "korean": "Korean",
}

LANG_OUT_MAP = {
    "chinese": "zh",
    "english": "en",
    "cantonese": "yue",
    "japanese": "ja",
    "korean": "ko",
}


def normalize_input_language(lang: str | None) -> str | None:
    if not lang:
        return None
    key = lang.strip().lower()
    if key in ("", "auto"):
        return None
    return LANG_IN_MAP.get(key, lang.strip())


def normalize_output_language(lang: str | None) -> str:
    if not lang:
        return "zh"
    key = lang.strip().lower()
    return LANG_OUT_MAP.get(key, key)


def normalize_context(prompt: str | None) -> str | None:
    if not prompt:
        return None
    cleaned = re.sub(r"[,，、;\n\r\t]+", " ", prompt)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


@app.post("/audio/transcriptions")
@app.post("/v1/audio/transcriptions")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form(None),
    language: str = Form(None),
    prompt: str = Form(None),
    temperature: float = Form(0.0),
):
    try:
        content = await file.read()
        if not content:
            return JSONResponse({"text": ""})

        with io.BytesIO(content) as bio:
            audio_data, sample_rate = sf.read(bio, dtype="float32")

        if audio_data.ndim > 1:
            audio_data = np.mean(audio_data, axis=1)

        # Silence check: nothing heard is an empty transcript, not a guessed language.
        energy = float(np.mean(np.abs(audio_data))) if len(audio_data) > 0 else 0.0
        if energy < 1e-4:
            return JSONResponse({"text": ""})

        req_lang = normalize_input_language(language)
        ctx = normalize_context(prompt)
        with infer_lock:
            res = session.transcribe(
                (audio_data, int(sample_rate)),
                language=req_lang,
                context=ctx,
            )

        text = (res.text or "").strip()
        lang = normalize_output_language(getattr(res, "language", None))

        if text and lang in ("zh", "yue"):
            try:
                text = zh_itn.normalize(text).strip()
            except Exception as itn_err:
                print(f"ITN warning: {itn_err}", file=sys.stderr)

        if text:
            print(f"[ASR ({lang})]: {text}")

        return JSONResponse({"text": text, "language": lang})
    except Exception as e:
        # An error is a 500: answering 200 with empty text would keep the caller's backup
        # model from ever taking over.
        print(f"Transcription error: {e}", file=sys.stderr)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/owner")
async def owner_add(pid: int):
    add_owner(pid)
    return {"owners": sorted(owners)}


@app.delete("/owner")
async def owner_del(pid: int):
    del_owner(pid)
    return {"owners": sorted(owners)}


@app.get("/health")
@app.get("/")
async def health():
    return {
        "status": "ok",
        "service": "cicada-local-asr",
        "model": "qwen3-asr-1.7b-8bit",
        "owners": sorted(owners),
    }


if __name__ == "__main__":
    import uvicorn
    print(f"Starting Local ASR Server on http://127.0.0.1:{PORT} ...")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
