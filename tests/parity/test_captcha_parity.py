"""Parity: the legacy bot's captcha reader through ``maple_solver`` against the legacy captcha code.

The legacy side is ``legacy_captcha_reference``, a frozen verbatim copy of
``src/detection/captcha_names.py`` and ``src/detection/captcha_solver.py`` as the fleet runs
them (main @ 21c7abf7). The new side is ``maple_solver.captcha`` and today's
``src/detection/captcha_solver.py`` and ``captcha_names.py``, the adapters over it.

Gate (docs/port-backlog.md, R4 captcha: "recorded strips: the same answers and agreement"):

* the reading: on the four recorded strip runs in the repository, read whole, in parts and
  changed (``captcha_cases``), each network's log-probabilities, the vote (answer, agreement,
  each network's text) and the answer with the names are the same, number for number, with
  and without the name list; and the answer the controller types with the setting
  ``lie_detector.name_list`` on and off;
* the parts on their own, on many more inputs: the names (``kind``, ``spelling``, the file),
  the CTC decoding, the beam search, the one-letter edits, the vote and the name search;
* the files: the same "no reader" verdict and the same printed lines for a missing settings
  file or network, a settings file that names no network, a file OpenCV cannot read, networks
  with other letters than the settings and a missing or empty name list. Expected and asserted
  differences: a settings file that is not JSON or lacks a key, which crashed legacy at import,
  is "no reader" with a printed reason; a network file that differs from the manifest is refused.
  In the bot, OpenCV's words for a file it cannot parse name the file by its resolved path
  (``...\\assets\\detection\\...``) where legacy's named it through ``src\\detection\\..\\..``;
  here both sides read the same folder, so the words are the same;
* the name search past its time: the same answer and the same printed line.
"""

from __future__ import annotations

import importlib
import json
import random
import re
import string
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import structlog
from maple_core.timing import Deadline
from maple_solver.captcha import answer as new_answer
from maple_solver.captcha import ctc
from maple_solver.captcha.names import NameList, letters_of, read_name_list
from maple_solver.captcha.reader import CAPTCHA_MODEL_ID, CaptchaReader, load_captcha_reader
from maple_solver.loading import ModelSlot
from maple_solver.manifest import sha256_of

from . import legacy_captcha_reference as legacy
from .captcha_cases import NO_TIME_LIMIT_S, ROOT, differences, readings, recorded_strips

cs = importlib.import_module("src.detection.captcha_solver")
cn = importlib.import_module("src.detection.captcha_names")
ld = importlib.import_module("src.game.lie_detector")

MANIFEST = ROOT / "assets" / "models.toml"
CLIP = ROOT / "assets" / "detection" / "lie_detector" / "captcha_clip"
META_TEXT = (CLIP / "reader.json").read_text(encoding="utf-8")
META = json.loads(META_TEXT)
FILES = {f"{name}_{part}": (CLIP / f"{name}_{part}.onnx").read_bytes() for name in "abc" for part in ("frames", "head")}
LOAD_WAIT_S = 300.0
RUNS = readings()


@pytest.fixture(autouse=True)
def package_logs_off():
    """maple_solver's own log events are dropped here, so stdout holds only what legacy printed."""

    def drop(*_args):
        raise structlog.DropEvent

    saved = structlog.get_config()
    structlog.configure(processors=[drop], cache_logger_on_first_use=False)
    yield
    structlog.configure(**saved)


@pytest.fixture(autouse=True)
def legacy_name_search_without_time_limit(monkeypatch):
    """Legacy's name search compared on its logic: the time limit is the parity case of its own."""
    monkeypatch.setattr(legacy.name_answer, "__defaults__", (NO_TIME_LIMIT_S,))


@pytest.fixture(scope="module")
def legacy_reader():
    reader = legacy.ClipReader()
    assert reader.available
    assert reader._names is not None
    return reader


