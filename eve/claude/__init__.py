import rich_click as click

from eve.claude.commands import add, ls, rm, use

HELP = """Switch every Claude Code session between your Claude accounts.

Get a token for each account with `claude setup-token`, save it once, then flip:

- `add <name>` - save a token (asked for, hidden)
- `use <name>` - every new Claude session uses that account
- `use --default` - back to the account you signed in to with /login
- `ls` - saved accounts; `*` marks the one in use
- `rm <name>` - forget one

eve writes only `env.CLAUDE_CODE_OAUTH_TOKEN` in `~/.claude/settings.json`.
Restart running sessions after switching. Token sessions have no claude.ai
connectors or Remote Control; `use --default` brings them back.
"""


@click.group("claude", help=HELP)
def claude_group():
    pass


for command in (ls, add, use, rm):
    claude_group.add_command(command)
