"""The agent's settings, its data folder, and what it reads of a legacy bot's settings."""

import shutil
from pathlib import Path

import pytest
from maple_agent.folders import DataFolder, data_folder, installation
from maple_agent.legacy_settings import read_legacy_settings
from maple_agent.settings import AgentSettings, load_agent_settings
from maple_core.errors import SettingsError
from maple_core.timing import FakeClock
from pydantic import ValidationError

LEGACY = Path(__file__).parent / "fixtures" / "legacy_config.json"


def settings_file(folder: Path, text: str) -> Path:
    path = folder / "settings.toml"
    path.write_text(text, encoding="utf-8")
    return path


# --- the agent's own ------------------------------------------------------------------------


def test_without_a_file_the_agent_only_watches_and_listens_on_this_machine(tmp_path: Path):
    settings = load_agent_settings(tmp_path / "none.toml", {})
    assert settings == AgentSettings()
    assert settings.watch_only is True
    assert (str(settings.api.bind_host), settings.api.port) == ("127.0.0.1", 7777)
    assert (settings.capture.window_title, settings.logging.level) == ("MapleStory", "INFO")


def test_the_environment_overrides_the_file(tmp_path: Path):
    file = settings_file(tmp_path, '[api]\nport = 7001\n[logging]\nlevel = "DEBUG"\n')
    settings = load_agent_settings(file, {"MAPLE_AGENT_API__PORT": "7002", "MAPLE_LIVE": "1"})
    assert (settings.api.port, settings.logging.level) == (7002, "DEBUG")


def test_only_the_settings_file_can_turn_watch_only_off(tmp_path: Path):
    off = {"MAPLE_AGENT_WATCH_ONLY": "false"}
    for text in ("", "watch_only = true\n"):
        with pytest.raises(SettingsError, match="only in the settings file"):
            load_agent_settings(settings_file(tmp_path, text), off)
    file = settings_file(tmp_path, "watch_only = false\n")
    assert load_agent_settings(file, {}).watch_only is False
    assert load_agent_settings(file, {"MAPLE_AGENT_WATCH_ONLY": "true"}).watch_only is True


@pytest.mark.parametrize("text", ['watch_only = "false"\n', "watch_only = 0\n", "watch_onyl = false\n", "[ap]\n"])
def test_what_is_not_quite_a_setting_is_refused(tmp_path: Path, text: str):
    with pytest.raises(SettingsError):
        load_agent_settings(settings_file(tmp_path, text), {})


def test_a_token_put_where_its_reference_belongs_is_refused_and_not_repeated(tmp_path: Path):
    with pytest.raises(SettingsError) as refused:
        load_agent_settings(settings_file(tmp_path, '[api]\ntoken = "my-real-token"\n'), {})
    assert "my-real-token" not in str(refused.value)


# --- the data folder ------------------------------------------------------------------------


def test_the_data_folder_is_the_given_one_then_the_environments_then_the_users(tmp_path: Path):
    environ = {"MAPLE_DATA_DIR": str(tmp_path / "env"), "LOCALAPPDATA": str(tmp_path / "local")}
    assert data_folder(tmp_path / "given", environ).root == tmp_path / "given"
    assert data_folder(None, environ).root == tmp_path / "env"
    environ["MAPLE_DATA_DIR"] = ""
    assert data_folder(None, environ).root == tmp_path / "local" / "maple-agent"
    with pytest.raises(SettingsError, match="--data-dir"):
        data_folder(None, {})
    assert list(tmp_path.iterdir()) == []


def test_a_folder_named_by_spaces_is_none_and_every_folder_is_absolute(tmp_path: Path):
    environ = {"MAPLE_DATA_DIR": "  ", "LOCALAPPDATA": "local"}
    found = data_folder(None, environ)
    assert (found.root, found.named_by) == (Path("local").absolute() / "maple-agent", "the default")
    assert data_folder(None, {"MAPLE_DATA_DIR": "here"}).root == Path("here").absolute()
    with pytest.raises(SettingsError, match="names no folder"):
        data_folder(Path("  "), environ)
    with pytest.raises(SettingsError, match="--data-dir"):
        data_folder(None, {"LOCALAPPDATA": " "})


def test_the_log_lies_outside_what_the_api_serves(tmp_path: Path):
    folder = DataFolder(tmp_path / "new")
    folder.make()
    folder.make()
    assert folder.log_file.parent.is_dir()
    assert folder.debug.is_dir()
    assert not folder.log_file.is_relative_to(folder.debug)


def test_an_installation_without_its_assets_is_said(tmp_path: Path):
    assert (installation() / "assets" / "manifest.json").is_file()
    with pytest.raises(SettingsError, match="incomplete"):
        installation(tmp_path)


