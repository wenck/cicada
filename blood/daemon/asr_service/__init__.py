"""Cicada's local Qwen3-ASR daemon, split by responsibility.

`local_asr_service.py` next to `tools/` is the entry point uv runs; everything it needs lives here:

- `model_files`  where the weights live and which files make a complete model (the one manifest)
- `vocabulary`   the user's terms and the model's hint budget
- `model_manager` the model's life: load, unload, status, infer, behind one lock
- `language`     the app's BCP-47 codes to what the library takes, and back
- `owners`       the watchdog that exits when every Cicada that wanted this service is gone
- `app`          the HTTP surface: handlers translate, nothing else
"""
