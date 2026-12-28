"""Stands in for MLX's core so an unload can run without Metal."""

import os


def clear_cache():
    path = os.environ.get("STUB_MARKER")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("clear-cache 0\n")
