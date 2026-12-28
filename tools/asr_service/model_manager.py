"""The model's whole life — load, unload, status, inference — behind one lock.

Handlers translate HTTP and call this; none of them touch the weights. Inference and unload take
the lock, so a stretch is never cut off mid-request and the idle watcher cannot drop the model under
it. `status()` deliberately reads one pointer without the lock: waiting there would put /health
behind a whole transcription, which is the 2430 ms stall this class exists to end.
"""

import gc
import os
import sys
import threading
import time

from .model_files import MODEL_DIR

# Loaded on the first request, dropped when the app stops transcribing (POST /unload) and, as a
# backstop, after a stretch with no request. The process stays up: the app starts it on launch and
# on a settings change, never when a meeting starts, so exiting here would leave the next meeting
# with nothing to hear it.
IDLE_UNLOAD = float(os.environ.get("CICADA_ASR_IDLE", "1200"))


def load_session(model_dir):
    # Imported here, not at module import: a process that only prints the required-file list or
    # answers /health must not pull MLX and its Metal setup in.
    from mlx_qwen3_asr import Session

    print(f"Loading Qwen3-ASR-0.6B (4-bit MLX) model from {model_dir}...", file=sys.stderr)
    session = Session(model=model_dir)
    print("Qwen3-ASR-0.6B (4-bit MLX) model loaded.", file=sys.stderr)
    return session


def clear_metal_cache():
    # Imported here, not at module import: a process that only prints the required-file list or
    # answers /health must not pull MLX and its Metal setup in.
    import mlx.core as mx

    mx.clear_cache()


class ModelManager:
    def __init__(self, model_dir=MODEL_DIR, idle_seconds=IDLE_UNLOAD, loader=load_session,
                 cache_clear=clear_metal_cache):
        self.model_dir = model_dir
        self.idle_seconds = idle_seconds
        self._loader = loader
        self._cache_clear = cache_clear
        self._lock = threading.Lock()
        # Guards the count of deferred releases. Separate from `_lock` so `unload()` can record a
        # deferral without waiting behind the inference that forced it.
        self._pending_lock = threading.Lock()
        self._pending_unloads = 0
        self._session = None
        self._last_used = time.monotonic()

    def status(self):
        return {"loaded": self._session is not None}

    def _ensure_locked(self):
        # Caller holds the lock. A request that arrives while idle pays the load, about 2 s, once.
        if self._session is None:
            self._session = self._loader(self.model_dir)
        self._last_used = time.monotonic()
        return self._session

    def infer(self, audio, language, context):
        with self._lock:
            return self._ensure_locked().transcribe(audio, language=language, context=context or "")

    def _release_locked(self):
        # session = None alone leaves the arrays in MLX's pool: gc.collect() frees them, then the
        # cache call returns the Metal buffers (255 MB floor without it, 84 MB with).
        if self._session is None:
            return False
        self._session = None
        gc.collect()
        self._cache_clear()
        print("model unloaded, idle", file=sys.stderr)
        return True

    def unload(self):
        """Release the weights without making the caller wait for a request in flight.

        Returns the model's real state at the moment the answer is given, as
        {"loaded": bool, "pending": bool}:
          - {"loaded": False, "pending": False}: nothing is resident (released now, or there was
            nothing to release).
          - {"loaded": True, "pending": True}: a request is in flight, so the release is deferred
            behind it and the model is still resident. Callers must report loaded=True, never
            claim the model is unloaded; /health keeps saying loaded=True until the release runs.
          - {"loaded": False, "pending": True}: a first request is still loading the model, so
            nothing is resident yet but a release is queued behind it.

        /unload means "stopped transcribing", so the request running when it arrives is the last
        one and finishes first: the release happens as soon as the lock is free. A request that
        arrives *after* this call *usually* keeps the model it loaded — dropping it then would make
        the next sentence pay a 2 s load for nothing — but that is best-effort, not a guarantee: a
        request queued behind the in-flight inference can lose the lock race to the release thread,
        which then unloads. Either way it is observable (the log line below, and /health), and the
        idle watcher is the backstop.
        """
        asked = time.monotonic()
        if self._lock.acquire(blocking=False):
            try:
                self._release_locked()
                return {"loaded": False, "pending": False}
            finally:
                self._lock.release()
        with self._pending_lock:
            self._pending_unloads += 1
        threading.Thread(target=self._release_when_free, args=(asked,), daemon=True).start()
        return {"loaded": self._session is not None, "pending": True}

    def _release_when_free(self, asked):
        try:
            with self._lock:
                if self._last_used > asked:
                    print("unload skipped (best-effort): a request that started after /unload "
                          "kept the model loaded; the idle watcher will drop it", file=sys.stderr)
                    return
                self._release_locked()
        finally:
            with self._pending_lock:
                self._pending_unloads -= 1

    def unload_if_idle(self):
        with self._lock:
            if self._session is not None and time.monotonic() - self._last_used >= self.idle_seconds:
                self._release_locked()

    def watch_idle(self):
        """Drops the model after `idle_seconds` without a request; run it on a daemon thread."""
        while True:
            threading.Event().wait(30)
            self.unload_if_idle()
