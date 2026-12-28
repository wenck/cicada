# /// script
# requires-python = ">=3.10"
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
from mlx_qwen3_asr.tokenizer import canonicalize_language

app = FastAPI(title="Local Qwen3-ASR (0.6B 4-bit) Server for Cicada")

PORT = int(os.environ.get("CICADA_ASR_PORT", "8000"))

# 4-bit MLX, ~675 MB. The 1.7B 8-bit model was tried and rejected for disk size.
MODEL_DIR = os.path.expanduser("~/.cache/asr_models/qwen3-asr-0.6b-4bit")
MODEL_NAME = "qwen3-asr-0.6b-4bit"
if not os.path.exists(os.path.join(MODEL_DIR, "config.json")):
    print(f"Error: Model not found at {MODEL_DIR}", file=sys.stderr)
    sys.exit(1)

# Owner PIDs (Cicada apps that want this service up). The watchdog exits the process when every
# owner is gone, however it went away: a quit, SIGTERM, kill -9 or a crash all end the owner PID.
# Started without an owner (run by hand) it never exits on its own.
owners = set()
had_owner = False
owners_lock = threading.Lock()


def add_owner(pid):
    global had_owner
    with owners_lock:
        owners.add(pid)
        had_owner = True


def del_owner(pid):
    with owners_lock:
        owners.discard(pid)


def pid_alive(pid):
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

print(f"Loading Qwen3-ASR-0.6B (4-bit MLX) model from {MODEL_DIR}...")
session = Session(model=MODEL_DIR)
infer_lock = threading.Lock()
print("Qwen3-ASR-0.6B (4-bit MLX) model loaded successfully!")

# Codes the app sends (BCP-47, region stripped) that the library's alias table does not know.
# Everything else goes through canonicalize_language, which already maps zh/en/ja/ko and friends.
EXTRA_LANG = {
    "yue": "Cantonese",
    "zh-hk": "Cantonese",
    "zh-yue": "Cantonese",
    "cantonese": "Cantonese",
}

# What /health and the JSON `language` field report back. Unknown names pass through lowercased.
LANG_OUT = {
    "chinese": "zh",
    "english": "en",
    "cantonese": "yue",
    "japanese": "ja",
    "korean": "ko",
}


def model_language(lang):
    # None leaves language detection to the model. A speech model treats a code as an order, so
    # the app sends none; this is for a caller that does.
    if not lang:
        return None
    key = lang.strip().lower().replace("_", "-")
    if key in ("", "auto"):
        return None
    if key in EXTRA_LANG:
        return EXTRA_LANG[key]
    return canonicalize_language(lang.strip())


def report_language(lang):
    if not lang:
        return "zh"
    key = lang.strip().lower()
    return LANG_OUT.get(key, key)


def vocabulary_context(prompt):
    # The app sends the user's terms as the OpenAI `prompt` field, only to this loopback service.
    # The model takes them as a domain hint: space-separated words, not a sentence.
    if not prompt:
        return None
    cleaned = re.sub(r"[,，、;；\n\r\t]+", " ", prompt)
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

        # A numpy waveform, not a file path: the library shells out to ffmpeg for anything that
        # is not a WAV file, and Cicada already sends 16 kHz mono WAV.
        with io.BytesIO(content) as bio:
            audio_data, sample_rate = sf.read(bio, dtype="float32")

        if len(audio_data.shape) > 1:
            audio_data = np.mean(audio_data, axis=1)

        energy = float(np.mean(np.abs(audio_data))) if len(audio_data) > 0 else 0.0
        if energy < 1e-4:
            return JSONResponse({"text": ""})

        req_lang = model_language(language)
        ctx = vocabulary_context(prompt)
        with infer_lock:
            res = session.transcribe(
                (audio_data, int(sample_rate)),
                language=req_lang,
                context=ctx or "",
            )

        text = (res.text or "").strip()
        lang = report_language(getattr(res, "language", None))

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
    return {"status": "ok", "service": "cicada-local-asr", "model": MODEL_NAME, "owners": sorted(owners)}

if __name__ == "__main__":
    import uvicorn
    print(f"Starting Local ASR Server on http://127.0.0.1:{PORT} ...")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
