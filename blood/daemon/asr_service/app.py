"""The HTTP surface: handlers translate HTTP and nothing else.

EVENT-LOOP RULE — read before adding a handler.

Any handler that can block for more than a few milliseconds is a plain `def` (Starlette runs it in
its threadpool) or explicitly offloads the blocking part with `run_in_threadpool`. An `async def`
handler may only await, read a pointer or copy a small dict: it must never wait on a lock, run the
model, decode audio or touch the filesystem at length.

The rule is a guard, not a fix for something present at the commit this refactor started from
(741236e): there /health already read one pointer without a lock, /unload was already a plain `def`
and inference already went through `run_in_threadpool`. It is written down because the cost of
breaking it is silent and severe. An async /health that waited on the inference lock once answered
in 2430 ms and an async /unload holding that lock froze the loop for 2737 ms — both measured on the
revision before 741236e, both fixed there. The app probes /health with a 1 s timeout, so either
regression makes a working daemon look dead and sends listening to the backup model.

The HTTP contract the app relies on: GET /health (and /), GET/POST/DELETE /owner, POST /unload,
POST /audio/transcriptions (and /v1/...), and 500 on a failed transcription so the backup model
takes over.
"""

import io
import logging
import sys

import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, UploadFile, Form
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import owners, vocabulary
from .language import model_language, report_language
from .model_files import MODEL_NAME, REQUIRED_FILES
from .model_manager import ModelManager

logger = logging.getLogger(__name__)

app = FastAPI(title="Local Qwen3-ASR (0.6B 4-bit) Server for Cicada")
manager = ModelManager()


def transcribe_wav(content, language, prompt):
    """Decode, drop silence and run the model: everything in a request that blocks.

    Returns (payload, offered, used). A quiet or empty clip has no `language`, exactly as before.
    """
    # A numpy waveform, not a file path: the library shells out to ffmpeg for anything that is not
    # a WAV file, and Cicada already sends 16 kHz mono WAV.
    with io.BytesIO(content) as bio:
        audio_data, sample_rate = sf.read(bio, dtype="float32")
    if len(audio_data.shape) > 1:
        audio_data = np.mean(audio_data, axis=1)
    # A silent or empty clip never reaches the model, so it must not report a hint the model did not
    # see: the energy check comes first, and only a request that really infers gets budget numbers.
    energy = float(np.mean(np.abs(audio_data))) if len(audio_data) > 0 else 0.0
    if energy < 1e-4:
        return {"text": ""}, 0, 0

    # The hint's budget comes from this segment's own length, so a long stretch can afford a longer
    # word list without a short one paying for it (vocabulary.budget_for). Computed once and passed
    # in, so the logged number is the number that was used.
    segment_seconds = len(audio_data) / float(sample_rate) if sample_rate else 0.0
    budget = vocabulary.budget_for(segment_seconds)
    context, offered, used = vocabulary.context(prompt, budget=budget)
    logger.debug("vocabulary: segment=%.2fs budget=%d est_hint_ms=%.0f offered=%d used=%d",
                 segment_seconds, budget, vocabulary.hint_ms(budget), offered, used)

    res = manager.infer((audio_data, int(sample_rate)), model_language(language), context)
    text = (res.text or "").strip()
    lang = report_language(getattr(res, "language", None))
    if text:
        print(f"[ASR ({lang})]: {text}")
    if offered > used:
        print(f"vocabulary: {used}/{offered} terms fit the {budget}-char hint",
              file=sys.stderr)
    return {"text": text, "language": lang}, offered, used


@app.post("/audio/transcriptions")
@app.post("/v1/audio/transcriptions")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form(None),
    language: str = Form(None),
    prompt: str = Form(None),
    temperature: float = Form(0.0),
):
    # async only for `await file.read()`: the decode and the model are blocking and go to the
    # threadpool, so /health and /unload keep answering while a stretch is transcribed.
    try:
        content = await file.read()
        if not content:
            return JSONResponse({"text": ""})
        payload, offered, used = await run_in_threadpool(transcribe_wav, content, language, prompt)
        headers = {}
        if offered:
            # What the app offered and what the model actually heard, for a caller that wonders
            # why a term did not come through.
            headers["X-Cicada-Vocabulary-Offered"] = str(offered)
            headers["X-Cicada-Vocabulary-Used"] = str(used)
        return JSONResponse(payload, headers=headers)
    except Exception as e:
        # An error is a 500: answering 200 with empty text would keep the caller's backup
        # model from ever taking over.
        print(f"Transcription error: {e}", file=sys.stderr)
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/owner")
async def owner_add(pid: int):
    # A set insert under a lock held for microseconds: fine on the event loop.
    owners.add(pid)
    return {"owners": owners.current()}


@app.delete("/owner")
async def owner_del(pid: int):
    owners.discard(pid)
    return {"owners": owners.current()}


@app.post("/unload")
def unload():
    # The app stopped transcribing. Answers at once with the model's real state: a request already
    # running finishes first and the weights go the moment it does, so the body says loaded=True,
    # pending=True until then. Plain def, and unload() never waits for the lock (non-blocking
    # acquire), so /health keeps answering on the event loop.
    return {"status": "ok", **manager.unload()}


@app.get("/health")
@app.get("/")
async def health():
    # One pointer read, a snapshot copy and two constants: no lock, no model, no disk.
    return {"status": "ok", "service": "cicada-local-asr", "model": MODEL_NAME,
            "loaded": manager.status()["loaded"], "owners": owners.current(),
            "required_files": list(REQUIRED_FILES),
            "vocabulary_budget": vocabulary.budget_for(vocabulary.DEFAULT_SEGMENT_SECONDS)}
