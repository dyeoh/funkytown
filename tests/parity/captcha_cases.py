"""The captcha strips and the comparison the parity tests and the live check share.

No pytest here: ``tests/live/solver/captcha_check.py`` runs on a VM with plain Python.

The real data are the four recorded strips in ``tests/fixtures/lie_detector`` (each a run of
60 to 70 frames of one real captcha, with its answer). Each is read whole and in parts, and
changed in ways that make the networks less sure (noise, dimming, a shift, frames dropped or
reversed), so the name list has readings to weigh and the comparison covers more than four
easy answers.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import legacy_captcha_reference as legacy

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
READ_FRAMES = 70
NO_TIME_LIMIT_S = 1e9  # the name search compared on its logic, not on how fast this machine is


def recorded_strips() -> dict[str, tuple[np.ndarray, str]]:
    """{file name: (strips, the answer the game accepted)} of every recorded strip run in the repository."""
    found = {}
    for path in sorted(FIXTURES.glob("*_strips.npz")):
        data = np.load(path)
        found[path.name] = (data["strips"], str(data["label"]))
    assert found, f"no recorded strips in {FIXTURES}"
    return found


def _variants(strips: np.ndarray, seed: int) -> dict[str, list[np.ndarray] | np.ndarray]:
    rng = np.random.default_rng(seed)
    first = strips[:READ_FRAMES]
    noise = rng.normal(0.0, 40.0, first.shape)
    width = first.shape[2]
    cover = first.copy()
    cover[:, :, width // 3 : width // 2] = cover.mean(axis=(0, 1, 2)).astype(np.uint8)
    return {
        "read": first,
        "first_16": strips[:16],
        "first_1": strips[:1],
        "last_35": strips[-35:],
        "every_other": strips[::2],
        "reversed": strips[::-1][:READ_FRAMES],
        "noisy": np.clip(first + noise, 0, 255).astype(np.uint8),
        "dimmed": (first * 0.55).astype(np.uint8),
        "shifted_4px": np.roll(first, 4, axis=2),
        "covered_third": cover,
        "other_size": [cv2.resize(strip, (200, 44)) for strip in first],
    }


def readings() -> dict[str, list[np.ndarray] | np.ndarray]:
    """Every run of strips the comparison reads: each recorded run whole, in parts and changed."""
    runs: dict[str, list[np.ndarray] | np.ndarray] = {}
    for number, (name, (strips, _label)) in enumerate(recorded_strips().items()):
        for variant, run in _variants(strips, number).items():
            runs[f"{name}:{variant}"] = run
    rng = np.random.default_rng(99)
    runs["black"] = np.zeros((READ_FRAMES, 48, 192, 3), np.uint8)
    runs["white_1"] = np.full((1, 48, 192, 3), 255, np.uint8)
    runs["grain"] = rng.integers(0, 256, (READ_FRAMES, 48, 192, 3), dtype=np.uint8)
    return runs


def legacy_log_probs(legacy_reader, strips) -> list[np.ndarray]:
    """Each legacy network's log-probabilities for STRIPS, as ``ClipReader.read`` computes them."""
    blob = cv2.dnn.blobFromImages(
        list(strips), 1 / 255.0, (legacy.MODEL_W, legacy.MODEL_H), swapRB=False, crop=False
    )
    return [model.log_probs(blob) for model in legacy_reader._models]


def differences(name, legacy_reader, reader, names, strips) -> list[str]:
    """What differs between legacy and new on one run of strips; empty when they agree in every number.

    ``legacy_reader`` is the legacy ``ClipReader`` (with its own name list), ``reader`` a
    ``maple_solver`` ``CaptchaReader`` and ``names`` its ``NameList``. Compared: each network's
    log-probabilities, the vote (answer, agreement, each network's text), the answer with the
    names, both with the name search's time limit taken away, and then the whole read of each
    side as the bot does it, with and without the names.
    """
    from maple_solver.captcha.answer import name_answer, vote

    problems = []
    old_lp = legacy_log_probs(legacy_reader, strips)
    new_lp = reader.log_probs(strips)
    if len(old_lp) != len(new_lp) or not all(np.array_equal(a, b) for a, b in zip(old_lp, new_lp, strict=False)):
        problems.append(f"{name}: log-probabilities differ")
    charset = legacy_reader._charset
    old_vote = legacy.vote(old_lp, charset)
    new_vote = vote(new_lp, reader.charset)
    if tuple(old_vote) != (new_vote.answer, new_vote.agreement, new_vote.texts, ""):
        problems.append(f"{name}: vote {tuple(old_vote)} / {new_vote}")
    if len(old_vote.answer) >= legacy.MIN_ANSWER_LEN:
        old_listed = legacy.name_answer(old_lp, charset, old_vote, legacy_reader._names, time_limit=NO_TIME_LIMIT_S)
        new_listed = name_answer(new_lp, reader.charset, new_vote, names, time_limit_s=NO_TIME_LIMIT_S)
        if old_listed != new_listed.text or new_listed.timed_out:
            problems.append(f"{name}: names answer {old_listed!r} / {new_listed}")
    problems += _whole_reads(name, legacy_reader, reader, names, strips)
    return problems


def _whole_reads(name, legacy_reader, reader, names, strips) -> list[str]:
    problems = []
    old_with = legacy_reader.read(strips)
    new_with = reader.read(strips, names=names)
    if new_with.names_timed_out or tuple(old_with) != (new_with.answer, new_with.agreement, new_with.texts, new_with.listed):
        problems.append(f"{name}: read with names {tuple(old_with)} / {new_with}")
    kept, legacy_reader._names = legacy_reader._names, None
    try:
        old_without = legacy_reader.read(strips)
    finally:
        legacy_reader._names = kept
    new_without = reader.read(strips)
    if tuple(old_without) != (new_without.answer, new_without.agreement, new_without.texts, new_without.listed):
        problems.append(f"{name}: read without names {tuple(old_without)} / {new_without}")
    return problems
