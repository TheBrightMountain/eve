"""Where `eve claude` keeps things, and the one key it writes in Claude's settings.

~/.config/eve/claude.json         the saved tokens (0600). The only secrets eve stores.
~/.claude/settings.json           Claude Code's user settings. eve touches only
  (or $CLAUDE_CONFIG_DIR/...)     env.CLAUDE_CODE_OAUTH_TOKEN and leaves the rest alone.

Which account is current is never stored: it is whichever saved token sits in
Claude's settings, so the two can't drift apart.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from eve.console import error, info

TOKEN_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
TOKEN_PREFIX = "sk-ant-oat"
TOKEN_LIFETIME = timedelta(days=365)
# Auth sources Claude Code ranks above CLAUDE_CODE_OAUTH_TOKEN.
OVERRIDING_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")
REPLACE_ATTEMPTS = 20


class ClaudeError(RuntimeError):
    """Something eve won't do. `hint` is the next thing to try, if eve knows one."""

    def __init__(self, message, hint=None):
        super().__init__(message)
        self.hint = hint


@contextlib.contextmanager
def reporting():
    """Turn a ClaudeError into a message and exit code 1 instead of a traceback."""
    try:
        yield
    except ClaudeError as exc:
        error(str(exc))
        if exc.hint:
            info(exc.hint)
        sys.exit(1)


def _write_json(path, data, mode):
    """Write atomically, with `mode` set before any content lands on disk.

    Always LF and UTF-8, on Windows too. Windows refuses to replace a file that
    another program (a running Claude, an editor, antivirus) has open for a
    moment, so the swap is retried briefly before giving up with a clear error.
    """
    tmp = path.with_name(f".{path.name}.eve-tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.unlink(missing_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.chmod(tmp, mode)  # O_CREAT's mode is filtered by the umask
        for attempt in range(REPLACE_ATTEMPTS):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt == REPLACE_ATTEMPTS - 1:
                    raise
                time.sleep(0.1)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ClaudeError(
            f"Couldn't write {path} ({exc.strerror or exc}).",
            "Is it read-only, or held open by another program? Close that and try again.",
        ) from exc


def today():
    """Today in local time - token lifetimes are counted in days, the way you'd read them."""
    return datetime.now().astimezone().date()


def tail(token):
    return f"…{token[-6:]}" if token else "-"


def expires(added):
    return date.fromisoformat(added) + TOKEN_LIFETIME


# -- eve's saved tokens ----------------------------------------------------------------------------


def store_path():
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "eve" / "claude.json"


def load_accounts():
    path = store_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("accounts", {})
    except json.JSONDecodeError as exc:
        raise ClaudeError(f"{path} is not valid JSON ({exc}).", "Fix or delete it, then try again.") from exc


def save_accounts(accounts):
    _write_json(store_path(), {"accounts": accounts}, 0o600)


# -- Claude Code's settings ------------------------------------------------------------------------


def settings_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(base).expanduser() / "settings.json"


def load_settings():
    path = settings_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ClaudeError(
            f"{path} is not valid JSON ({exc}) - eve won't touch it.", f"Fix it first, e.g. in an editor: {path}"
        ) from exc
    if not isinstance(data, dict):
        raise ClaudeError(f"{path} doesn't hold a JSON object - eve won't touch it.")
    return data


def active_token():
    env = load_settings().get("env")
    return env.get(TOKEN_KEY) if isinstance(env, dict) else None


def set_active_token(token):
    """Put `token` in env.CLAUDE_CODE_OAUTH_TOKEN, or remove the key when token is None.

    Returns the file written. Follows a symlinked settings.json (dotfiles) to its target.
    """
    path = settings_path()
    data = load_settings()
    env = data.get("env")
    if env is not None and not isinstance(env, dict):
        raise ClaudeError(f"`env` in {path} is not an object - eve won't touch it.")
    env = dict(env or {})
    if token is None:
        env.pop(TOKEN_KEY, None)
    else:
        env[TOKEN_KEY] = token
    if env:
        data["env"] = env
    else:
        data.pop("env", None)
    target = path.resolve() if path.exists() else path
    mode = (target.stat().st_mode & 0o777) if target.exists() else 0o600
    _write_json(target, data, mode)
    return path


def active_name(accounts, token=None):
    """The saved account whose token is in Claude's settings, if any."""
    token = active_token() if token is None else token
    return next((name for name, acc in accounts.items() if token and acc["token"] == token), None)


def overrides():
    """Auth sources that would win over the token eve sets, as human-readable lines."""
    found = [f"{key} is set in your shell" for key in OVERRIDING_ENV if os.environ.get(key)]
    settings = load_settings()
    env = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    found += [f"{key} is set in {settings_path()}" for key in OVERRIDING_ENV if env.get(key)]
    if settings.get("apiKeyHelper"):
        found.append(f"apiKeyHelper is set in {settings_path()}")
    return found
