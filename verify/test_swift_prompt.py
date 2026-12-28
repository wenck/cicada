"""Swift side: LingClient.vocabularyPrompt and Vocabulary.limit.

The app builds the ASR `prompt` field in `LingClient.vocabularyPrompt(_:)` (Sources/Cicada/Ling.swift).
This suite compiles the shipped Swift source with swiftc (Ling.swift plus the three files it needs:
AIProviders.swift, AICheck.swift, Diagnostics.swift) and drives the real static function. Only
unrelated UI/audio symbols (`L`, `debugLog`, `DevBuild`, `appDisplayName`, `CloudHearing`) are
stubbed in the driver, the same way verify/swift/driver.swift does for LocalASRService; the function
under test is never copied or stubbed.

The tree under test defaults to this repo and can be pointed at the baseline with
`VERIFY_SWIFT_TREE=/tmp/cicada-baseline-741236e`.

Run: /tmp/cicada-verify/venv/bin/python -m pytest verify/test_swift_prompt.py -s
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TREE = Path(os.environ.get("VERIFY_SWIFT_TREE", str(HERE.parent)))
BUILD_DIR = Path("/tmp/cicada-verify/swift")

DRIVER_SWIFT = r"""
import Foundation

// Unrelated app symbols that Ling.swift / AIProviders.swift / Diagnostics.swift reference.
func L(_ key: String) -> String { key }
let appDisplayName = "Cicada"
var debugLogCapture: [String]? = []
func debugLog(_ message: String) { debugLogCapture?.append(message) }
enum DevBuild {
    static var isDev: Bool { false }
    static var supportFolder: String { "LiveSubs" }
    static let label: String? = nil
}
enum CloudHearing {
    static func wav(_ samples: [Float], sampleRate: Int = 16000) -> Data { Data() }
}

@main
struct PromptDriver {
    static func main() {
        guard CommandLine.arguments.count >= 2,
              let data = FileManager.default.contents(atPath: CommandLine.arguments[1]),
              let terms = try? JSONDecoder().decode([String].self, from: data) else {
            FileHandle.standardError.write("usage: PromptDriver <terms.json>\n".data(using: .utf8)!)
            exit(2)
        }
        let result = LingClient.vocabularyPrompt(terms)
        let json: [String: Any] = [
            "result": result ?? NSNull(),
            "bytes": result?.utf8.count ?? 0,
        ]
        let out = try! JSONSerialization.data(withJSONObject: json, options: [.sortedKeys])
        print(String(decoding: out, as: UTF8.self))
    }
}
"""

# The shipped files Ling.swift needs to compile without the rest of the app.
COMPILED_SOURCES = ["Ling.swift", "AIProviders.swift", "AICheck.swift", "Diagnostics.swift"]


def source(tree: Path, name: str) -> str:
    return (tree / "Sources/Cicada" / name).read_text(encoding="utf-8")


def digest(tree: Path) -> str:
    h = hashlib.sha256()
    h.update(DRIVER_SWIFT.encode("utf-8"))
    for name in COMPILED_SOURCES:
        h.update(name.encode("utf-8"))
        h.update((tree / "Sources/Cicada" / name).read_bytes())
    return h.hexdigest()


@pytest.fixture(scope="session")
def driver():
    """Compile the driver against this tree's real Swift sources; binary is keyed by source hash."""
    tree = TREE
    src_hash = digest(tree)
    out = BUILD_DIR / f"PromptDriver-{src_hash[:16]}"
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    driver_path = BUILD_DIR / f"PromptDriver-{src_hash[:16]}.swift"
    driver_path.write_text(DRIVER_SWIFT, encoding="utf-8")

    if out.exists() and os.environ.get("VERIFY_SKIP_BUILD") == "1":
        print(f"\nswift tree={tree} driver={out} (cached, source sha256={src_hash})")
        return out

    r = subprocess.run(
        ["swiftc", "-O", "-o", str(out), str(driver_path)]
        + [str(tree / "Sources/Cicada" / name) for name in COMPILED_SOURCES],
        capture_output=True, text=True, timeout=600,
    )
    assert r.returncode == 0, f"swiftc failed for {tree}:\n{r.stderr[-4000:]}"
    print(f"\nswift tree={tree} driver={out} source sha256={src_hash} swiftc=0")
    return out


