# FL Studio Agent MCP (Claude plugin)

Control FL Studio from Claude. The plugin starts a local MCP server with 22 consolidated domain tools (covering 121 actions): autonomous beat production, sample & stock plugin loading, mixing, LUFS mastering analysis, piano roll notes, drum patterns, and playlist arrangement. Every change is logged and can be rolled back. It runs on your own computer and talks to FL Studio over virtual MIDI; it makes no calls to the internet.

## Requirements

- FL Studio 2025 or newer, with the one-time setup done (controller script and MIDI ports). Steps are in the project README: https://github.com/emirgms-creator/flstudio-agent-mcp#setup
- [uv](https://docs.astral.sh/uv/getting-started/installation/) installed. See uv's own install page for your system.
- Python 3.11 or 3.12 already installed. The server is launched with `--no-python-downloads`, so uv will not fetch Python for you, and the pinned MIDI package ships wheels for these versions only.
- macOS (Apple silicon or Intel) or Windows 64-bit. On macOS, UI automation and note writing need Accessibility + Screen Recording permission for the app that runs Claude.

## Install

In Claude Code:

```
/plugin marketplace add emirgms-creator/flstudio-agent-mcp
/plugin install flstudio-agent@flstudio-agent-mcp
```

Or in one line from your terminal:

```
claude plugin install flstudio-agent --marketplace emirgms-creator/flstudio-agent-mcp
```

## Use

Open FL Studio with a project, then ask Claude to call `fl_ping`. It reports what is missing, if anything.

More: https://github.com/emirgms-creator/flstudio-agent-mcp

License: MIT.
