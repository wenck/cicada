"""ModelManager: load, unload, status and infer with a fake model, no MLX and no HTTP.

Run: python3 -m unittest discover -s tools -p 'test_*.py'

The manager must not import MLX until it loads or releases a model, so these run without the model
stack. That is why a fake loader is enough to test the state machine the old single-file daemon had
invisible inside handlers.
"""

import contextlib
import io
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from asr_service import model_manager


class FakeSession:
    def __init__(self, model_dir, delay=0.0, text="heard"):
        self.model_dir = model_dir
        self.delay = delay
        self.text = text
        self.calls = 0
        self.language = "zh"
        self.context = None

    def transcribe(self, audio, language=None, context=""):
        self.calls += 1
        self.context = context
        if self.delay:
            time.sleep(self.delay)
        self.language = language or "zh"
        return type("Result", (), {"text": self.text, "language": self.language})()


class Loader:
    """Counts loads and hands out one shared FakeSession, like the real loader hands out one model."""

    def __init__(self, delay=0.0):
        self.loads = 0
        self.session = None
        self.delay = delay
        self._lock = threading.Lock()

    def __call__(self, model_dir):
        with self._lock:
            self.loads += 1
        if self.delay:
            time.sleep(self.delay)
        self.session = FakeSession(model_dir, text="heard %d" % self.loads)
        return self.session


def manager(**kw):
    """A manager over a fake model: no MLX, no model dir, no HTTP."""
    loader = kw.pop("loader", None) or Loader()
    cleared = []
    m = model_manager.ModelManager(model_dir="/nonexistent", loader=loader,
                                   cache_clear=lambda: cleared.append(True), **kw)
    m.cleared = cleared
    return m, loader


class Lifecycle(unittest.TestCase):
    def manager(self, **kw):
        return manager(**kw)

    def test_status_is_false_until_the_first_request(self):
        m, loader = self.manager()
        self.assertEqual(m.status(), {"loaded": False})
        self.assertEqual(loader.loads, 0)

    def test_the_first_request_loads_once_and_later_ones_reuse_it(self):
        m, loader = self.manager()
        m.infer(([0.1], 16000), None, None)
        m.infer(([0.1], 16000), None, None)
        self.assertEqual(loader.loads, 1)
        self.assertEqual(m.status(), {"loaded": True})

    def test_unload_drops_the_model_and_the_next_request_loads_again(self):
        m, loader = self.manager()
        m.infer(([0.1], 16000), None, None)
        # Nothing in flight: released before it returned, and the answer says so.
        self.assertEqual(m.unload(), {"loaded": False, "pending": False})
        self.assertEqual(m.cleared, [True])  # the Metal cache was handed back, not just the session
        self.assertEqual(m.status(), {"loaded": False})
        # Already unloaded: nothing to free, still answers truthfully.
        self.assertEqual(m.unload(), {"loaded": False, "pending": False})
        m.infer(([0.1], 16000), None, None)
        self.assertEqual(loader.loads, 2)

    def test_the_context_reaches_the_model_untouched(self):
        m, loader = self.manager()
        m.infer(([0.1], 16000), "Cantonese", "Aave Curve")
        self.assertEqual((loader.session.context, loader.session.language), ("Aave Curve", "Cantonese"))
        m.infer(([0.1], 16000), None, None)
        self.assertEqual(loader.session.context, "")  # None becomes the library's empty hint

    def test_unload_while_idle_only_fires_after_the_idle_window(self):
        m, loader = self.manager(idle_seconds=10_000)
        m.infer(([0.1], 16000), None, None)
        m.unload_if_idle()
        self.assertTrue(m.status()["loaded"])
        m.idle_seconds = 0
        m.unload_if_idle()
        self.assertFalse(m.status()["loaded"])

    def test_a_manager_with_nothing_loaded_has_nothing_to_unload(self):
        m, loader = self.manager()
        self.assertEqual(m.unload(), {"loaded": False, "pending": False})
        m.unload_if_idle()
        self.assertEqual(loader.loads, 0)


