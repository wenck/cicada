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
"""Entry point for Cicada's local Qwen3-ASR daemon; the code lives in `asr_service/` beside it.

The app runs this file under `uv run`, which resolves the script's dependencies above. Everything
else — HTTP surface, model lifecycle, vocabulary policy, language mapping, the required-file
manifest — is a module in `asr_service/`, split by responsibility. Event-loop rule: see
`asr_service/app.py`.
"""

import argparse
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from asr_service.model_files import check_model_files, model_manifest  # noqa: E402

PORT = int(os.environ.get("CICADA_ASR_PORT", "8000"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cicada's local Qwen3-ASR daemon")
    ap.add_argument("--required-files", action="store_true",
                    help="print the model directory and files this daemon requires, as JSON, and exit")
    args = ap.parse_args(argv)
    if args.required_files:
        # The app reads this instead of keeping its own copies of the directory and the list.
        # Answered before the HTTP surface is imported, so it works on a machine where the model
        # stack cannot load.
        print(json.dumps(model_manifest()))
        return 0
    if not check_model_files():
        return 1

    from asr_service import app as surface
    from asr_service import owners

    owners.start(os.environ.get("CICADA_OWNER_PID"))
    threading.Thread(target=surface.manager.watch_idle, daemon=True).start()

    import uvicorn

    # The vocabulary policy is auditable from a real session: each request logs its segment length,
    # the budget that length afforded and how many terms were offered and used.
    import logging

    # Only this daemon's own log at DEBUG: turning the root logger to DEBUG would also make every
    # library (asyncio, mlx, http clients) print on a live session.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("asr_service.app").setLevel(logging.DEBUG)
    print(f"Starting Local ASR Server on http://127.0.0.1:{PORT} ...")
    uvicorn.run(surface.app, host="127.0.0.1", port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