@pytest.fixture(scope="module")
def names() -> NameList:
    loaded = read_name_list(CLIP / "names.txt")
    assert loaded is not None
    return loaded


@pytest.fixture(scope="module")
def reader() -> CaptchaReader:
    slot = ModelSlot(CAPTCHA_MODEL_ID, lambda: load_captcha_reader(MANIFEST, name_search_s=NO_TIME_LIMIT_S))
    loaded = slot.get(Deadline.after(LOAD_WAIT_S))
    assert isinstance(loaded, CaptchaReader), loaded
    return loaded


# --- the reading -------------------------------------------------------------------------------


def test_both_read_every_recorded_strip_right_so_the_comparison_means_something(legacy_reader, reader, names):
    for name, (strips, label) in recorded_strips().items():
        assert legacy_reader.read(strips[:70]).answer == label, name
        assert reader.read(strips[:70], names=names).listed == label, name


@pytest.fixture(scope="module")
def legacy_reads(legacy_reader):
    """Legacy's reading of every run, with its name list, made once for the module."""
    return {name: legacy_reader.read(run) for name, run in RUNS.items()}


@pytest.fixture(scope="module")
def adapter_reads(reader, names):
    """The adapter's reading of every run (``src.detection.captcha_solver.ClipReader.read``), made once."""
    adapter = cs.ClipReader.__new__(cs.ClipReader)
    adapter._reader, adapter._names = reader, names  # the time limit of the name search taken away, as for legacy
    return {name: adapter.read(run) for name, run in RUNS.items()}


def test_the_changed_runs_give_the_names_something_to_weigh(legacy_reads):
    unsure = [name for name, reading in legacy_reads.items() if reading.agreement < 1.0]
    weighed = [name for name, reading in legacy_reads.items() if reading.listed != reading.answer]
    assert len(unsure) >= 5
    assert len(weighed) >= 2


@pytest.mark.parametrize("name", list(RUNS))
def test_the_same_numbers_and_answers_on_each_run(legacy_reader, reader, names, name):
    assert differences(name, legacy_reader, reader, names, RUNS[name]) == []


def test_the_adapter_gives_legacys_readings(legacy_reads, adapter_reads):
    assert all(type(reading) is cs.Reading for reading in adapter_reads.values())
    assert adapter_reads == legacy_reads


@pytest.mark.parametrize("setting", [True, False, None])
def test_the_controller_types_the_same_answer_with_the_name_list_setting_on_and_off(
    legacy_reads, adapter_reads, monkeypatch, setting
):
    """``lie_detector.name_list``: on (the default) types ``listed``, off the vote; unset is on."""

    def get(key, default=None):
        if key == ld.SETTING_NAME_LIST and setting is not None:
            return setting
        return default

    monkeypatch.setattr(ld.local_settings, "get", get)
    old = {name: ld._answer_to_type(reading) for name, reading in legacy_reads.items()}
    new = {name: ld._answer_to_type(reading) for name, reading in adapter_reads.items()}
    assert new == old
    votes = {name: reading.answer for name, reading in legacy_reads.items()}
    if setting is False:
        assert new == votes
    else:
        assert new != votes  # the names changed what is typed on some run


# --- the names ---------------------------------------------------------------------------------


def _texts_to_look_up(plain_names: list[str]) -> list[str]:
    rng = random.Random(7)
    texts = ["", "a", "PacPin", "pacpin", "PACPIN", "DaveIr", "Dave&Ir", "AiruSl", "DuBoogi", "uSlx", "rDoo", "MYMap"]
    texts += ["rDoou", "zzz", "qbkw", "FurvPu", "FurPu", "lmpe", "Impe", "ingMark", "itmentB", "Papyru", "a\nb"]
    for _ in range(3000):
        name = rng.choice(plain_names)
        start = rng.randrange(len(name))
        piece = name[start : start + rng.randint(1, 9)]
        texts.append("".join(ch.upper() if rng.random() < 0.3 else ch for ch in piece))
    for _ in range(1500):
        end, start = rng.choice(plain_names), rng.choice(plain_names)
        texts.append(end[-rng.randint(1, 4) :] + start[: rng.randint(1, 5)])
    alphabet = string.ascii_letters + "&'.-[]!"
    texts += ["".join(rng.choice(alphabet) for _ in range(rng.randint(1, 9))) for _ in range(1500)]
    return texts