class Concurrency(unittest.TestCase):
    def manager(self, **kw):
        return manager(**kw)

    def test_concurrent_first_requests_load_the_model_once(self):
        m, loader = self.manager(loader=Loader(delay=0.05))
        results = []

        def hit():
            results.append(m.infer(([0.1], 16000), None, None).text)

        threads = [threading.Thread(target=hit) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(loader.loads, 1)
        self.assertEqual(len(results), 8)
        self.assertEqual(set(results), {"heard 1"})

    def test_inference_runs_one_at_a_time(self):
        m, _ = self.manager()
        active, peak = 0, 0
        lock = threading.Lock()

        def slow_infer():
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            m.infer(([0.1], 16000), None, None)
            with lock:
                active -= 1

        # The lock is the manager's, not this test's: count overlapping transcribe calls instead.
        calls = []
        original = m._ensure_locked

        def wrapped():
            calls.append(time.monotonic())
            time.sleep(0.02)
            return original()

        m._ensure_locked = wrapped
        threads = [threading.Thread(target=slow_infer) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        gaps = [b - a for a, b in zip(calls, calls[1:])]
        self.assertTrue(all(gap >= 0.015 for gap in gaps), gaps)

    def test_unload_defers_behind_a_running_inference_and_never_cuts_it_off(self):
        # /unload must answer at once (it took 2737 ms on the old event loop and 1551 ms as a
        # blocking threadpool handler) yet still let the request in flight finish.
        m, loader = self.manager()
        m.infer(([0.1], 16000), None, None)  # load once, outside the measured window
        loader.session.delay = 0.4  # this request takes a while, like a real stretch
        started = threading.Event()
        finished = threading.Event()
        original = m._ensure_locked

        def entered_locked():
            started.set()  # set inside the inference lock: the request is really running
            return original()

        m._ensure_locked = entered_locked

        def infer():
            m.infer(([0.1], 16000), None, None)
            finished.set()

        t = threading.Thread(target=infer)
        t.start()
        self.assertTrue(started.wait(1))
        asked = time.monotonic()
        # Deferred: the answer does not wait for the inference, and it tells the truth — the model
        # is still resident and its release is pending.
        self.assertEqual(m.unload(), {"loaded": True, "pending": True})
        self.assertLess(time.monotonic() - asked, 0.05)
        self.assertFalse(finished.is_set())
        t.join()
        self.assertTrue(finished.is_set(), "the request in flight must finish")
        deadline = time.monotonic() + 2
        while (m.status()["loaded"] or m._pending_unloads) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(m.status()["loaded"])
        self.assertEqual(m._pending_unloads, 0)

    def test_a_request_after_unload_keeps_its_model(self):
        # The app's stop and a sentence already on its way can cross; the sentence must not have its
        # model dropped from under it, nor pay a second load for it. The cancellation is logged,
        # never silent, and the idle watcher remains the backstop.
        m, loader = self.manager()
        m.infer(([0.1], 16000), None, None)
        inside, release = threading.Event(), threading.Event()
        original = m._ensure_locked

        def held():
            inside.set()
            release.wait(2)
            return original()

        m._ensure_locked = held
        t = threading.Thread(target=lambda: m.infer(([0.1], 16000), None, None))
        t.start()
        self.assertTrue(inside.wait(1))
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            self.assertEqual(m.unload(), {"loaded": True, "pending": True})  # deferred, truthful
            release.set()
            t.join()
            deadline = time.monotonic() + 2
            while m._pending_unloads and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(m._pending_unloads, 0)
        self.assertIn("unload skipped (best-effort)", log.getvalue(),
                      "the skipped release must not be dropped silently")
        self.assertTrue(m.status()["loaded"], "a request after unload keeps the model it used")
        self.assertEqual(loader.loads, 1)
        # The idle watcher drops it once the request that kept it goes quiet.
        m.idle_seconds = 0
        m.unload_if_idle()
        self.assertFalse(m.status()["loaded"])
        self.assertEqual(loader.loads, 1)

    def test_status_does_not_wait_for_a_running_inference(self):
        # The 2430 ms /health stall: status() reading the pointer without the lock keeps answering
        # while a stretch is transcribed.
        m, _ = self.manager()
        m.infer(([0.1], 16000), None, None)  # load once, outside the measured window
        inside = threading.Event()
        release = threading.Event()
        original = m._ensure_locked

        def held():
            inside.set()
            release.wait(2)
            return original()

        m._ensure_locked = held
        t = threading.Thread(target=lambda: m.infer(([0.1], 16000), None, None))
        t.start()
        self.assertTrue(inside.wait(1))
        started = time.monotonic()
        self.assertEqual(m.status(), {"loaded": True})
        self.assertLess(time.monotonic() - started, 0.05)
        release.set()
        t.join()


if __name__ == "__main__":
    unittest.main()
