# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "fastapi",
#     "uvicorn",
#     "python-multipart",
#     "mlx-qwen3-asr",
#     "soundfile",
#     "numpy",
# ]
# ///

import gc
import io
import os
import re
import sys
import threading
import time
import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, UploadFile, Form
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
import mlx.core as mx
from mlx_qwen3_asr import Session
from mlx_qwen3_asr.tokenizer import canonicalize_language

app = FastAPI(title="Local Qwen3-ASR (0.6B 4-bit) Server for Cicada")

PORT = int(os.environ.get("CICADA_ASR_PORT", "8000"))

# 4-bit MLX, ~675 MB. The 1.7B 8-bit model was tried and rejected for disk size.
MODEL_DIR = os.path.expanduser("~/.cache/asr_models/qwen3-asr-0.6b-4bit")
MODEL_NAME = "qwen3-asr-0.6b-4bit"
# config.json alone does not prove the model can load: check the weights too, so a half-copied
# directory fails here instead of serving a healthy endpoint that 500s every request.
_REQUIRED = ("config.json", "model.safetensors", "tokenizer_config.json")
_missing = [f for f in _REQUIRED if not os.path.exists(os.path.join(MODEL_DIR, f))]
if _missing:
    print(f"Error: model incomplete at {MODEL_DIR}: missing {', '.join(_missing)}", file=sys.stderr)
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

# Loaded on the first request, dropped when the app stops transcribing (POST /unload) and, as a
# backstop, after a stretch with no request. The process stays up: the app starts it on launch and
# on a settings change, never when a meeting starts, so exiting here would leave the next meeting
# with nothing to hear it.
IDLE_UNLOAD = float(os.environ.get("CICADA_ASR_IDLE", "1200"))
session = None
last_used = time.monotonic()
infer_lock = threading.Lock()


def model_loaded():
    # No lock: a reading of one pointer. Waiting for infer_lock here would hold /health behind a
    # whole stretch of transcription, and the app probes it with a 1 s timeout.
    return session is not None


def ensure_session():
    # Caller holds infer_lock. A request that arrives while idle pays the load, about 2 s, once.
    global session, last_used
    if session is None:
        print(f"Loading Qwen3-ASR-0.6B (4-bit MLX) model from {MODEL_DIR}...", file=sys.stderr)
        session = Session(model=MODEL_DIR)
        print("Qwen3-ASR-0.6B (4-bit MLX) model loaded.", file=sys.stderr)
    last_used = time.monotonic()
    return session


def release_session():
    # Drop the weights and hand the GPU cache back. Under infer_lock, so never mid-request.
    # session = None alone leaves the arrays in MLX's pool: gc.collect() frees them, then the
    # cache call returns the Metal buffers.
    global session
    session = None
    gc.collect()
    mx.clear_cache()
    print("model unloaded, idle", file=sys.stderr)


def watch_idle():
    while True:
        threading.Event().wait(30)
        with infer_lock:
            if session is not None and time.monotonic() - last_used >= IDLE_UNLOAD:
                release_session()


def infer(audio, language, context):
    # One stretch at a time, and the idle watcher cannot drop the model under it.
    with infer_lock:
        return ensure_session().transcribe(audio, language=language, context=context or "")


threading.Thread(target=watch_idle, daemon=True).start()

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
    # The model takes them as a domain hint: space-separated words, not a sentence. A long list
    # is cut at a word so it cannot crowd the audio out of the prompt.
    if not prompt:
        return None
    cleaned = re.sub(r"[,，、;；\n\r\t]+", " ", prompt)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > 200:
        cut = cleaned.rfind(" ", 0, 200)
        cleaned = cleaned[: cut if cut > 0 else 200].rstrip()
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
        # The model is blocking C code: run it off the event loop, so /health (which the app probes
        # with a 1 s timeout) still answers while a stretch is being transcribed.
        res = await run_in_threadpool(infer, (audio_data, int(sample_rate)), req_lang, ctx)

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

@app.post("/unload")
def unload():
    # The app stopped transcribing. Wait out a request already running, then drop the weights.
    # Plain def: FastAPI runs it in the threadpool, so waiting for infer_lock does not freeze the
    # event loop that /health answers on.
    with infer_lock:
        if session is not None:
            release_session()
    return {"status": "ok", "loaded": False}


@app.get("/health")
@app.get("/")
async def health():
    return {"status": "ok", "service": "cicada-local-asr", "model": MODEL_NAME,
            "loaded": model_loaded(), "owners": sorted(owners)}

if __name__ == "__main__":
    import uvicorn
    print(f"Starting Local ASR Server on http://127.0.0.1:{PORT} ...")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