def run_builder(driver: Path, terms: list[str]) -> str | None:
    """Call the shipped LingClient.vocabularyPrompt with `terms`; return its result or None."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(terms, f, ensure_ascii=False)
        path = Path(f.name)
    try:
        r = subprocess.run([str(driver), str(path)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"driver failed ({r.returncode}):\n{r.stdout}\n{r.stderr}"
        payload = json.loads(r.stdout.strip().splitlines()[-1])
        return payload["result"]
    finally:
        path.unlink(missing_ok=True)


def prompt_body(tree: Path) -> str:
    """The body of `LingClient.vocabularyPrompt` from the source, braces balanced."""
    src = source(tree, "Ling.swift")
    m = re.search(r"static\s+func\s+vocabularyPrompt\b", src)
    assert m, f"vocabularyPrompt not found in {tree}/Sources/Cicada/Ling.swift"
    start = src.index("{", m.end())
    depth = 0
    for i in range(start, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError("unbalanced braces in vocabularyPrompt")


def prompt_doc(tree: Path) -> str:
    """The nearest /// doc comment block above vocabularyPrompt.

    In the new tree the doc comment sits above the adjacent `vocabularyPayloadLimit` constant,
    one blank line above the function; in the baseline it is directly above the function.
    """
    src = source(tree, "Ling.swift")
    m = re.search(r"(?:nonisolated\s+)?static\s+func\s+vocabularyPrompt\b", src)
    assert m, "vocabularyPrompt not found"
    blocks = list(re.finditer(r"((?:[ \t]*///[^\n]*\n)+)", src[:m.start()]))
    assert blocks, "no doc comment above vocabularyPrompt"
    return blocks[-1].group(1)


def payload_limit(tree: Path) -> tuple[str, int]:
    """The builder's bound as the source states it: ('bytes', N) or ('chars', N)."""
    src = source(tree, "Ling.swift")
    m = re.search(r"vocabularyPayloadLimit\s*=\s*([0-9_]+)", src)
    if m:
        return ("bytes", int(m.group(1).replace("_", "")))
    # Pre-refactor tree: `if count + line.count > 800 { break }`, a character count.
    m = re.search(r"line\.count\s*>\s*(\d+)", src)
    assert m, f"no payload bound found in {tree}/Sources/Cicada/Ling.swift"
    return ("chars", int(m.group(1)))


def within_limit(result: str, tree: Path) -> bool:
    unit, limit = payload_limit(tree)
    size = len(result.encode("utf-8")) if unit == "bytes" else len(result)
    return size <= limit


def test_empty_and_whitespace_only_input_returns_nil(driver):
    """(a) Nothing to send -> nil, not an empty string."""
    assert run_builder(driver, []) is None
    assert run_builder(driver, ["", "   ", "\t\n"]) is None
    # Positive control: a real term does come back.
    assert run_builder(driver, ["Morpho"]) == "Morpho"


def test_term_with_comma_inside_parentheses_survives_intact(driver):
    """(b) The comma is inside a term, not a separator."""
    term = "Morpho (heard as 莫拉, 莫法)"
    assert run_builder(driver, [term]) == term
    assert run_builder(driver, ["巡检", term]) == "巡检\n" + term


def test_payload_utf8_size_never_exceeds_limit(driver):
    """(c) A list far larger than the bound is cut to fit, measured in the bound's own unit."""
    terms = [f"词{i:04d} (heard as 错{i:04d}, 误{i:04d})" for i in range(2000)]
    result = run_builder(driver, terms)
    assert result is not None
    unit, limit = payload_limit(TREE)
    size = len(result.encode("utf-8")) if unit == "bytes" else len(result)
    print(f"\n(c) {len(terms)} terms -> {len(result.splitlines())} lines, {size} {unit}, limit {limit}")
    assert size <= limit, f"payload {size} {unit} exceeds {limit} {unit}"


