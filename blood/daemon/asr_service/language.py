"""The app's language codes to what the ASR library takes, and what /health reports back."""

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
    from mlx_qwen3_asr.tokenizer import canonicalize_language

    return canonicalize_language(lang.strip())


def report_language(lang):
    if not lang:
        return "zh"
    key = lang.strip().lower()
    return LANG_OUT.get(key, key)
