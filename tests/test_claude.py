"""eve claude: saved tokens and the one key it writes in Claude's settings.

Everything runs against a temp XDG_CONFIG_HOME and CLAUDE_CONFIG_DIR.
"""

import json
import os
import stat

import pytest
from click.testing import CliRunner

from eve.claude import store
from eve.cli import cli

TOKEN_A = "sk-ant-oat01-aaaaaaaaaaaaaaaaaaaa-AAAAAA"
TOKEN_B = "sk-ant-oat01-bbbbbbbbbbbbbbbbbbbb-BBBBBB"
SETTINGS = {"permissions": {"allow": ["Bash(ls)"]}, "model": "opus", "env": {"FOO": "bar"}, "theme": "dark"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    for key in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    settings = tmp_path / "claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps(SETTINGS, indent=2) + "\n", encoding="utf-8")
    settings.chmod(0o664)
    return {"settings": settings, "tmp": tmp_path}


def run(*args, input=None):
    return CliRunner().invoke(cli, ["claude", *args], input=input)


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
    assert res.exit_code == 1 and "--force" in res.output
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
    assert res.exit_code == 0 and "doesn't look like" in res.output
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
    assert stat.S_IMODE(env["settings"].stat().st_mode) == 0o664
    assert "Restart" in res.output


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
    assert res.exit_code == 0 and "Already" in res.output
    assert settings_data(env) == SETTINGS


def test_use_needs_exactly_one_of_name_or_default(env):
    add_both()
    assert run("use").exit_code == 1
    assert run("use", "a", "--default").exit_code == 1


def test_use_unknown_account(env):
    res = run("use", "nope")
    assert res.exit_code == 1 and "No saved account" in res.output


def test_use_creates_missing_settings(env):
    env["settings"].unlink()
    add_both()
    assert run("use", "a").exit_code == 0
    assert settings_data(env) == {"env": {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN_A}}
    assert stat.S_IMODE(env["settings"].stat().st_mode) == 0o600


def test_use_refuses_invalid_settings_json(env):
    env["settings"].write_text("{ not json")
    add_both()
    res = run("use", "a")
    assert res.exit_code == 1 and "won't touch it" in res.output
    assert env["settings"].read_text() == "{ not json"


def test_use_follows_symlinked_settings(env):
    real = env["tmp"] / "dotfiles" / "settings.json"
    real.parent.mkdir()
    env["settings"].rename(real)
    env["settings"].symlink_to(real)
    add_both()
    assert run("use", "a").exit_code == 0
    assert env["settings"].is_symlink()
    assert json.loads(real.read_text())["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


def test_use_warns_about_unknown_token_it_replaces(env):
    env["settings"].write_text(json.dumps({"env": {"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-someone-else"}}))
    add_both()
    res = run("use", "a")
    assert "doesn't know" in res.output
    assert settings_data(env)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN_A


def test_use_warns_about_sources_that_win(env, monkeypatch):
    env["settings"].write_text(json.dumps({"apiKeyHelper": "/bin/key"}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "y")
    add_both()
    res = run("use", "a")
    assert res.exit_code == 0
    assert "ANTHROPIC_API_KEY is set in your shell" in res.output
    assert "apiKeyHelper" in res.output
    assert "exported in this shell" in res.output


def test_use_warns_on_expired_token(env):
    add_both()
    accounts = store.load_accounts()
    accounts["a"]["added"] = "2020-01-01"
    store.save_accounts(accounts)
    assert "probably expired" in run("use", "a").output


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
    assert "doesn't know" in run("ls").output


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