def test_the_names_tell_the_same_pieces_and_joins_and_spell_the_same(names, legacy_reader):
    old = legacy_reader._names
    assert len(names) == len(old)
    texts = _texts_to_look_up(old._plain)
    for text in texts:
        assert names.kind(text) == old.kind(text), text
        assert names.spelling(text) == old.spelling(text), text
        assert letters_of(text) == legacy.letters_of(text), text


@pytest.mark.parametrize(
    "content",
    [None, "", "\n\n  \n", "Pac Pinky\nFur Puff\n", "PacPinky\r\nDave&Iris\r\n", "...\n&&\nYabberDoo", "\ufeffMr.Du\n"],
    ids=["missing", "empty", "blank_lines", "spaces", "crlf", "symbols_only", "bom"],
)
def test_a_name_file_loads_the_same(tmp_path, content):
    path = tmp_path / "names.txt"
    if content is not None:
        path.write_bytes(content.encode("utf-8"))
    old = legacy.NameList.load(str(path))
    new = read_name_list(path)
    assert (old is None) == (new is None)
    if old is not None:
        assert new._names == old._names
        assert new._blob == old._blob


@pytest.mark.parametrize("kind", ["folder", "not_utf8"])
def test_a_name_file_that_cannot_be_read_raises_the_same(tmp_path, kind):
    path = tmp_path / "names.txt"
    if kind == "folder":
        path.mkdir()
    else:
        path.write_bytes(b"Pac\xffPinky\n")
    with pytest.raises(Exception) as old:  # noqa: PT011 (the type is what is compared)
        legacy.NameList.load(str(path))
    with pytest.raises(Exception) as new:  # noqa: PT011
        read_name_list(path)
    assert type(new.value) is type(old.value)


# --- the decoding, on many more inputs -----------------------------------------------------------


def _network_reading(rng, piece, charset, columns=48):
    """One network's log-probabilities reading PIECE: blank between the letters, each letter a peak,
    sometimes one letter weak (it may lose to the blank) or two letters close (a wrong one may win)."""
    logits = rng.normal(0.0, 0.7, (columns, len(charset) + 1))
    logits[:, 0] += 6.0
    step = columns // (len(piece) + 1)
    weak, rival = int(rng.integers(len(piece))), int(rng.integers(len(piece)))
    for i, ch in enumerate(piece):
        col = step * (i + 1) + int(rng.integers(-1, 2))
        height = float(rng.uniform(4.0, 7.5)) if i == weak and rng.random() < 0.5 else float(rng.uniform(9.0, 12.0))
        logits[col, 1 + charset.index(ch)] += height
        if i == rival and rng.random() < 0.5:
            logits[col, 1 + int(rng.integers(len(charset)))] += height + float(rng.uniform(-1.5, 1.5))
    return legacy.log_softmax(logits)


def _synthetic_cases(names, count):
    """(charset, [log-probs of three networks]): readings of name pieces with unsure or rival letters."""
    charset = META["charset"]
    rng = np.random.default_rng(11)
    pieces = [plain for plain in names._plain if 4 <= len(plain) <= 7]
    cases = []
    for _ in range(count):
        piece = pieces[int(rng.integers(len(pieces)))]
        cases.append([_network_reading(rng, piece, charset) for _net in range(3)])
    return charset, cases


