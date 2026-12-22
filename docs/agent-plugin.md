# Agent plugin

The `uirasu` plugin gives a coding agent two things: the [read-only MCP server](mcp-server.md) and
the `uirasu-deals` skill, which tells the agent when to use the server, in which order to call its
tools, and what it must never say. It answers questions such as "Is there a deal for a blue cube?"
or "Vale a pena revender o cubo azul?" from the prices recorded in your own database.

The plugin ships inside the Python package, in the
[Claude Code plugin format](https://code.claude.com/docs/en/plugins/manifest-reference.md):

| File | Content |
| --- | --- |
| `.claude-plugin/plugin.json` | Name, version, paths, and the three read-only tools |
| `.mcp.json` | One local server, started over `stdio` with `-m uirasu.mcp` on your Python |
| `skills/uirasu-deals/SKILL.md` | The skill |

## Get the files

Install `uirasu[mcp]` in a virtual environment, then check the plugin and copy it to a new folder.
No clone of the repository is needed.

```bash
python -m uirasu.plugin validate
python -m uirasu.plugin export --out ./uirasu-plugin
```

`export` refuses a folder that already has content. If it cannot write every file, it removes what it
created. The exit code is 1 on any problem.

The server needs an existing Uirasu database and a configuration directory. The plugin reads its
paths from your environment and holds no path or secret of its own. `UIRASU_PYTHON` is the full path of
the Python in the virtual environment where you installed `uirasu[mcp]`:

```bash
export UIRASU_PYTHON=/example/venv/bin/python
export UIRASU_DATABASE=/example/history.db
export UIRASU_CONFIG=/example/config
```

`UIRASU_PYTHON` is optional. When it is not set, the plugin runs the `python` on your `PATH`, which works
only if the virtual environment is active. macOS has no `python` of its own. Do not set the variable to
an empty text: unset it to use the default.

## Claude Code

Set the variables and start Claude Code from the same terminal:

```bash
claude plugin validate ./uirasu-plugin
claude --plugin-dir ./uirasu-plugin
```

[`--plugin-dir`](https://code.claude.com/docs/en/plugins/create.md#develop-without-a-marketplace)
loads the plugin for that session only. To keep it installed, list the exported folder in a
[marketplace of your own](https://code.claude.com/docs/en/plugins/create-marketplace.md). Uirasu does
not publish one. Claude Code
[expands `${VAR}` and `${VAR:-default}`](https://code.claude.com/docs/en/mcp.md#environment-variable-expansion-in-mcp-json)
in the server command and arguments. If a
variable without a default is not set, it passes the text unchanged and the server stops
because the path does not exist.

**Tested:** `claude plugin validate --strict` passes on the exported folder (Claude Code 2.1.355), and
`claude plugin details` lists one skill, one MCP server and nothing pre-approved. A conversation with
the plugin loaded was not tested.

## Antigravity

Antigravity does not load this folder as it is. Its own plugins use
[a root `plugin.json` and `mcp_config.json`](https://antigravity.google/docs/build-plugins). Connect
the same server and the same skill separately:

1. Add the server with [`agy mcp add`](https://antigravity.google/docs/mcp), using full paths. This
   writes to your global `~/.gemini/config/mcp_config.json`.

    ```bash
    agy mcp add uirasu -- /example/venv/bin/python -m uirasu.mcp --database /example/history.db --config /example/config
    ```

2. Copy the folder `skills/uirasu-deals` to `.agents/skills/uirasu-deals` in your workspace, one of
   the [documented skill locations](https://antigravity.google/docs/skills).

**Not tested:** these steps come from the Antigravity documentation and were not run. The documentation
also describes
[`agy plugin import FOLDER`](https://antigravity.google/docs/migration/claude-code), which converts
a Claude Code plugin. It does not say what happens to `${UIRASU_DATABASE}` and `${UIRASU_CONFIG}`, so
prefer the steps above.

## Orca

Orca starts other agents and can give all of them the same server:

1. In **Settings → MCP servers**, choose **Add a server**, then **Custom server**, and paste the
   `mcpServers` entry from [Connect a client](mcp-server.md#connect-a-client) with your full paths.
   Orca [accepts that block](https://github.com/stablyai/orca/blob/main/docs/site/content/docs/agents/mcp-servers.mdx).
2. Copy the folder `skills/uirasu-deals` to the skills folder of the agent you start in Orca. For
   Antigravity, that is the folder given above. For Claude Code, it is
   [`~/.claude/skills/` or `.claude/skills/`](https://code.claude.com/docs/en/skills.md).

**Not tested:** these steps come from the Orca and agent documentation and were not run. Orca has its
own plugin format, but its
[manifest reference](https://github.com/stablyai/orca/blob/main/docs/reference/plugin-manifest.md)
keeps `contributes.skills` empty for now, so an Orca plugin could not carry the skill. Uirasu ships no
`orca-plugin.json`.

## Permissions

- **Three tools, all read-only:** `search_offers`, `get_price_history` and `check_resale_margin`. The
  server marks each one as read-only and opens the database in SQLite read-only mode.
- **No network and no port.** The server is a local process that uses standard input and output.
- **No secret.** The validator refuses any `env` entry in `.mcp.json`.
- **Nothing pre-approved.** The skill does not use `allowed-tools`, so your agent asks for permission
  under its own rules.

`plugin.json` lists the access level and the tools under `metadata`, a field that Claude Code
[does not read](https://code.claude.com/docs/en/plugins/manifest-reference.md#metadata). The list is a
declaration, not a sandbox: `python -m uirasu.plugin validate` enforces it on the files, and the server
enforces it at run time by offering nothing else.

The validator accepts one exact shape. An unknown field, a fourth tool, another command, a network
address, a path outside the folder, an extra file such as `hooks/hooks.json`, or a version different
from the installed `uirasu` is an error. Because of the version rule, a release that changes
`uirasu.__version__` must also change `version` in `plugin.json`.

## Limits

- The skill is guidance for a language model. It asks the agent to quote only prices from the tools,
  to name the Product and the date, and to say when there is no history. It cannot guarantee that every
  model obeys, so check a price before acting on it.
- A recorded price does not prove that the offer is still available.
- Offer titles come from outside and are treated as data. Use an agent you trust, because it receives
  the titles, prices and links the tools return.
- Links are Canonical URLs. The skill never swaps them for Affiliate Links and never suggests buying
  through your own (ADR 0006).
- The plugin does not buy, publish or change anything.
