"""The model manifest: reading it, and checking a model file against it."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from maple_solver.manifest import (
    UNKNOWN,
    ModelEntry,
    ModelError,
    ModelFault,
    check_file,
    read_manifest,
    sha256_of,
)

ROOT = Path(__file__).resolve().parents[3]
REPOSITORY_MANIFEST = ROOT / "assets" / "models.toml"

ENTRY = """
[[model]]
id = "thing"
file = "sub/thing.onnx"
settings = "sub/thing.json"
size_bytes = 5
sha256 = "ABCDEF"
research_commit = "unknown"
added_in = "abc1234"

[[model.evaluation]]
metric = "share right"
value = 0.9
out_of = 1
dataset = "some crops"
source = "a test"
"""


def _manifest(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "models.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_repository_manifest_lists_the_rune_model_with_what_is_known():
    manifest = read_manifest(REPOSITORY_MANIFEST)
    rune = manifest.entry("rune")
    assert rune.file == ROOT / "assets" / "detection" / "rune" / "rune_yolov4_mish_416.onnx"
    assert rune.settings == ROOT / "assets" / "detection" / "rune" / "rune.json"
    assert rune.size_bytes == 255764701
    assert len(rune.sha256) == 64
    assert rune.research_commit == UNKNOWN
    assert rune.research_commit_known is False
    assert rune.added_in == "770a98a4"
    assert {evaluation.source for evaluation in rune.evaluations} >= {"commit 770a98a4 (message)"}


def test_the_repository_manifest_matches_the_git_lfs_pointer_of_the_rune_model():
    """The pointer git keeps for the file names its sha256 and size: the manifest must agree."""
    pointer = ROOT / "assets" / "detection" / "rune" / "rune_yolov4_mish_416.onnx"
    rune = read_manifest(REPOSITORY_MANIFEST).entry("rune")
    head = pointer.read_bytes()[:200] if pointer.stat().st_size < 1024 else b""
    if not head:
        pytest.skip("the model file itself is here; test_solver_rune_model checks its hash")
    text = head.decode("ascii")
    assert f"oid sha256:{rune.sha256}" in text
    assert f"size {rune.size_bytes}" in text


def test_an_entry_is_read_with_paths_from_the_manifest_folder(tmp_path):
    manifest = read_manifest(_manifest(tmp_path, "schema_version = 1\n" + ENTRY))
    thing = manifest.entry("thing")
    assert thing == ModelEntry(
        model_id="thing",
        file=tmp_path / "sub" / "thing.onnx",
        sha256="abcdef",
        size_bytes=5,
        settings=tmp_path / "sub" / "thing.json",
        research_commit="unknown",
        added_in="abc1234",
        evaluations=thing.evaluations,
    )
    assert thing.evaluations[0].value == 0.9
    assert thing.evaluations[0].out_of == 1.0
    assert thing.evaluations[0].unit == ""


def test_a_model_the_manifest_does_not_list_is_a_manifest_fault(tmp_path):
    manifest = read_manifest(_manifest(tmp_path, "schema_version = 1\n" + ENTRY))
    with pytest.raises(ModelError) as raised:
        manifest.entry("rune")
    assert raised.value.fault is ModelFault.MANIFEST
    assert "lists no model 'rune'" in str(raised.value)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (None, "models.toml is missing"),
        ("schema_version = [", "models.toml:"),
        ("schema_version = 2\n" + ENTRY, "schema_version is not 1"),
        ("schema_version = 1\nmodel = 3\n", "model must be a list of tables"),
        ("schema_version = 1\n" + ENTRY.replace('id = "thing"\n', ""), "id must be a non-empty string"),
        ("schema_version = 1\n" + ENTRY.replace("size_bytes = 5", "size_bytes = -1"), "size_bytes must be"),
        ("schema_version = 1\n" + ENTRY.replace("size_bytes = 5", "size_bytes = true"), "size_bytes must be"),
        ("schema_version = 1\n" + ENTRY.replace('settings = "sub/thing.json"', "settings = 3"), "settings must be"),
        ("schema_version = 1\n" + ENTRY.replace("value = 0.9", 'value = "high"'), "value must be a number"),
        ("schema_version = 1\n" + ENTRY.replace("out_of = 1", 'out_of = "all"'), "out_of must be a number"),
    ],
    ids=[
        "missing",
        "not_toml",
        "schema",
        "model_not_tables",
        "no_id",
        "negative_size",
        "boolean_size",
        "settings_number",
        "value_text",
        "out_of_text",
    ],
)
def test_a_wrong_manifest_is_a_manifest_fault(tmp_path, text, words):
    path = tmp_path / "models.toml" if text is None else _manifest(tmp_path, text)
    with pytest.raises(ModelError) as raised:
        read_manifest(path)
    assert raised.value.fault is ModelFault.MANIFEST
    assert words in str(raised.value)


def _entry_for(path: Path, content: bytes) -> ModelEntry:
    return ModelEntry(
        model_id="thing",
        file=path,
        sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        settings=None,
        research_commit=UNKNOWN,
        added_in="test",
        evaluations=(),
    )


def test_the_right_file_passes(tmp_path):
    path = tmp_path / "thing.onnx"
    path.write_bytes(b"model bytes")
    check_file(_entry_for(path, b"model bytes"))


@pytest.mark.parametrize(
    ("on_disk", "listed", "fault", "words"),
    [
        (None, b"model", ModelFault.MISSING, "model file thing.onnx is missing"),
        (b"version https://git-lfs.github.com/spec/v1\n", b"model", ModelFault.LFS_POINTER, "Git LFS pointer"),
        (b"mode", b"model", ModelFault.WRONG_FILE, "has 4 bytes, the manifest says 5"),
        (b"modem", b"model", ModelFault.WRONG_FILE, "has sha256"),
    ],
    ids=["missing", "lfs_pointer", "truncated", "other_file"],
)
def test_a_file_that_is_not_the_listed_one_is_refused(tmp_path, on_disk, listed, fault, words):
    path = tmp_path / "thing.onnx"
    if on_disk is not None:
        path.write_bytes(on_disk)
    with pytest.raises(ModelError) as raised:
        check_file(_entry_for(path, listed))
    assert raised.value.fault is fault
    assert words in str(raised.value)


def test_the_hash_is_read_in_chunks_and_equals_hashlib(tmp_path):
    content = bytes(range(256)) * 9000  # more than one chunk
    path = tmp_path / "big.bin"
    path.write_bytes(content)
    assert sha256_of(path) == hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize("key", ["file", "settings"])
@pytest.mark.parametrize(
    "name", ["../outside.bin", "sub/../../outside.bin", "{absolute}"], ids=["up", "up_inside", "absolute"]
)
def test_a_path_that_leaves_the_manifest_folder_is_a_manifest_fault(tmp_path, key, name):
    inside = tmp_path / "assets"
    inside.mkdir()
    name = name.format(absolute=(tmp_path / "outside.bin").as_posix())
    old = 'file = "sub/thing.onnx"' if key == "file" else 'settings = "sub/thing.json"'
    assert old in ENTRY
    path = _manifest(inside, "schema_version = 1\n" + ENTRY.replace(old, f'{key} = "{name}"'))
    with pytest.raises(ModelError) as raised:
        read_manifest(path)
    assert raised.value.fault is ModelFault.MANIFEST
    assert f"{key} must be a path inside assets" in str(raised.value)
