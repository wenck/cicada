"""Score one slice of a recorded meeting through a running daemon, CER by tools/audio-probe/probe.py.

The audio is the app's own recording (16 kHz mono). The slice is cut with afconvert into 16 kHz mono
16-bit WAV, sent as one /audio/transcriptions request, and the returned text is scored against the
record's own lines in the same window with probe.py's `distance` (imported, not re-implemented).

Run: python tools/cer_slice.py <base_url> <session dir> <start s> <seconds> <out prefix>
Prints a JSON line and writes <prefix>.txt (what the daemon said), <prefix>.ref.txt (the reference),
and <prefix>.json (the record: command inputs, md5s, CER).
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def load_distance():
    """probe.py's own `distance`, taken from its source.

    probe.py imports the Linux app's translator at module load, which needs a package this
    machine has no reason to install; the metric itself is four lines of pure Python. It is
    exec'd from the file, so the definition scored here is the file's, not a copy of it.
    """
    import ast
    path = os.path.join(HERE, "..", "..", "tools", "audio-probe", "probe.py")
    if not os.path.exists(path):
        path = "/tmp/cicada-baseline-741236e/tools/audio-probe/probe.py"
    tree = ast.parse(open(path, encoding="utf-8").read())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "distance")
    namespace = {"re": __import__("re")}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, "exec"), namespace)
    return namespace["distance"], path


distance, DISTANCE_SOURCE = load_distance()


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def reference(session_dir, start, seconds):
    """The record's own recognized lines in [start, start+seconds), joined in order."""
    record = json.load(open(os.path.join(session_dir, "session.json"), encoding="utf-8"))
    lines = [l for l in record["lines"] if start <= l["t"] < start + seconds]
    return "".join(l["src"] for l in lines).strip(), len(lines)


def cut(session_dir, start, seconds, out_wav):
    """The window as 16 kHz mono 16-bit WAV, seeked by frame so the slice is exact.

    --offset takes input frames (16000 per second here), so the window is sample-accurate and the
    same on both daemons: the slice's md5 is part of the record.
    """
    src = os.path.join(session_dir, "system.m4a")
    subprocess.run([
        "afconvert", src, out_wav, "-f", "WAVE", "-d", "LEI16@16000", "-c", "1",
        "--offset", str(int(start * 16000)),
    ], check=True, capture_output=True)
    # --offset seeks but does not stop: keep exactly `seconds` with the same tool.
    import wave
    with wave.open(out_wav) as w:
        frames = w.readframes(int(seconds * 16000))
        params = w.getparams()
    trimmed = out_wav + ".trim.wav"
    with wave.open(trimmed, "wb") as w:
        w.setparams(params)
        w.writeframes(frames)
    os.replace(trimmed, out_wav)
    return out_wav


def post(base_url, wav_path, fields=None):
    boundary = "----cicada-cer"
    with open(wav_path, "rb") as f:
        audio = f.read()
    body = b""
    for name, value in (fields or {}).items():
        body += (f"--{boundary}\r\n"
                 f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                 f"{value}\r\n").encode()
    body += (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="slice.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode() + audio + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/audio/transcriptions", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.status, dict(r.headers), r.read()


def main():
    base_url, session_dir, start, seconds, prefix = (
        sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
    ref_text, n_lines = reference(session_dir, start, seconds)
    work = tempfile.mkdtemp(prefix="cer-slice-")
    wav = os.path.join(work, "slice.wav")
    cut(session_dir, start, seconds, wav)

    # The same fields the app sends, so the vocabulary path is exercised, not bypassed.
    fields = {}
    prompt_path = os.environ.get("VERIFY_PROMPT")
    if prompt_path:
        fields["prompt"] = open(prompt_path, encoding="utf-8").read().strip()
    if os.environ.get("VERIFY_MODEL"):
        fields["model"] = os.environ["VERIFY_MODEL"]
    if os.environ.get("VERIFY_LANGUAGE"):
        fields["language"] = os.environ["VERIFY_LANGUAGE"]
    status, headers, payload = post(base_url, wav, fields)
    body = json.loads(payload)
    heard = (body.get("text") or "").strip()
    open(prefix + ".txt", "w", encoding="utf-8").write(heard + "\n")
    open(prefix + ".ref.txt", "w", encoding="utf-8").write(ref_text + "\n")

    cer = distance(heard, ref_text)
    # The raw edit distance behind the rate, for an auditable denominator.
    import ast as _ast
    import re as _re
    def _norm(t):
        t = _re.sub(r"[^\w]+", " ", t.lower()).strip()
        return t.split() if _re.search(r"[a-z]", t) and not _re.search(r"[぀-鿿가-힯]", t) else list(t.replace(" ", ""))
    x, y = _norm(heard), _norm(ref_text)
    prev = list(range(len(y) + 1))
    for i, cx in enumerate(x, 1):
        cur = [i]
        for j, cy in enumerate(y, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cx != cy)))
        prev = cur
    edit_distance = prev[-1]
    record = {
        "daemon": base_url,
        "session": session_dir,
        "start": start,
        "seconds": seconds,
        "reference_lines": n_lines,
        "reference_chars": len(ref_text),
        "heard_chars": len(heard),
        "cer": round(cer, 4),
        "edit_distance": edit_distance,
        "reference_units": len(y),
        "status": status,
        "heard_md5": hashlib.md5(heard.encode()).hexdigest(),
        "reference_md5": hashlib.md5(ref_text.encode()).hexdigest(),
        "slice_md5": md5(wav),
        "distance_source": DISTANCE_SOURCE,
        "fields": {k: (len(v) if k == "prompt" else v) for k, v in fields.items()},
        "prompt_sha256": hashlib.sha256(fields["prompt"].encode()).hexdigest() if "prompt" in fields else None,
        "vocabulary_offered": headers.get("x-cicada-vocabulary-offered"),
        "vocabulary_used": headers.get("x-cicada-vocabulary-used"),
        "heard": heard,
    }
    json.dump(record, open(prefix + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in record.items() if k != "heard"}, ensure_ascii=False))
    print("heard head:", heard[:120])
    print("ref   head:", ref_text[:120])


if __name__ == "__main__":
    main()