def test_the_decoding_steps_give_the_same_numbers_on_synthetic_readings(names):
    charset, cases = _synthetic_cases(names, 60)
    for networks in cases:
        for lp in networks:
            assert ctc.best_path(lp, charset) == legacy.best_path(lp, charset)
            assert ctc.prefix_beam(lp, charset) == legacy.prefix_beam(lp, charset)
            for text in legacy.prefix_beam(lp, charset)[:10] + ["", "a", "aa", "abba"]:
                old = legacy.ctc_log_likelihood(lp, text, charset)
                assert np.array_equal([ctc.ctc_log_likelihood(lp, text, charset)], [old], equal_nan=True), text


def test_the_vote_and_the_names_answer_are_the_same_on_synthetic_readings(names, legacy_reader):
    charset, cases = _synthetic_cases(names, 150)
    weighed = 0
    for networks in cases:
        old = legacy.vote(networks, charset)
        new = new_answer.vote(networks, charset)
        assert tuple(old) == (new.answer, new.agreement, new.texts, "")
        if len(old.answer) < legacy.MIN_ANSWER_LEN:
            continue
        old_listed = legacy.name_answer(networks, charset, old, legacy_reader._names)
        new_listed = new_answer.name_answer(networks, charset, new, names, time_limit_s=NO_TIME_LIMIT_S)
        assert new_listed.text == old_listed
        weighed += old_listed != old.answer
    assert weighed >= 8  # the names changed the answer often enough for the comparison to mean something


def test_fuse_log_softmax_and_one_letter_edits_are_the_same():
    rng = np.random.default_rng(5)
    for frames in (1, 2, 7, 70):
        features = rng.normal(0, 1, (frames, 6, 1, 12)).astype(np.float32)
        for share in (0.0, 0.25, 0.5, 1.0):
            assert np.array_equal(ctc.fuse(features, share), legacy.fuse(features, share))
    logits = rng.normal(0, 3, (48, 45)).astype(np.float32)
    assert np.array_equal(ctc.log_softmax(logits), legacy.log_softmax(logits))
    for text in ("", "a", "ab", "PacPin", "zzzz"):
        assert new_answer.one_letter_edits(text, META["charset"]) == legacy.one_letter_edits(text, META["charset"])


def test_no_networks_vote_the_same():
    assert tuple(legacy.vote([], META["charset"])) == tuple(legacy.NO_READING)
    reading = new_answer.vote([], META["charset"])
    assert (reading.answer, reading.agreement, reading.texts, reading.listed) == tuple(legacy.NO_READING)


# --- the files ---------------------------------------------------------------------------------


def _reader_folder(folder: Path, *, meta: str | None = META_TEXT, files=None, listed=None) -> Path:
    """reader.json, the network files and a manifest of the six (listing LISTED's bytes, default the file's)."""
    folder.mkdir(parents=True, exist_ok=True)
    files = FILES if files is None else files
    if meta is not None:
        (folder / "reader.json").write_text(meta, encoding="utf-8")
    lines = ["schema_version = 1", ""]
    for stem in FILES:
        data = files.get(stem)
        if data is not None:
            (folder / f"{stem}.onnx").write_bytes(data)
        listed_bytes = (listed or {}).get(stem, data if data is not None else b"")
        (folder / "listed.bin").write_bytes(listed_bytes)
        lines += [
            "[[model]]",
            f'id = "captcha_{stem}"',
            f'file = "{stem}.onnx"',
            'settings = "reader.json"',
            f"size_bytes = {len(listed_bytes)}",
            f'sha256 = "{sha256_of(folder / "listed.bin")}"',
            'research_commit = "unknown"',
            'added_in = "test"',
            "",
        ]
    manifest = folder / "models.toml"
    manifest.write_text("\n".join(lines), encoding="utf-8")
    return manifest


def _both(folder: Path, manifest: Path, capsys):
    """(available, printed) of legacy's ClipReader and of the adapter's, made on the same folder."""
    capsys.readouterr()
    legacy_reader = legacy.ClipReader(str(folder))
    legacy_out = capsys.readouterr().out
    adapter = cs.ClipReader(manifest)
    adapter_out = capsys.readouterr().out
    return (legacy_reader.available, legacy_out), (adapter.available, adapter_out)


