"""Each check on a small seeded repository: it passes when clean and names the fault when broken."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from maple_devtools import bench
from maple_devtools.checks import (
    adr_refs,
    agent_docs,
    budgets,
    log_events,
    module_state,
    private_names,
    readmes,
    references,
)
from maple_devtools.checks.__main__ import main, run
from maple_devtools.checks.base import Finding, Generated, stale, write

ADR = "ADR-"  # built at run time so this file cites no ADR itself
README = """# demo

## Public API
<!-- public-api:start -->
<!-- public-api:end -->

## Dependencies
none

## Tests
`pytest`
"""
BUDGET = """[[budget]]
name = "demo.step"
limit = 5
unit = "us"
status = "{status}"
phase = "R0"
what = "One step"
"""


def _put(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A clean repository: one package, one ADR with its index, one planned budget."""
    _put(tmp_path, "docs/adr/0001-first.md", "# first\n")
    _put(tmp_path, "docs/adr/0000-template.md", "# template\n")
    _put(tmp_path, "docs/adr/README.md", "[first](0001-first.md)\n")
    _put(tmp_path, "docs/standards/performance.toml", BUDGET.format(status="planned"))
    _put(tmp_path, "packages/demo/pyproject.toml", '[project]\nname = "maple-demo"\ndescription = "Demo"\n')
    _put(tmp_path, "packages/demo/README.md", README)
    _put(tmp_path, "packages/demo/src/maple_demo/__init__.py", '"""Demo."""\n')
    return tmp_path


def _messages(findings: list[Finding]) -> str:
    return "\n".join(finding.render() for finding in findings)


def _git(root: Path, *args: str, stdin: str | None = None) -> str:
    result = subprocess.run(["git", *args], cwd=root, input=stdin, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def _stage_link(root: Path, path: str, target: str) -> None:
    """Put a symbolic link in the git index without making one on disk (works on any Windows)."""
    blob = _git(root, "hash-object", "-w", "--stdin", stdin=target)
    _git(root, "update-index", "--add", "--cacheinfo", f"120000,{blob},{path}")


@pytest.fixture
def git_repo(repo: Path) -> Path:
    """The clean repository as a git repository, with README.md, AGENTS.md and CLAUDE.md as they should be."""
    _git(repo, "init", "-q")
    _put(repo, "README.md", "# demo\n")
    _put(repo, "CLAUDE.md", "@README.md\n")
    _git(repo, "add", "README.md", "CLAUDE.md")
    _stage_link(repo, "AGENTS.md", "README.md")
    return repo


# --- ADR references ---------------------------------------------------------------------


def test_a_reference_to_an_existing_adr_is_fine(repo: Path):
    _put(repo, "docs/notes.md", f"see {ADR}0001\n")
    assert adr_refs.check(repo) == []


def test_a_reference_to_an_adr_that_was_never_written_is_found(repo: Path):
    _put(repo, "packages/demo/src/maple_demo/thing.py", f'"""See {ADR}0042."""\n')
    found = adr_refs.check(repo)
    assert [(f.path, f.line) for f in found] == [("packages/demo/src/maple_demo/thing.py", 1)]
    assert "does not exist" in found[0].message


def test_a_three_digit_reference_is_found(repo: Path):
    _put(repo, "CONTRIBUTING.md", f"rule ({ADR}001)\n")
    assert f"four digits ({ADR}0001)" in _messages(adr_refs.check(repo))


def test_an_adr_missing_from_the_index_is_found(repo: Path):
    _put(repo, "docs/adr/0002-second.md", "# second\n")
    assert "0002-second.md is not listed" in _messages(adr_refs.check(repo))


def test_the_legacy_bot_and_the_changelog_are_not_scanned(repo: Path):
    _put(repo, "src/common/old.py", f"# {ADR}003\n")
    _put(repo, "dist/live-check/src/common/old.py", f"# {ADR}003\n")  # build output: a copy of the legacy file
    _put(repo, "CHANGELOG.md", f"{ADR}0099\n")
    assert adr_refs.check(repo) == []


# --- log events -------------------------------------------------------------------------


def _module(repo: Path, body: str) -> Path:
    return _put(repo, "packages/demo/src/maple_demo/work.py", '"""Work."""\n' + body)


def test_a_dotted_event_with_keyword_fields_is_fine_and_is_catalogued(repo: Path):
    _module(repo, 'log.info("capture.session_restarted", reason="x", downtime_ms=4)\n')
    assert log_events.check(repo) == []
    catalogue = log_events.catalogue(repo).content
    assert (
        "| `capture.session_restarted` | info | `packages/demo/src/maple_demo/work.py` | `downtime_ms`, `reason` |"
        in catalogue
    )


@pytest.mark.parametrize(
    ("call", "problem"),
    [
        ('log.info(f"restarted after {ms} ms")', "plain string"),
        ('log.warning("Capture restarted")', "dotted lower-case name"),
        ('self._log.error("capture.failed", "details")', "keyword fields"),
        ('log.info("capture.failed", extra={"a": 1})', "extra="),
        ('log.info("login.typed", password=value)', "would log a secret"),
    ],
)
def test_a_log_call_that_breaks_the_standard_is_found(repo: Path, call: str, problem: str):
    _module(repo, call + "\n")
    assert problem in _messages(log_events.check(repo))


def test_calls_on_other_objects_are_not_log_calls(repo: Path):
    _module(repo, 'parser.error("Bad Input")\nmath.info("x")\n')
    assert log_events.check(repo) == []


# --- module state -----------------------------------------------------------------------


def test_constants_definitions_and_guards_are_fine(repo: Path):
    _module(
        repo,
        "from dataclasses import dataclass\n"
        "import sys\n"
        "LIMIT = 3\n"
        "NAMES = frozenset({'a'})\n"
        "__all__ = ['LIMIT']\n"
        "log = get_logger(__name__)\n"
        "@dataclass(frozen=True)\n"
        "class Profile:\n"
        "    speed: float = 1.0\n"
        "FAST = Profile(speed=2.0)\n"
        "if sys.platform == 'win32':\n"
        "    WINDOWS = True\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(0)\n",
    )
    assert module_state.check(repo) == []


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("cache = {}", "module variable `cache`"),
        ("SEEN = []", "mutable container"),
        ("RING = RingBufferHandler()", "built at import"),
        ("TEMPLATE = cv2.imread('a.png')", "built at import"),
        ("load_everything()", "runs at import"),
        ("for name in NAMES:\n    register(name)", "runs at import"),
    ],
)
def test_state_or_work_at_module_level_is_found(repo: Path, line: str, problem: str):
    _module(repo, line + "\n")
    found = module_state.check(repo)
    assert problem in _messages(found)
    assert found[0].line == 2


