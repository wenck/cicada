"""Handler-level tests of the HTTP surface, in process (Starlette TestClient), no MLX.

Run: python3 -m unittest discover -s tools -p 'test_*.py'

IN PROCESS ON PURPOSE: these check the translation layer — status codes, JSON shape, headers,
which form field reaches the model, and the event-loop rule with a fake slow model. They are fast
and need no weights. They do NOT prove the daemon starts, binds a port, serves, or exits: that is
tools/test_process.py, which launches a real child process and talks real HTTP to it.

The model is replaced with a fake session, so these check the contract the app relies on and the
event-loop rule: /health and /unload must answer while a slow inference is running. In the old
single-file daemon /health was an `async def` that waited on the inference lock and answered in
2430 ms; /unload held the same lock on the event loop for 2737 ms.
"""

import io
import os
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient

from asr_service import app as surface
from asr_service import model_files, owners, vocabulary
from asr_service.model_manager import ModelManager


class SlowSession:
    """Stands in for the Qwen session: records its calls, optionally sleeps like real inference."""

    def __init__(self, delay=0.0, text="你好", language="Chinese", fail=None):
        self.delay = delay
        self.text = text
        self.language = language
        self.fail = fail
        self.calls = []
        self.entered = threading.Event()

    def transcribe(self, audio, language=None, context=""):
        self.entered.set()
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError(self.fail)
        self.calls.append({"audio": audio, "language": language, "context": context})
        return type("Result", (), {"text": self.text, "language": self.language})()


def wav(samples=8000, value=0.3):
    """A 16 kHz mono 16-bit WAV of `samples` samples; value 0 is silence."""
    data = b"".join(struct.pack("<h", int(value * 32767)) for _ in range(samples))
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" + struct.pack("<I", len(data))
    return header + data


