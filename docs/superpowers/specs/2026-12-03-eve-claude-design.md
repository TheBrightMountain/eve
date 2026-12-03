# eve claude — design

Date: 2026-12-03
Status: implemented (branch eve-claude)

## 1. Purpose

nms has two Claude subscriptions. When one hits its usage limit, they want to
move **every** Claude Code session on the machine to the other one, and later
go back to the normal `/login` account. Restarting sessions to pick up the
change is fine.

`eve claude` keeps named long-lived tokens (from `claude setup-token`) and
switches which one Claude Code uses.

## 2. Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| **A. Write `env.CLAUDE_CODE_OAUTH_TOKEN` into `~/.claude/settings.json`** | Reaches every way Claude is started (terminal, IDE, scripts); no shell setup. eve edits a file Claude also writes, and the active token sits in it in plain text | **Chosen** |
| B. `claude()` shell function reading eve's current selection | Never touches Claude's files, but only works when Claude is started from bash; needs a `.bashrc` change | Rejected: doesn't reach every session |
| C. Swap `~/.claude/.credentials.json` | Undocumented format; can break the real login | Rejected |

Verified 2026-12-03 on Claude Code 2.1.335: with a fake token in a settings
file's `env`, `claude auth status` reports `Auth token: CLAUDE_CODE_OAUTH_TOKEN`
and requests fail with `401 OAuth access token is invalid`. So Claude does
authenticate from settings `env`.

## 3. Command surface

```
eve claude add <name> [--token T] [--force]   save a token (prompted, hidden, if --token is left out)
eve claude use <name>                         make every new Claude session use it
eve claude use --default                      remove eve's token; Claude falls back to /login
eve claude ls                                 accounts, * = current, token tail, added / expires ~
eve claude rm <name>                          forget a token (if current, falls back to --default first)
```

nms asked for these commands; the details below are Claude's proposals:

- **Name is a positional argument** (`add work`), the same as `eve aws account add <name>`. *(nms first wrote `--name`; change this if you prefer that.)*
- **The token is prompted for when `--token` is left out**, so it stays out of your shell history. `--token` still works for pasting it in directly.
- **`add` refuses a name that already exists unless `--force`.** Use `--force` to replace an expired token. If you replace the current account's token, eve also updates `settings.json`.
- **A soft check on the token:** if it doesn't start with `sk-ant-oat`, eve warns but still saves it. eve doesn't send a test request, because that would use up some of your quota.
- **`ls` shows each token's expiry as "added + 1 year"**, because setup-tokens last one year. It also shows a `default (/login)` row, starred when no eve token is active.
- **Every change says what eve changed:** which file and which key, and a reminder to restart running Claude sessions. This follows eve's rule of being honest about what it does.

## 4. Storage

- `~/.config/eve/claude.json` holds `{"accounts": {<name>: {"token": ..., "added": "YYYY-MM-DD"}}}`.
  - The file is `0600` from the moment it's created, and written atomically.
  - This is the first time eve stores secrets; `eve aws` never does. The README says so.
- **No stored "current"** *(changed while building)*: the current account is whichever saved token sits in Claude's settings, so eve and Claude can't disagree. The folder isn't chmod-ed because it's shared with `eve aws`; the file's mode is what protects the tokens.
- The Claude settings file is `$CLAUDE_CONFIG_DIR/settings.json`, falling back to `~/.claude/settings.json`.
  - eve changes only `env.CLAUDE_CODE_OAUTH_TOKEN`. It keeps every other key, keeps the key order, and keeps the file's permissions. It follows a symlinked `settings.json` (dotfiles) to its target, writes atomically, and drops `env` if that leaves it empty.
  - eve refuses to touch the file if it isn't valid JSON, and points at the file.

## 5. Safety and warnings

- **Mismatch:** if `settings.json` holds a token that eve doesn't know, `ls` shows it. `use` then says it is replacing that token.
- **Something else overrides the token:** if `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, or `apiKeyHelper` is set in the shell or in settings, Claude uses that instead of eve's token. `use` warns about it.
- **Same variable already set:** `use` also warns if `CLAUDE_CODE_OAUTH_TOKEN` is exported in the shell.
- **Missing features:** `use <name>` reminds once that token sessions have no claude.ai connectors and no Remote Control. `--default` brings them back.

## 6. Non-goals

- Picking an account per terminal or per project. The switch is global, by choice.
- Switching automatically when a limit is hit.
- Checking usage or limits.
- Running `claude setup-token` for you. Run it yourself, then `eve claude add`.
- Encrypting the token store or keeping it in a keyring.

## 7. Left to the builder

- The module layout should mirror `eve/aws` (`state.py`, `commands.py`).
- Tests use a temp `XDG_CONFIG_HOME` and a temp `CLAUDE_CONFIG_DIR`.
- README section.