def test_a_marked_exception_is_accepted(repo: Path):
    _module(repo, "CLOCK = PerfClock()  # module-state: stateless\n")
    assert module_state.check(repo) == []


def test_a_guard_does_not_hide_what_is_inside_it(repo: Path):
    _module(repo, "import sys\nif sys.platform == 'win32':\n    handles = []\n")
    assert "module variable `handles`" in _messages(module_state.check(repo))


# --- private names ----------------------------------------------------------------------


def _class(name: str, private: int, *, public: int = 1, header: str = "") -> str:
    """A class with ``private`` private methods, ``public`` public ones and one dunder."""
    methods = ["    def __init__(self):\n        pass\n"]
    methods += [f"    def _step{i}(self):\n        pass\n" for i in range(private)]
    methods += [f"    def run{i}(self):\n        pass\n" for i in range(public)]
    return f"class {name}:{header}\n" + "".join(methods)


def test_a_class_at_the_private_method_cap_is_fine(repo: Path):
    _module(repo, _class("Walker", private_names.MAX_PRIVATE_METHODS, public=12))
    assert private_names.check(repo) == []


def test_a_class_over_the_private_method_cap_is_found(repo: Path):
    _module(repo, _class("Walker", private_names.MAX_PRIVATE_METHODS + 1))
    found = private_names.check(repo)
    assert [(f.path, f.line) for f in found] == [("packages/demo/src/maple_demo/work.py", 2)]
    assert "`Walker` has 11 private methods (cap 10): split it" in found[0].message


def test_a_nested_class_is_counted_on_its_own(repo: Path):
    inner = _class("Inner", 11).replace("\n", "\n    ")
    _module(repo, "class Outer:\n    " + inner + "\n")
    assert "`Outer.Inner` has 11 private methods" in _messages(private_names.check(repo))


def test_a_marked_class_may_stay_at_its_ceiling_but_not_grow(repo: Path):
    marker = "  # private-methods: 12 (older than the cap)"
    _module(repo, _class("Walker", 12, header=marker))
    assert private_names.check(repo) == []

    _module(repo, _class("Walker", 13, header=marker))
    assert "more than its marker allows (12)" in _messages(private_names.check(repo))


def test_a_marker_on_a_class_within_the_cap_must_go(repo: Path):
    _module(repo, _class("Walker", 3, header="  # private-methods: 12 (older than the cap)"))
    assert "within the cap now (3): remove its private-methods marker" in _messages(private_names.check(repo))


