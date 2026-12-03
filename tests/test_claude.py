"""eve claude: saved tokens and the one key it writes in Claude's settings.

Everything runs against a temp XDG_CONFIG_HOME and CLAUDE_CONFIG_DIR.
"""

import json
import os
import stat

import pytest
from click.testing import CliRunner

from eve.claude import commands, store
from eve.cli import cli
from eve.console import console

POSIX = os.name != "nt"  # Windows has no owner/group/other bits to check
TOKEN_A = "sk-ant-oat01-aaaaaaaaaaaaaaaaaaaa-AAAAAA"
TOKEN_B = "sk-ant-oat01-bbbbbbbbbbbbbbbbbbbb-BBBBBB"
SETTINGS = {"permissions": {"allow": ["Bash(ls)"]}, "model": "opus", "env": {"FOO": "bar"}, "theme": "dark"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Messages carry long paths (very long on Windows); keep wrapping out of the way.
    monkeypatch.setattr(console, "_width", 1000)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    for key in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    settings = tmp_path / "claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps(SETTINGS, indent=2) + "\n", encoding="utf-8")
    settings.chmod(0o664)
    return {"settings": settings, "tmp": tmp_path}


class Out(str):
    """CLI output, compared with line breaks collapsed: rich wraps long paths wherever the width runs out."""

    def __contains__(self, text):
        return " ".join(text.split()) in " ".join(self.split())


def run(*args, input=None):
    res = CliRunner().invoke(cli, ["claude", *args], input=input)
    res.out = Out(res.output)
    return res


def settings_data(env):
    return json.loads(env["settings"].read_text(encoding="utf-8"))


def add_both():
    assert run("add", "a", "--token", TOKEN_A).exit_code == 0
    assert run("add", "b", "--token", TOKEN_B).exit_code == 0


# -- add -------------------------------------------------------------------------------------------


def test_add_saves_token_owner_only(env):
    res = run("add", "a", "--token", TOKEN_A)
    assert res.exit_code == 0, res.output
    path = store.store_path()
    if POSIX:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    saved = json.loads(path.read_text())["accounts"]["a"]
    assert saved["token"] == TOKEN_A and saved["added"]
    assert TOKEN_A not in res.output  # only the tail is shown
    assert settings_data(env) == SETTINGS  # adding doesn't switch


def test_add_prompts_hidden_when_token_left_out(env):
    res = run("add", "a", input=f"  {TOKEN_A}  \n")
    assert res.exit_code == 0, res.output
    assert store.load_accounts()["a"]["token"] == TOKEN_A
    assert TOKEN_A not in res.output


def test_add_refuses_existing_name_without_force(env):
    run("add", "a", "--token", TOKEN_A)
    res = run("add", "a", "--token", TOKEN_B)
    assert res.exit_code == 1 and "--force" in res.out
    assert store.load_accounts()["a"]["token"] == TOKEN_A


def test_add_force_on_active_account_updates_settings(env):
    run("add", "a", "--token", TOKEN_A)
    run("use", "a")
    res = run("add", "a", "--token", TOKEN_B, "--force")
    assert res.exit_code == 0, res.output
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_B


@pytest.mark.parametrize("name", ["default", "-x", "a b", "a/b"])
def test_add_rejects_bad_names(env, name):
    assert run("add", name, "--token", TOKEN_A).exit_code != 0
    assert store.load_accounts() == {}


def test_add_warns_on_odd_token_but_saves(env):
    res = run("add", "a", "--token", "not-a-setup-token")
    assert res.exit_code == 0 and "doesn't look like" in res.out
    assert "a" in store.load_accounts()


# -- use -------------------------------------------------------------------------------------------


def test_use_sets_only_the_token_and_keeps_the_rest(env):
    add_both()
    res = run("use", "b")
    assert res.exit_code == 0, res.output
    data = settings_data(env)
    assert data["env"] == {"FOO": "bar", "CLAUDE_CODE_OAUTH_TOKEN": TOKEN_B}
    assert list(data) == list(SETTINGS)  # key order kept
    assert {k: v for k, v in data.items() if k != "env"} == {k: v for k, v in SETTINGS.items() if k != "env"}
    if POSIX:
        assert stat.S_IMODE(env["settings"].stat().st_mode) == 0o664
    assert "Restart" in res.out


def test_use_switches_between_accounts(env):
    add_both()
    run("use", "a")
    run("use", "b")
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_B


def test_use_default_removes_key_and_empty_env(env):
    env["settings"].write_text(json.dumps({"model": "opus"}))
    add_both()
    run("use", "a")
    res = run("use", "--default")
    assert res.exit_code == 0, res.output
    assert settings_data(env) == {"model": "opus"}


def test_use_default_keeps_other_env_keys(env):
    add_both()
    run("use", "a")
    run("use", "--default")
    assert settings_data(env)["env"] == {"FOO": "bar"}


def test_use_default_when_already_default(env):
    res = run("use", "--default")
    assert res.exit_code == 0 and "Already" in res.out
    assert settings_data(env) == SETTINGS


def test_use_needs_exactly_one_of_name_or_default(env):
    add_both()
    assert run("use").exit_code == 1
    assert run("use", "a", "--default").exit_code == 1


def test_use_unknown_account(env):
    res = run("use", "nope")
    assert res.exit_code == 1 and "No saved account" in res.out


def test_use_creates_missing_settings(env):
    env["settings"].unlink()
    add_both()
    assert run("use", "a").exit_code == 0
    assert settings_data(env) == {"env": {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN_A}}
    if POSIX:
        assert stat.S_IMODE(env["settings"].stat().st_mode) == 0o600


def test_use_refuses_invalid_settings_json(env):
    env["settings"].write_text("{ not json")
    add_both()
    res = run("use", "a")
    assert res.exit_code == 1 and "won't touch it" in res.out
    assert env["settings"].read_text() == "{ not json"


def test_use_follows_symlinked_settings(env):
    real = env["tmp"] / "dotfiles" / "settings.json"
    real.parent.mkdir()
    env["settings"].rename(real)
    try:
        env["settings"].symlink_to(real)
    except OSError:
        pytest.skip("this Windows account can't create symlinks")
    add_both()
    assert run("use", "a").exit_code == 0
    assert env["settings"].is_symlink()
    assert json.loads(real.read_text())["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


def test_use_warns_about_unknown_token_it_replaces(env):
    env["settings"].write_text(json.dumps({"env": {"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-someone-else"}}))
    add_both()
    res = run("use", "a")
    assert "doesn't know" in res.out
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


def test_use_warns_about_sources_that_win(env, monkeypatch):
    env["settings"].write_text(json.dumps({"apiKeyHelper": "/bin/key"}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "y")
    add_both()
    res = run("use", "a")
    assert res.exit_code == 0
    assert "ANTHROPIC_API_KEY is set in your shell" in res.out
    assert "apiKeyHelper" in res.out
    assert "exported in this shell" in res.out


def test_use_warns_on_expired_token(env):
    add_both()
    accounts = store.load_accounts()
    accounts["a"]["added"] = "2020-01-01"
    store.save_accounts(accounts)
    assert "probably expired" in run("use", "a").out


# -- ls / rm ---------------------------------------------------------------------------------------


def test_ls_marks_default_then_the_active_account(env):
    add_both()
    starred = lambda out: [line.split()[1] for line in out.splitlines() if line.startswith("*")]
    assert starred(run("ls").output) == ["default"]
    run("use", "b")
    out = run("ls").output
    assert starred(out) == ["b"]
    assert TOKEN_B not in out and TOKEN_B[-6:] in out


def test_ls_flags_unknown_token(env):
    env["settings"].write_text(json.dumps({"env": {"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-mystery"}}))
    assert "doesn't know" in run("ls").out


def test_rm_active_falls_back_to_default(env):
    add_both()
    run("use", "a")
    res = run("rm", "a")
    assert res.exit_code == 0, res.output
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in settings_data(env)["env"]
    assert set(store.load_accounts()) == {"b"}


def test_rm_other_account_leaves_settings(env):
    add_both()
    run("use", "a")
    run("rm", "b")
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


def test_rm_unknown(env):
    assert run("rm", "nope").exit_code == 1


def test_no_temp_files_left_behind(env):
    add_both()
    run("use", "a")
    leftovers = [p for p in env["tmp"].rglob("*") if p.name.endswith(".eve-tmp")]
    assert leftovers == []
    assert not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")


# -- cross-platform --------------------------------------------------------------------------------


def test_files_are_written_with_lf_endings(env):
    add_both()
    run("use", "a")
    for path in (env["settings"], store.store_path()):
        raw = path.read_bytes()
        assert b"\r\n" not in raw and raw.endswith(b"}\n")


def test_settings_locked_by_another_program_gives_a_clear_error(env, monkeypatch):
    add_both()
    monkeypatch.setattr(store, "REPLACE_ATTEMPTS", 2)
    monkeypatch.setattr(store.time, "sleep", lambda s: None)

    def locked(self, target):
        raise PermissionError(13, "The process cannot access the file")

    monkeypatch.setattr(store.Path, "replace", locked)
    res = run("use", "a")
    assert res.exit_code == 1 and "Couldn't write" in res.out and "held open" in res.out
    assert settings_data(env) == SETTINGS
    assert not [p for p in env["tmp"].rglob("*") if p.name.endswith(".eve-tmp")]


def test_replace_is_retried_when_briefly_locked(env, monkeypatch):
    add_both()
    monkeypatch.setattr(store.time, "sleep", lambda s: None)
    real_replace, calls = store.Path.replace, []

    def flaky(self, target):
        calls.append(target)
        if len(calls) < 3:
            raise PermissionError(13, "locked")
        return real_replace(self, target)

    monkeypatch.setattr(store.Path, "replace", flaky)
    assert run("use", "a").exit_code == 0
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


@pytest.mark.parametrize(("windows", "expected"), [(True, "Remove-Item Env:"), (False, "unset ")])
def test_shell_token_hint_fits_the_platform(env, monkeypatch, windows, expected):
    monkeypatch.setattr(commands, "_is_windows", lambda: windows)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "y")
    out = run("use", "--default").output
    assert expected in out


def test_paths_follow_home_when_no_overrides(env, monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setattr(store.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert store.settings_path() == tmp_path / "home" / ".claude" / "settings.json"
    assert store.store_path() == tmp_path / "home" / ".config" / "eve" / "claude.json"