def test_truncation_lands_on_a_whole_term_boundary(driver):
    """(d) Every line is a complete input term; the next term would not fit."""
    terms = [
        f"Term{i:03d} (heard as x{i:03d}, x{(i + 1) % 1000:03d}) " + "a" * 200
        for i in range(400)
    ]
    result = run_builder(driver, terms)
    assert result is not None
    lines = result.split("\n")
    assert 0 < len(lines) < len(terms)
    assert all(line in set(terms) for line in lines), (
        "a line is not a complete input term (prefix or split):\n"
        + repr([line[:80] for line in lines[-3:]])
    )
    unit, limit = payload_limit(TREE)
    next_term = terms[len(lines)]
    extended = (result + "\n" + next_term).encode("utf-8") if unit == "bytes" else result + "\n" + next_term
    assert len(extended) > limit, f"result could have included one more whole term under limit {limit}"
    print(f"\n(d) kept {len(lines)} of {len(terms)} whole terms, limit {limit} {unit}")

    # A single term larger than the whole bound yields nil, never a fragment.
    huge = "a" * (limit + 1)
    assert run_builder(driver, [huge]) is None


def test_vocabulary_prompt_has_no_term_count_cap():
    """(2) The request builder itself must not cap the number of terms."""
    body = prompt_body(TREE)
    assert not re.search(r"prefix\s*\(", body), (
        "vocabularyPrompt truncates by term count:\n" + body
    )
    assert not re.search(r"count\s*[<>]=?\s*\d+", body), (
        "vocabularyPrompt has a numeric term-count cap:\n" + body
    )
    assert not re.search(r"\.limit\b", body), (
        "vocabularyPrompt consults Vocabulary.limit:\n" + body
    )


def test_vocabulary_prompt_doc_says_daemon_owns_the_cap():
    """(2) The builder's doc comment names the daemon as the owner of the cap."""
    doc = prompt_doc(TREE)
    assert re.search(r"daemon\s+owns\b[^.]*\bcap\b", doc, re.IGNORECASE), (
        "vocabularyPrompt doc comment does not say the daemon owns the cap:\n" + doc
    )


def test_vocabulary_limit_is_a_list_size_limit():
    """(2) limit = 300 bounds the stored/offered list; it is not a request-payload cap."""
    vocab = source(TREE, "Vocabulary.swift")
    assert re.search(r"static\s+let\s+limit\s*=\s*300\b", vocab), "Vocabulary.limit is not 300"
    assert vocab.count("terms.count < Self.limit") >= 2, (
        "add/import do not enforce the list-size limit (expected two guards)"
    )
    assert re.search(r"func\s+promptLines\b.*?\.prefix\(\s*Self\.limit\s*\)", vocab, re.S), (
        "promptLines no longer bounds the offered list by Self.limit"
    )
    assert not re.search(r"\.limit\b", prompt_body(TREE)), (
        "vocabularyPrompt uses Vocabulary.limit as a request cap"
    )


def test_300_term_round_trip_survives_whole(driver):
    """(3) A full 300-term list in the app's real format goes out intact, under the limit."""
    terms = [
        f"Term{i:03d} (heard as 词{i:03d}, 词{(i % 300) + 1:03d})"
        for i in range(1, 301)
    ]
    assert len(terms) == 300
    result = run_builder(driver, terms)
    assert result is not None
    lines = result.split("\n")
    unit, limit = payload_limit(TREE)
    size = len(result.encode("utf-8")) if unit == "bytes" else len(result)
    print(f"\n(3) 300 terms -> {len(lines)} lines, {size} {unit}, limit {limit} {unit}")
    assert len(lines) == 300, f"only {len(lines)} of 300 terms survived"
    assert lines == terms, "a term was altered or split"
    assert size <= limit, f"payload {size} {unit} exceeds limit {limit} {unit}"