def _without(stem):
    return {key: value for key, value in FILES.items() if key != stem}


SMALL_META = '{"charset": "abc", "top_share": 0.25, "models": ["a"]}'  # not the networks' 44 letters
FILE_CASES = {
    # name: (reader.json text or None, files, available on both)
    "everything_there": (META_TEXT, None, True),
    "no_reader_json": (None, None, False),
    "a_head_missing": (META_TEXT, _without("a_head"), False),
    "c_frames_missing": (META_TEXT, _without("c_frames"), False),
    "no_networks_named": ('{"charset": "ab", "top_share": 0.25, "models": []}', None, False),
    "networks_of_other_letters": (SMALL_META, None, False),
    "a_frames_not_onnx": (META_TEXT, dict(FILES, a_frames=b"not an onnx file"), False),
    "b_head_not_onnx": (META_TEXT, dict(FILES, b_head=b"not an onnx file" * 50), False),
    "frames_where_the_head_goes": (META_TEXT, dict(FILES, a_head=FILES["a_frames"]), False),
}


@pytest.mark.parametrize("case", list(FILE_CASES))
def test_the_same_verdict_and_lines_for_the_reader_files(tmp_path, capsys, case):
    meta, files, available = FILE_CASES[case]
    manifest = _reader_folder(tmp_path, meta=meta, files=files)
    legacy_verdict, adapter_verdict = _both(tmp_path, manifest, capsys)
    assert legacy_verdict[0] is available
    assert adapter_verdict == legacy_verdict


def test_the_line_for_a_file_opencv_cannot_read_is_opencvs_own_words(tmp_path, capsys):
    manifest = _reader_folder(tmp_path, files=dict(FILES, a_frames=b"not an onnx file"))
    legacy_verdict, adapter_verdict = _both(tmp_path, manifest, capsys)
    assert legacy_verdict[1].startswith("[LieDetector] captcha networks not usable: OpenCV(")
    assert adapter_verdict == legacy_verdict


def test_the_line_for_networks_of_other_letters_is_the_same(tmp_path, capsys):
    manifest = _reader_folder(tmp_path, meta=SMALL_META)
    legacy_verdict, adapter_verdict = _both(tmp_path, manifest, capsys)
    assert legacy_verdict[1] == "[LieDetector] captcha network 'a': 45 classes, not the meta file's letters\n"
    assert adapter_verdict == legacy_verdict


@pytest.mark.parametrize("content", [None, "", "\n \n"], ids=["missing", "empty", "blank"])
def test_the_same_line_for_a_missing_or_empty_name_list(tmp_path, capsys, monkeypatch, content):
    names_file = tmp_path / "names" / "names.txt"
    names_file.parent.mkdir()
    if content is not None:
        names_file.write_text(content, encoding="utf-8")
    monkeypatch.setattr(legacy.NameList.load.__func__, "__defaults__", (str(names_file),))
    monkeypatch.setattr(cn, "NAMES_FILE", str(names_file))
    manifest = _reader_folder(tmp_path)
    legacy_verdict, adapter_verdict = _both(tmp_path, manifest, capsys)
    assert legacy_verdict == (True, "[LieDetector] no name list: readings without the names\n")
    assert adapter_verdict == legacy_verdict


