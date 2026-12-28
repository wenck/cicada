"""The library's language aliases, as far as the daemon uses them."""

_ALIASES = {
    "zh": "Chinese", "zh-cn": "Chinese", "chinese": "Chinese",
    "en": "English", "en-us": "English", "english": "English",
    "ja": "Japanese", "japanese": "Japanese", "ko": "Korean", "korean": "Korean",
}


def canonicalize_language(lang):
    key = str(lang).strip().lower().replace("_", "-")
    if key in _ALIASES:
        return _ALIASES[key]
    raise ValueError(f"stub: unsupported language {lang!r}")