def test_a_marker_without_a_reason_is_found(repo: Path):
    _module(repo, _class("Walker", 12, header="  # private-methods: 12"))
    assert "write the marker as" in _messages(private_names.check(repo))


@pytest.mark.parametrize(
    "line",
    [
        "from .clock import _tick",
        "from maple_demo.clock import _tick",
        "from . import _tick",
        "from .clock import a, _b",
    ],
)
def test_a_private_name_imported_within_the_package_is_found(repo: Path, line: str):
    _put(repo, "packages/demo/src/maple_demo/clock.py", '"""Clock."""\n')
    _module(repo, line + "\n")
    found = private_names.check(repo)
    assert len(found) == 1
    assert "a private name of" in found[0].message
    assert found[0].line == 2


@pytest.mark.parametrize(
    "line",
    [
        "from . import _impl",  # a private module of the package
        "from ._impl import Engine",  # a public name from a private module
        "from maple_demo import _impl",
        "from .. import __version__",  # a dunder is not private
        "from maple_other.thing import _hidden",  # across packages: ruff PLC2701
        "from interception import _keycodes",  # third party: ruff PLC2701
    ],
)
def test_private_modules_dunders_and_other_packages_are_not_this_checks_business(repo: Path, line: str):
    _put(repo, "packages/demo/src/maple_demo/_impl.py", '"""Implementation."""\n')
    _module(repo, line + "\n")
    assert private_names.check(repo) == []


@pytest.mark.parametrize(
    "source",
    [
        "def walk(_speed):\n    return _speed\n",
        "class Walker:\n    def step(self, *, _limit=3):\n        return [_limit]\n",
        "async def wait(*_events):\n    return len(_events)\n",
        "SCALE = lambda _x: _x * 2\n",
        "def outer(_depth):\n    def inner():\n        return _depth\n    return inner\n",
    ],
)
def test_a_used_parameter_with_a_leading_underscore_is_found(repo: Path, source: str):
    _module(repo, source)
    found = private_names.check(repo)
    assert len(found) == 1
    assert "is used: drop the leading underscore" in found[0].message


def test_unused_underscore_parameters_are_fine(repo: Path):
    _module(repo, "def callback(_sender, _, *_rest, **_extra):\n    return 1\n")
    assert private_names.check(repo) == []


# --- the agent entry documents ----------------------------------------------------------


def test_agents_as_a_link_and_claude_as_one_import_pass(git_repo: Path):
    assert agent_docs.check(git_repo) == []


def test_claude_with_crlf_line_endings_passes(git_repo: Path):
    (git_repo / "CLAUDE.md").write_bytes(b"@README.md\r\n")
    _git(git_repo, "-c", "core.autocrlf=false", "add", "CLAUDE.md")
    assert agent_docs.check(git_repo) == []


def test_agents_as_a_plain_copy_is_found(git_repo: Path):
    _git(git_repo, "rm", "-q", "--cached", "AGENTS.md")
    _put(git_repo, "AGENTS.md", "# demo\n")
    _git(git_repo, "add", "AGENTS.md")
    assert "AGENTS.md must be a symbolic link to README.md, not a file (git mode 100644)" in _messages(
        agent_docs.check(git_repo)
    )


def test_agents_linking_elsewhere_or_missing_is_found(git_repo: Path):
    _stage_link(git_repo, "AGENTS.md", "CONTRIBUTING.md")
    assert "AGENTS.md links to `CONTRIBUTING.md`" in _messages(agent_docs.check(git_repo))

    _git(git_repo, "rm", "-q", "--cached", "AGENTS.md")
    assert "AGENTS.md is not in git" in _messages(agent_docs.check(git_repo))


@pytest.mark.parametrize("text", ["@README.md\n\n## Standards\n- no prints\n", "# Funkytown\n", ""])
def test_claude_holding_anything_but_the_import_is_found(git_repo: Path, text: str):
    _put(git_repo, "CLAUDE.md", text)
    _git(git_repo, "add", "CLAUDE.md")
    assert "CLAUDE.md must hold only the line `@README.md`" in _messages(agent_docs.check(git_repo))


def test_claude_missing_is_found(git_repo: Path):
    _git(git_repo, "rm", "-q", "--cached", "CLAUDE.md")
    assert "CLAUDE.md is not in git" in _messages(agent_docs.check(git_repo))


def test_a_committed_cursorrules_is_found_and_a_local_one_is_not(git_repo: Path):
    _put(git_repo, ".cursorrules", "- no prints\n")
    assert agent_docs.check(git_repo) == []

    _git(git_repo, "add", ".cursorrules")
    found = agent_docs.check(git_repo)
    assert [(f.path, f.message) for f in found] == [(".cursorrules", "delete .cursorrules: rules go in README.md")]