# --- the legacy bot's -----------------------------------------------------------------------


def legacy_bot(folder: Path, text: str | None = None) -> Path:
    path = folder / ".settings" / "config.json"
    path.parent.mkdir(parents=True)
    if text is None:
        shutil.copy(LEGACY, path)
    else:
        path.write_text(text, encoding="utf-8")
    return folder


def test_a_legacy_bots_settings_are_read_and_not_a_byte_is_changed(tmp_path: Path):
    bot = legacy_bot(tmp_path)
    path = bot / ".settings" / "config.json"
    before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(bot.rglob("*")))
    read = read_legacy_settings(bot)
    first, second = read.presets["1"], read.presets["2"]
    assert first is not None
    assert second is not None
    assert (first.command_book, first.routine, first.auto_ardent) == ("kanna", "lowerlevel3loot", True)
    assert (second.routine, second.auto_ardent) == ("lockeddoorvac", False)
    assert read.presets["3"] is None
    assert read.notifications.sms_enabled
    switches = read.lie_detector
    assert (switches.name_list, switches.paths_tracker, switches.text_check) == (False, True, False)
    assert (path.read_bytes(), path.stat().st_mtime_ns, sorted(bot.rglob("*"))) == before


def test_no_secret_and_no_name_of_the_legacy_file_can_be_shown(tmp_path: Path):
    read = read_legacy_settings(legacy_bot(tmp_path))
    shown = [read.model_dump_json(), str(read.model_dump()), repr(read), str(read), str(read.notifications.char_name)]
    assert "kanna" in shown[0]
    for text in shown:
        assert "MadeUpName" not in text
        assert "made-up" not in text
        assert "+1000" not in text
    assert read.notifications.char_name.get_secret_value() == "MadeUpName"  # whoever needs it has to ask


def test_what_was_read_cannot_be_changed(tmp_path: Path):
    read = read_legacy_settings(legacy_bot(tmp_path))
    with pytest.raises(TypeError):
        read.presets["1"] = None  # type: ignore[index]
    with pytest.raises(ValidationError):
        read.presets = {}


def test_a_legacy_file_without_the_optional_parts_has_the_legacy_defaults(tmp_path: Path):
    read = read_legacy_settings(legacy_bot(tmp_path, '{"presets": {"1": {}}}'))
    assert read.presets["1"] is not None
    assert read.presets["1"].command_book is None
    assert (read.lie_detector.name_list, read.lie_detector.paths_tracker) == (True, True)


def test_a_switch_that_is_text_is_an_error_that_names_it_and_not_its_value(tmp_path: Path):
    bot = legacy_bot(tmp_path, '{"lie_detector": {"name_list": "no-thanks"}}')
    with pytest.raises(SettingsError, match=r"lie_detector\.name_list") as refused:
        read_legacy_settings(bot)
    assert "no-thanks" not in str(refused.value)


def test_an_error_does_not_repeat_the_files_own_keys(tmp_path: Path):
    bot = legacy_bot(tmp_path, '{"presets": {"MadeUpName": {"auto_ardent": "yes"}}}')
    with pytest.raises(SettingsError, match=r"presets\.\*\.auto_ardent") as refused:
        read_legacy_settings(bot)
    assert "MadeUpName" not in str(refused.value)


@pytest.mark.parametrize("error", [PermissionError(13, "in use"), FileNotFoundError(2, "being replaced")])
def test_a_file_that_is_locked_or_away_for_a_moment_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
):
    bot, read_bytes, times = legacy_bot(tmp_path), Path.read_bytes, iter([error, error])

    def held_for_a_moment(path: Path) -> bytes:
        for problem in times:
            raise problem
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", held_for_a_moment)
    assert read_legacy_settings(bot, FakeClock()).presets["1"] is not None


def test_a_file_the_legacy_bot_is_just_writing_is_read_again(tmp_path: Path):
    bot = legacy_bot(tmp_path, '{"presets": {"1"')

    class Writing(FakeClock):
        def advance(self, seconds: float) -> None:
            super().advance(seconds)
            shutil.copy(LEGACY, bot / ".settings" / "config.json")

    assert read_legacy_settings(bot, Writing()).presets["1"] is not None


@pytest.mark.parametrize("text", ["", "not json", "[]"])
def test_a_legacy_file_that_stays_broken_is_said(tmp_path: Path, text: str):
    with pytest.raises(SettingsError, match="legacy settings"):
        read_legacy_settings(legacy_bot(tmp_path, text), FakeClock())


def test_a_folder_without_a_legacy_bot_is_said(tmp_path: Path):
    with pytest.raises(SettingsError, match="cannot be read"):
        read_legacy_settings(tmp_path, FakeClock())
