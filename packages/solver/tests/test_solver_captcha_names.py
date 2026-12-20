"""The NPC and monster names: pieces and joins, symbols put back, and the list file."""

from __future__ import annotations

from pathlib import Path

import pytest
from maple_solver.captcha.names import NameKind, NameList, letters_of, read_name_list

NAMES_FILE = (
    Path(__file__).resolve().parents[3] / "assets" / "detection" / "lie_detector" / "captcha_clip" / "names.txt"
)
NAMES = NameList(
    [
        "PacPinky",
        "FurPuff",
        "OrangeMushroom",
        "Dave&Iris",
        "LusterlessSummerDo'oul",
        "YabberDoo",
        "[MY]MapleFirecracker",
        "MYMapleTV",
        "Airu",
        "Sly",
        "Mr.Du",
        "Boogie",
    ]
)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("PacPin", NameKind.PIECE),
        ("angeM", NameKind.PIECE),
        ("nvik", None),
        ("DaveIr", NameKind.PIECE),  # symbols are not compared
        ("pacpin", NameKind.PIECE),  # nor is case (the game ignores it)
        ("PACPIN", NameKind.PIECE),
        ("AiruSl", NameKind.JOIN),  # the end of one name, the start of the next
        ("DuBoogi", NameKind.JOIN),
        ("uSlx", None),  # the second one not from its start
        ("", None),
    ],
)
def test_names_tell_pieces_and_joins(text, kind):
    assert NAMES.kind(text) == kind


def test_a_piece_never_runs_from_one_name_into_the_next():
    assert NameList(["abc", "def"]).kind("cde") == NameKind.JOIN  # not a piece, though the list is abc, def
    assert NameList(["abc", "def"]).kind("bcd") == NameKind.JOIN
    assert NameList(["abc", "def"]).kind("cdx") is None


def test_a_join_needs_the_whole_of_the_first_part_to_end_a_name():
    names = NameList(["Airu", "Sly"])
    assert names.kind("ruSl") == NameKind.JOIN
    assert names.kind("riSl") is None  # 'ri' ends no name
    assert names.kind("ruSx") is None  # 'Sx' starts no name


@pytest.mark.parametrize(
    ("text", "typed"),
    [
        ("DaveIr", "Dave&Ir"),  # only Dave & Iris holds it: the & is typed
        ("rDoo", "rDoo"),  # Yabber Doo gives it plainly (passed in the game as typed)
        ("MYMap", "MYMap"),  # MY Maple TV gives it plainly
        ("rDoou", "rDo'ou"),  # only Summer Do'oul holds it
        ("PacPin", "PacPin"),
        ("zzz", "zzz"),  # in no name: as read
        ("", ""),
        ("daveir", "Dave&Ir"),  # the names' own case comes with the symbol
    ],
)
def test_symbols_are_put_back_only_when_every_name_has_them(text, typed):
    assert NAMES.spelling(text) == typed


def test_the_spelling_most_names_give_wins_when_all_have_a_symbol():
    names = NameList(["Mr.Du", "Mr.Dub", "Mr-Duc"])
    assert names.spelling("rDu") == "r.Du"


def test_a_piece_found_twice_in_one_name_counts_twice():
    names = NameList(["a-b a-b", "a.b"])
    assert names.spelling("ab") == "a-b"


def test_names_without_letters_are_left_out():
    names = NameList(["", "...", "&&", "Sly"])
    assert len(names) == 1
    assert names.kind("ly") == NameKind.PIECE


def test_letters_of_keeps_ascii_letters_in_lower_case():
    assert letters_of("Dave & Iris") == "daveiris"
    assert letters_of("[MY] Maple 2") == "mymaple"
    assert letters_of("Ünter") == "nter"


def test_the_list_file_is_read_line_by_line(tmp_path):
    path = tmp_path / "names.txt"
    path.write_text("  Pac Pinky \n\nDave&Iris\r\n", encoding="utf-8")
    names = read_name_list(path)
    assert names is not None
    assert len(names) == 2
    assert names.spelling("DaveIr") == "Dave&Ir"
    assert names.kind("PacPin") == NameKind.PIECE


@pytest.mark.parametrize("content", [None, "", "\n \n", "...\n&\n"], ids=["missing", "empty", "blank", "no_letters"])
def test_a_list_file_that_is_missing_or_holds_no_name_is_none(tmp_path, content):
    path = tmp_path / "names.txt"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert read_name_list(path) is None


def test_a_list_file_that_is_not_utf8_raises(tmp_path):
    path = tmp_path / "names.txt"
    path.write_bytes(b"Pac\xffPinky\n")
    with pytest.raises(UnicodeDecodeError):
        read_name_list(path)


def test_the_repository_list_loads():
    names = read_name_list(NAMES_FILE)
    assert names is not None
    assert len(names) > 10000
    assert names.kind("PacPin") == NameKind.PIECE
    assert names.spelling("DaveIr") == "Dave&Ir"