def test_outside_a_git_repository_the_check_says_so(repo: Path):
    assert "cannot read the git index" in _messages(agent_docs.check(repo))


# --- READMEs ----------------------------------------------------------------------------


def test_the_public_api_block_lists_the_packages_public_names(repo: Path):
    _module(repo, "class Walker:\n    pass\n\ndef walk():\n    pass\n\ndef _helper():\n    pass\n")
    _put(repo, "packages/demo/src/maple_demo/_private.py", "def hidden():\n    pass\n")
    _put(repo, "packages/demo/src/maple_demo/chosen.py", "__all__ = ['b', 'a']\n\ndef c():\n    pass\n")
    block = readmes.api_block(repo / "packages/demo")
    assert "| `maple_demo.work` | `Walker`, `walk` |" in block
    assert "| `maple_demo.chosen` | `a`, `b` |" in block
    assert "hidden" not in block
    assert "_helper" not in block


def test_a_new_public_name_makes_the_readme_stale_until_it_is_regenerated(repo: Path):
    for document in readmes.documents(repo):
        write(repo, document)
    assert [f for d in readmes.documents(repo) for f in stale(repo, d)] == []

    _module(repo, "def added():\n    pass\n")
    found = [f for d in readmes.documents(repo) for f in stale(repo, d)]
    assert [f.path for f in found] == ["packages/demo/README.md"]


def test_a_readme_without_its_sections_or_markers_is_found(repo: Path):
    _put(repo, "packages/demo/README.md", "# demo\n")
    text = _messages(readmes.check(repo))
    assert "missing section `## Dependencies`" in text
    assert "missing section `## Tests`" in text
    assert "public-api:start" in text


def test_a_package_without_a_readme_is_found(repo: Path):
    (repo / "packages/demo/README.md").unlink()
    assert "every package has a README" in _messages(readmes.check(repo))


# --- package table ----------------------------------------------------------------------


def test_the_package_table_splits_workspace_and_third_party_dependencies(repo: Path):
    _put(
        repo,
        "packages/demo/pyproject.toml",
        '[project]\nname = "maple-demo"\ndescription = "Demo"\n'
        'dependencies = ["maple-core", "numpy>=1.26", "windows-capture; sys_platform == \'win32\'"]\n',
    )
    assert "| `maple-demo` | Demo | `maple-core` | `numpy`, `windows-capture` |" in references.packages(repo).content


# --- budgets ----------------------------------------------------------------------------


def test_a_planned_budget_needs_no_benchmark(repo: Path):
    assert budgets.check(repo) == []
    assert "| `demo.step` | 5 us | planned | R0 | One step |" in budgets.table(repo).content


def test_an_enforced_budget_without_a_benchmark_is_found(repo: Path):
    _put(repo, "docs/standards/performance.toml", BUDGET.format(status="enforced"))
    assert "demo.step is enforced but no benchmark measures it" in _messages(budgets.check(repo))

    _put(repo, "packages/demo/benchmarks/test_bench_demo.py", 'assert took <= budget_limit("demo.step")\n')
    assert budgets.check(repo) == []


def test_a_benchmark_citing_an_unknown_or_planned_budget_is_found(repo: Path):
    _put(repo, "packages/demo/benchmarks/test_bench_demo.py", 'budget_limit("demo.step")\nbudget_limit("demo.gone")\n')
    text = _messages(budgets.check(repo))
    assert "'demo.step', which is not an enforced budget" in text
    assert "'demo.gone', which is not an enforced budget" in text


def test_a_malformed_or_repeated_budget_is_found(repo: Path):
    entry = BUDGET.format(status="someday").replace('unit = "us"', 'unit = "hours"')
    _put(repo, "docs/standards/performance.toml", entry + entry)
    text = _messages(budgets.check(repo))
    assert "listed twice" in text
    assert "status must be one of" in text
    assert "unit must be one of" in text


def test_a_benchmark_reads_its_limit_from_the_budget_file(repo: Path):
    assert bench.budget_limit("demo.step", repo) == 5
    assert bench.repository_root(repo / "packages/demo/src") == repo
    with pytest.raises(KeyError):
        bench.budget_limit("demo.gone", repo)
    with pytest.raises(FileNotFoundError):
        bench.repository_root(repo.parent)


def test_a_measurement_is_microseconds_per_call():
    calls: list[int] = []
    took = bench.micros_per_call(lambda: calls.append(1), calls=50, rounds=2)
    assert len(calls) == 100
    assert 0 < took < 1000


# --- the command ------------------------------------------------------------------------