class Surface(unittest.TestCase):
    def setUp(self):
        self.session = SlowSession()
        self.manager = ModelManager(model_dir="/nonexistent", loader=lambda d: self.session,
                                    cache_clear=lambda: None)
        self.original = surface.manager
        surface.manager = self.manager
        owners._owners.clear()
        owners._had_owner = False
        self.client = TestClient(surface.app)

    def tearDown(self):
        surface.manager = self.original
        owners._owners.clear()
        owners._had_owner = False

    def post_audio(self, prompt=None, data=None, language=None, **kw):
        form = {}
        if prompt is not None:
            form["prompt"] = prompt
        if language is not None:
            form["language"] = language
        return self.client.post("/audio/transcriptions",
                                files={"file": ("a.wav", data if data is not None else wav(), "audio/wav")},
                                data=form, **kw)

    # -- the contract the app depends on -----------------------------------------------------

    def test_health_names_the_service_and_the_model(self):
        body = self.client.get("/health").json()
        self.assertEqual((body["status"], body["service"], body["model"]),
                         ("ok", "cicada-local-asr", model_files.MODEL_NAME))
        self.assertFalse(body["loaded"])
        self.assertEqual(self.client.get("/").json(), body)

    def test_health_reports_the_required_files_and_the_vocabulary_budget(self):
        # Literal values, not the same constants the handler reads: a silent change to either must
        # fail here. config.json alone used to look complete while every request 500ed.
        body = self.client.get("/health").json()
        self.assertEqual(body["required_files"],
                         ["config.json", "model.safetensors", "tokenizer_config.json"])
        # The budget is adaptive; /health reports the one for the app's default segment.
        self.assertEqual(body["vocabulary_budget"], vocabulary.budget_for(vocabulary.DEFAULT_SEGMENT_SECONDS))

    def test_health_follows_loaded_after_a_request_and_after_unload(self):
        self.post_audio()
        self.assertTrue(self.client.get("/health").json()["loaded"])
        self.assertEqual(self.client.post("/unload").json(),
                         {"status": "ok", "loaded": False, "pending": False})
        self.assertFalse(self.client.get("/health").json()["loaded"])

    def test_unload_with_nothing_loaded_reports_unloaded(self):
        self.assertEqual(self.client.post("/unload").json(),
                         {"status": "ok", "loaded": False, "pending": False})
        self.assertFalse(self.client.get("/health").json()["loaded"])

    def test_owners_add_and_remove(self):
        self.assertEqual(self.client.post("/owner", params={"pid": 4242}).json(), {"owners": [4242]})
        self.assertEqual(self.client.get("/health").json()["owners"], [4242])
        self.assertEqual(self.client.delete("/owner", params={"pid": 4242}).json(), {"owners": []})

    def test_transcription_answers_text_and_language(self):
        r = self.post_audio()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"text": "你好", "language": "zh"})

    def test_the_v1_path_is_the_same_endpoint(self):
        r = self.client.post("/v1/audio/transcriptions",
                             files={"file": ("a.wav", wav(), "audio/wav")})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["text"], "你好")

    def test_empty_audio_is_empty_text_without_loading_the_model(self):
        self.assertEqual(self.post_audio(data=b"").json(), {"text": ""})
        self.assertFalse(self.manager.status()["loaded"])

    def test_silence_is_empty_text_without_loading_the_model(self):
        self.assertEqual(self.post_audio(data=wav(value=0.0)).json(), {"text": ""})
        self.assertFalse(self.manager.status()["loaded"])

    def test_a_failed_transcription_is_a_500_so_the_backup_model_takes_over(self):
        self.session.fail = "model exploded"
        r = self.post_audio()
        self.assertEqual(r.status_code, 500)
        self.assertIn("model exploded", r.json()["error"])

    def test_bad_audio_is_a_500(self):
        r = self.post_audio(data=b"not a wav file")
        self.assertEqual(r.status_code, 500)

    # -- the vocabulary policy, as the app sees it --------------------------------------------

    def test_a_short_list_reaches_the_model_whole(self):
        r = self.post_audio(prompt="Aave\nCurve\nPendle")
        self.assertEqual(self.session.calls[-1]["context"], "Aave Curve Pendle")
        self.assertEqual(r.headers["X-Cicada-Vocabulary-Offered"], "3")
        self.assertEqual(r.headers["X-Cicada-Vocabulary-Used"], "3")

    def test_a_list_over_the_budget_is_cut_at_a_whole_term_and_the_counts_say_so(self):  # noqa: D401
        # Sized off the budget so it exceeds it whatever the value is: 10 terms of 100 characters
        # cannot fit. A character cut would leave a fragment; the whole-term rule leaves fewer
        # whole terms, and the headers must report both numbers.
        budget = vocabulary.budget_for(vocabulary.DEFAULT_SEGMENT_SECONDS)
        terms = ["term-%02d-%s" % (i, "x" * 92) for i in range(budget // 100 + 10)]
        r = self.post_audio(prompt="\n".join(terms))
        context = self.session.calls[-1]["context"]
        offered = int(r.headers["X-Cicada-Vocabulary-Offered"])
        used = int(r.headers["X-Cicada-Vocabulary-Used"])
        self.assertEqual(offered, len(terms))
        self.assertLess(used, offered)
        self.assertEqual(context, " ".join(terms[:used]))  # whole terms, in order, nothing split
        self.assertLessEqual(len(context), budget)

    def test_a_long_list_is_budgeted_by_the_segment_and_never_split(self):
        # The hint's budget follows the segment: a 30 s stretch affords far more terms than an 8 s
        # one, and whatever fits is whole terms. The old 200-char cap kept ~8 terms plus a fragment.
        terms = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300)]
        short = self.post_audio(prompt="\n".join(terms), data=wav(samples=8 * 16000))
        used_short = int(short.headers["X-Cicada-Vocabulary-Used"])
        long = self.post_audio(prompt="\n".join(terms), data=wav(samples=30 * 16000))
        used_long = int(long.headers["X-Cicada-Vocabulary-Used"])
        self.assertEqual(short.headers["X-Cicada-Vocabulary-Offered"], "300")
        self.assertGreater(used_long, used_short)
        self.assertLess(used_short, 300)  # a short segment cannot take the whole list
        for used, segment in ((used_short, 8), (used_long, 30)):
            self.assertEqual(used, vocabulary.context("\n".join(terms), segment_seconds=segment)[2])
            self.assertLessEqual(vocabulary.hint_ms(vocabulary.budget_for(segment)), 0.20 * segment * 1000)
        # Whole terms, in order: no term reaches the model in pieces.
        self.assertEqual(self.session.calls[-2]["context"], " ".join(terms[:used_short]))
        self.assertEqual(self.session.calls[-1]["context"], " ".join(terms[:used_long]))

    def test_no_prompt_means_no_vocabulary_headers(self):
        r = self.post_audio()
        self.assertNotIn("X-Cicada-Vocabulary-Offered", r.headers)
        self.assertEqual(self.session.calls[-1]["context"], "")

    # The event-loop rule (health/unload answering during a real inference) is proved against a
    # real child process in tools/test_process.py, not here: an in-process fake cannot show what a
    # separate process does with its own event loop.


if __name__ == "__main__":
    unittest.main()