def test_no_name_list_line_when_there_is_no_reader_either(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(legacy.NameList.load.__func__, "__defaults__", (str(tmp_path / "none.txt"),))
    monkeypatch.setattr(cn, "NAMES_FILE", str(tmp_path / "none.txt"))
    manifest = _reader_folder(tmp_path, meta=None)
    assert _both(tmp_path, manifest, capsys) == ((False, ""), (False, ""))


@pytest.mark.parametrize(
    "meta",
    ["{not json", '{"charset": "ab", "models": ["a"]}', '["a", "b"]'],
    ids=["not_json", "lacks_top_share", "a_list"],
)
def test_a_settings_file_that_crashed_legacy_is_no_reader_with_the_reason_printed(tmp_path, capsys, meta):
    """Expected difference: legacy raised out of ``ClipReader()`` (at the bot's import); the port is
    "no reader" with a printed reason (ADR-0008: a wrong settings file is no model, never a crash)."""
    manifest = _reader_folder(tmp_path, meta=meta)
    with pytest.raises((ValueError, KeyError, TypeError)):
        legacy.ClipReader(str(tmp_path))
    capsys.readouterr()
    adapter = cs.ClipReader(manifest)
    printed = capsys.readouterr().out
    assert adapter.available is False
    assert re.fullmatch(r"\[LieDetector\] captcha networks not usable: reader\.json.*\n", printed)


def test_a_network_file_other_than_the_manifest_lists_is_refused(tmp_path, capsys):
    """Expected difference: legacy had no manifest and read any file it found; the port checks size and sha256."""
    manifest = _reader_folder(tmp_path, listed={"b_head": FILES["b_head"][:-1]})
    legacy_verdict, adapter_verdict = _both(tmp_path, manifest, capsys)
    assert legacy_verdict == (True, "")
    size = len(FILES["b_head"])
    assert adapter_verdict == (
        False,
        f"[LieDetector] captcha networks not usable: model file b_head.onnx has {size} bytes, the manifest says {size - 1}\n",
    )


# --- the reader as the bot uses it ---------------------------------------------------------------


def test_the_bots_reader_gives_the_same_readings_and_prints_nothing_more(legacy_reader, reader, capsys):
    capsys.readouterr()
    adapter = cs.ClipReader()
    assert adapter.available
    assert capsys.readouterr().out == ""  # making it prints nothing, as legacy
    adapter._reader = reader  # the same networks, with the name search's time limit taken away as for legacy
    for name, run in RUNS.items():
        assert adapter.read(run) == legacy_reader.read(run), name
    assert adapter.read([]) == legacy_reader.read([]) == legacy.NO_READING
    assert capsys.readouterr().out == ""


class _JumpingClock:
    """A clock that moves on ten seconds each time it is read: every name search runs out of time."""

    def __init__(self):
        self.t = 0.0

    def now(self):
        self.t += 10.0
        return self.t


def test_a_name_search_past_its_time_gives_the_vote_and_the_same_line(legacy_reader, reader, capsys, monkeypatch):
    monkeypatch.setattr(legacy.name_answer, "__defaults__", (legacy.NAME_SEARCH_S,))
    monkeypatch.setattr(legacy, "time", SimpleNamespace(perf_counter=_JumpingClock().now))
    adapter = cs.ClipReader.__new__(cs.ClipReader)
    adapter._names = legacy_reader._names
    adapter._reader = CaptchaReader(reader._networks, reader.settings, clock=_JumpingClock())
    capsys.readouterr()
    strips = next(iter(recorded_strips().values()))[0][:70]
    old = legacy_reader.read(strips)
    old_out = capsys.readouterr().out
    new = adapter.read(strips)
    assert new == old
    assert old.listed == old.answer
    assert capsys.readouterr().out == old_out == "[LieDetector] name search over 3.0 s: the vote's answer\n"


def test_the_reference_is_the_legacy_copy_and_legacy_keeps_only_the_adapter():
    """Guard against an edit: the verbatim parts still hold legacy's own lines."""
    text = Path(legacy.__file__).read_text(encoding="utf-8")
    assert text.count("# reference: ") == 1
    assert "def ctc_log_likelihood(log_probs, text, charset):" in text
    assert "NAME_BONUS = 12.0" in text
    assert "def ctc_log_likelihood" not in Path(cs.__file__).read_text(encoding="utf-8")
    assert "class NameList" not in Path(cn.__file__).read_text(encoding="utf-8")
    assert cs.MODELS_FILE == MANIFEST
