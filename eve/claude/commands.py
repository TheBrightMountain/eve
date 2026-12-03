"""`eve claude` commands: save tokens by name and switch which one Claude Code uses."""

from __future__ import annotations

import os
import re
from datetime import timedelta

import rich_click as click
from rich.table import Table

from eve.claude import store
from eve.claude.store import TOKEN_KEY, ClaudeError, reporting
from eve.console import console, info, success, warning

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
RESTART = "Restart running Claude sessions to pick up the change."


def _check_name(name):
    if not NAME_RE.match(name):
        raise ClaudeError(f"{name!r} isn't a usable name.", "Use letters, digits, '.', '_' or '-'.")
    if name == "default":
        raise ClaudeError("'default' is taken: it means your /login account.", "Pick another name.")


def _known(accounts, name):
    if name not in accounts:
        hint = "eve claude ls" if accounts else f"claude setup-token, then: eve claude add {name}"
        raise ClaudeError(f"No saved account {name!r}.", hint)
    return accounts[name]


def _wrote(path, what):
    info(f"{what} env.{TOKEN_KEY} in {path}")


def _is_windows():
    return os.name == "nt"


def _warn_shell_token():
    if os.environ.get(TOKEN_KEY):
        warning(f"{TOKEN_KEY} is also exported in this shell - Claude started from it may use that one instead.")
        if _is_windows():
            info(f"Remove-Item Env:{TOKEN_KEY}   (and if it's saved for your user:")
            info(f"[Environment]::SetEnvironmentVariable('{TOKEN_KEY}', $null, 'User'))")
        else:
            info(f"unset {TOKEN_KEY}   (and remove it from ~/.bashrc if it's there)")


@click.command("ls")
def ls():
    """List saved accounts. `*` marks the one Claude uses now."""
    with reporting():
        accounts = store.load_accounts()
        token = store.active_token()
        current = store.active_name(accounts, token)
        today = store.today()

        table = Table(box=None, pad_edge=False)
        for col in ("", "NAME", "TOKEN", "ADDED", "EXPIRES ~"):
            table.add_column(col)
        star = "[accent]*[/accent]"
        table.add_row(star if not token else "", "default", "/login", "-", "-")
        for name in sorted(accounts):
            acc = accounts[name]
            ends = store.expires(acc["added"])
            if ends < today:
                ends_text = f"[error]{ends} (expired)[/error]"
            elif ends - today < timedelta(days=30):
                ends_text = f"[warning]{ends}[/warning]"
            else:
                ends_text = str(ends)
            table.add_row(star if name == current else "", name, store.tail(acc["token"]), acc["added"], ends_text)
        console.print(table)

        if token and not current:
            warning(f"{store.settings_path()} holds a token eve doesn't know ({store.tail(token)}).")
            info("eve claude use <name> replaces it; eve claude use --default removes it.")
        if not accounts:
            info("No saved accounts yet: claude setup-token, then eve claude add <name>")


@click.command("add")
@click.argument("name")
@click.option("--token", help="The token from `claude setup-token`. Asked for (hidden) when left out.")
@click.option("--force", is_flag=True, help="Replace the token of an account that's already saved.")
def add(name, token, force):
    """Save the token from `claude setup-token` as account `NAME`.

    Leave out `--token` to paste it at a hidden prompt, which keeps it out of
    your shell history.
    """
    with reporting():
        _check_name(name)
        accounts = store.load_accounts()
        if name in accounts and not force:
            raise ClaudeError(f"Account {name!r} is already saved.", f"eve claude add {name} --force   (to replace it)")
        if token is None:
            token = click.prompt("Token", hide_input=True)
        token = token.strip()
        if not token:
            raise ClaudeError("The token is empty.")
        if not token.startswith(store.TOKEN_PREFIX):
            warning(f"That doesn't look like a setup-token (they start with {store.TOKEN_PREFIX}). Saving it anyway.")

        was_active = name in accounts and store.active_name(accounts) == name
        accounts[name] = {"token": token, "added": store.today().isoformat()}
        store.save_accounts(accounts)
        success(f"Saved {name} ({store.tail(token)}) in {store.store_path()}")
        if was_active:
            _wrote(store.set_active_token(token), "Updated")
            info(RESTART)
        else:
            info(f"Switch to it with: eve claude use {name}")


@click.command("use")
@click.argument("name", required=False)
@click.option("--default", "default", is_flag=True, help="Go back to the account you signed in to with /login.")
def use(name, default):
    """Make every new Claude session use account `NAME` (or `--default` for /login)."""
    with reporting():
        if bool(name) == default:
            raise ClaudeError("Give an account name or --default (not both).", "eve claude ls")
        accounts = store.load_accounts()

        if default:
            if not store.active_token():
                info("Already on the default (/login) account.")
            else:
                _wrote(store.set_active_token(None), "Removed")
                success("Claude now uses your /login account.")
                info(RESTART)
            _warn_shell_token()
            return

        acc = _known(accounts, name)
        token = store.active_token()
        current = store.active_name(accounts, token)
        if current == name:
            info(f"Already using {name}.")
        else:
            if token and not current:
                warning(f"Replacing a token eve doesn't know ({store.tail(token)}).")
            _wrote(store.set_active_token(acc["token"]), "Set")
            success(f"Claude now uses {name}.")
            info(RESTART)
            info("Token sessions have no claude.ai connectors or Remote Control - eve claude use --default for those.")
        if store.expires(acc["added"]) < store.today():
            warning(f"{name}'s token is probably expired (added {acc['added']}).")
            info(f"claude setup-token, then: eve claude add {name} --force")
        for line in store.overrides():
            warning(f"{line} - Claude will use that instead of {name}.")
        _warn_shell_token()


@click.command("rm")
@click.argument("name")
def rm(name):
    """Forget account `NAME`. If Claude uses it now, falls back to /login first."""
    with reporting():
        accounts = store.load_accounts()
        _known(accounts, name)
        if store.active_name(accounts) == name:
            _wrote(store.set_active_token(None), "Removed")
            info("It was the current account - Claude now uses your /login account.")
            info(RESTART)
        del accounts[name]
        store.save_accounts(accounts)
        success(f"Forgot {name}.")
        info("The token itself stays valid until it expires; eve only deleted its copy.")