def test_stale_generated_files_fail_until_written(git_repo: Path, capsys: pytest.CaptureFixture[str]):
    repo = git_repo
    assert main(["--root", str(repo)]) == 1
    assert "generated content is stale" in capsys.readouterr().out

    assert main(["--root", str(repo), "--write"]) == 0
    assert "all checks passed" in capsys.readouterr().out
    assert (repo / "docs/reference/log-events.md").is_file()
    assert (repo / "docs/reference/packages.md").is_file()
    assert (repo / "docs/reference/performance-budgets.md").is_file()
    assert run(repo, regenerate=False) == []


def test_a_finding_is_printed_as_path_line_message(git_repo: Path, capsys: pytest.CaptureFixture[str]):
    repo = git_repo
    main(["--root", str(repo), "--write"])
    _module(repo, "cache = {}\n")
    capsys.readouterr()
    assert main(["--root", str(repo)]) == 1
    out = capsys.readouterr().out
    assert "packages/demo/src/maple_demo/work.py:2: module variable `cache`" in out
    assert "1 finding(s)" in out


def test_generated_files_use_line_feeds(repo: Path):
    write(repo, Generated("docs/reference/x.md", "a\nb\n"))
    assert (repo / "docs/reference/x.md").read_bytes() == b"a\nb\n"


# --- cases found in review --------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("state, lock = {}, threading.Lock()", "module variable `state`"),
        ("FIRST, SECOND = [], 2", "mutable container"),
        ("ITEMS = ([], 1)", "mutable container"),
        ("PAIR = (Lock(), 1)", "built at import"),
        ("CONFIG.retries = 3", "changes an object at import"),
        ("TABLE['key'] = 1", "changes an object at import"),
        ("COUNT += 1", "runs at import"),
    ],
)
def test_unpacking_nesting_and_mutation_do_not_slip_through(repo: Path, line: str, problem: str):
    _module(repo, line + "\n")
    assert problem in _messages(module_state.check(repo))


def test_the_exception_comment_may_sit_on_any_line_of_the_statement(repo: Path):
    _module(repo, "CLOCK = PerfClock(\n    1,\n)  # module-state: stateless\n")
    assert module_state.check(repo) == []


@pytest.mark.parametrize(
    ("call", "problem"),
    [
        ('audit_log.info(f"bad {x}")', "plain string"),
        ('self._round_logger.info("Round done")', "dotted lower-case name"),
        ('log.bind(round_id=3).info(f"bad {x}")', "plain string"),
        ('log.info("round.done", **fields)', "a **mapping hides what is logged"),
        ('log.info("login.done", username=name)', "who the player is"),
    ],
)
def test_other_logger_names_bound_loggers_and_hidden_fields_are_checked(repo: Path, call: str, problem: str):
    _module(repo, call + "\n")
    assert problem in _messages(log_events.check(repo))


def test_a_dialog_or_a_catalog_is_not_a_logger(repo: Path):
    _module(repo, 'dialog.critical("Title")\ncatalog.info("Entry")\n')
    assert log_events.check(repo) == []


def test_the_same_event_logged_twice_in_one_file_is_one_catalogue_row(repo: Path):
    _module(repo, 'log.info("round.done", took_ms=1)\nlog.info("round.done", took_ms=2)\n')
    assert log_events.catalogue(repo).content.count("`round.done`") == 1


def test_an_unreadable_budget_file_is_a_finding_not_a_crash(repo: Path):
    _put(repo, "docs/standards/performance.toml", '[[budget]]\nname = "demo.step"\n')
    assert "cannot read the budget file (KeyError" in _messages(budgets.check(repo))
    assert "| Budget |" in budgets.table(repo).content

    _put(repo, "docs/standards/performance.toml", "[[budget\n")
    assert "cannot read the budget file (TOMLDecodeError" in _messages(budgets.check(repo))


def test_a_commented_out_citation_does_not_count_and_nested_benchmarks_do(repo: Path):
    _put(repo, "docs/standards/performance.toml", BUDGET.format(status="enforced"))
    _put(repo, "packages/demo/benchmarks/test_bench_demo.py", '# assert took <= budget_limit("demo.step")\n')
    assert "no benchmark measures it" in _messages(budgets.check(repo))

    _put(repo, "packages/demo/benchmarks/deep/test_bench_deep.py", 'assert took <= budget_limit("demo.step")\n')
    assert budgets.check(repo) == []


def test_a_longer_word_ending_in_the_prefix_is_not_a_reference(repo: Path):
    _put(repo, "docs/notes.md", f"QUADR-12 and X{ADR}7\n")
    assert adr_refs.check(repo) == []
