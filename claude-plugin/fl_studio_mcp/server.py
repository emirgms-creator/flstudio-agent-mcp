"""FastMCP entry point for the FL Studio MCP server.

Run with::

    python -m fl_studio_mcp.server

or, after ``pip install -e .``, with::

    fl-studio-mcp

One-time setup, connection check and client entry::

    fl-studio-mcp setup
    fl-studio-mcp doctor
    fl-studio-mcp connect

To see what MIDI ports the host OS exposes::

    fl-studio-mcp --list-ports
"""

from __future__ import annotations

import logging
import os
import sys

from fastmcp import FastMCP

from . import __version__
from .connection import list_ports
from .protocol import port_from_fl_name, port_to_fl_name
from .tools import arrange as arrange_tools
from .tools import audio as audio_tools
from .tools import automation as automation_tools
from .tools import beat_builder as beat_builder_tools
from .tools import bulk as bulk_tools
from .tools import chains as chains_tools
from .tools import color as color_tools
from .tools import compose as compose_tools
from .tools import drums as drums_tools
from .tools import export as export_tools
from .tools import mix_doctor as mix_doctor_tools
from .tools import mixing as mixing_tools
from .tools import phase1 as phase1_tools
from .tools import pattern as pattern_tools
from .tools import pianoroll as pianoroll_tools
from .tools import plugin as plugin_tools
from .tools import preset as preset_tools
from .tools import presets as presets_tools
from .tools import probe as probe_tools
from .tools import resources as resource_defs
from .tools import routing as routing_tools
from .tools import steps as steps_tools
from .tools import transport as transport_tools
from .tools import undo as undo_tools
from .tools import visual as visual_tools


from .tools import capabilities as capabilities_tools
from .tools import consolidated as consolidated_tools
from .tools import loader as loader_tools
from .tools import playlist as playlist_tools
from .tools import playlist_arranger as playlist_arranger_tools
from .tools import samples as samples_tools
from .tools import vst as vst_tools

logger = logging.getLogger("fl_studio_mcp")


SERVER_INSTRUCTIONS = """\
FL Studio Agent MCP server -- autonomous FL Studio control & beat production.

CONNECTION
  Call fl_ping first. It returns a `status` code and a `next` step. If the
  status is not READY, tell the user that one step; do not retry other tools.
  One-time setup for the user is `fl-studio-mcp setup` in a terminal, then
  opening FL Studio. `fl-studio-mcp doctor` re-checks at any time.

TOOL MODES
  Default mode is COMPACT (22 domain-grouped tools covering all 121 actions)
  to save ~82% LLM context. Set FLSTUDIO_MCP_TOOL_MODE=full for all 121 tools.

NOTES & LIMITS
  - On Windows, stock instruments/effects (F8), samples (Browser), Ctrl+L
    mixer routing, calibrated Playlist clips, and WAV export + LUFS mastering
    analysis are automated with API verification.
  - Note writing requires 'MCP_Apply' armed once per FL session from the Piano
    Roll Scripting menu.
  - Patterns cannot be deleted via FL's API.
  - FL refuses writes while a modal dialog is open (error: FL_BUSY).
"""


def _register_all_tools(target) -> None:
    transport_tools.register(target)
    phase1_tools.register(target)      # project/mixer/channel read+write + safety
    pianoroll_tools.register(target)   # Phase 2: write notes into the piano roll
    plugin_tools.register(target)      # Phase 1B: plugin param read/write (name or index)
    mixing_tools.register(target)      # Slice B: high-level EQ mixing intents
    routing_tools.register(target)     # Routing/cleanup Slice 1: read-only
    bulk_tools.register(target)        # Bulk mute/solo: server-side group orchestration
    color_tools.register(target)       # Track/channel coloring: name/hex -> FL RGB, one rollback unit
    arrange_tools.register(target)     # Arrangement Slice 1: pattern create/clone + markers
    audio_tools.register(target)       # Integration 2/3: audio analysis (tempo/key)
    compose_tools.register(target)     # Raga/scale composer: write Claude notes via the bridge
    chains_tools.register(target)      # Genre chain setup: map recipes to existing plugins
    export_tools.register(target)      # MIDI export: arrangement spec -> type-1 .mid on disk
    presets_tools.register(target)     # Preset suggester: read preset names from disk
    mix_doctor_tools.register(target)  # Mix Doctor: diagnose whole mix + gated apply-fixes
    steps_tools.register(target)       # Step sequencer: read/write drum steps (safety layer)
    drums_tools.register(target)       # Drums to MIDI, optionally into the step sequencer
    pattern_tools.register(target)     # E-2: pattern list/select/rename/get_length
    preset_tools.register(target)      # E-5: plugin preset info/next/prev
    probe_tools.register(target)       # E-5: fl_api_probe (module name listing)
    undo_tools.register(target)        # E-5: fl_undo (outside the safety layer)
    capabilities_tools.register(target)
    loader_tools.register(target)
    playlist_tools.register(target)
    vst_tools.register(target)
    visual_tools.register(target)      # E-3: fl_screenshot (agent debugging)
    automation_tools.register(target)  # Phase 1+2: auto Piano Roll, Ctrl+L routing, stock loader, distortion, sidechain, WAV export + master analysis
    playlist_arranger_tools.register(target)  # Phase 3: calibrated Playlist clip arranger, delete, scroll + dry_run overlay
    samples_tools.register(target)     # v2.1 Phase 1: sample/drum-kit discovery, loader, and channel pitch
    beat_builder_tools.register(target)  # v2.1 Phase 2: genre beat workspace orchestrator


def build_server(mode: str | None = None) -> FastMCP:
    resolved = (mode or os.environ.get("FLSTUDIO_MCP_TOOL_MODE") or "full").strip().lower()
    mcp = FastMCP(
        name="fl-studio-mcp",
        version=__version__,
        instructions=SERVER_INSTRUCTIONS,
    )
    resource_defs.register(mcp)        # MCP resources: fl://status, fl://project, ...
    if resolved == "compact":
        collector = consolidated_tools.ToolCollector()
        _register_all_tools(collector)
        consolidated_tools.register_consolidated(mcp, collector.fns)
    else:
        _register_all_tools(mcp)
    return mcp


def _print_ports() -> int:
    ports = list_ports()
    expected_out = port_to_fl_name()
    expected_in = port_from_fl_name()
    print("Expected port names (override via FLSTUDIO_MCP_PORT_TO_FL / _FROM_FL):")
    print("  server output (commands -> FL):  %r" % expected_out)
    print("  server input  (responses <- FL): %r" % expected_in)
    print()
    print("MIDI output ports visible to this Python process:")
    for name in ports["outputs"]:
        marker = "  -> " if expected_out.lower() in name.lower() else "     "
        print(marker + repr(name))
    print()
    print("MIDI input ports visible to this Python process:")
    for name in ports["inputs"]:
        marker = "  <- " if expected_in.lower() in name.lower() else "     "
        print(marker + repr(name))
    return 0


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("FLSTUDIO_MCP_LOG", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if "--list-ports" in sys.argv:
        sys.exit(_print_ports())
    if "--version" in sys.argv:
        print(__version__)
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] in ("setup", "doctor", "connect"):
        from . import setup_cli
        sys.exit(setup_cli.run(sys.argv[1:]))

    mode = os.environ.get("FLSTUDIO_MCP_TOOL_MODE", "compact").strip().lower()
    logger.info(
        "fl-studio-mcp %s (mode=%s); ports: out=%r, in=%r",
        __version__, mode, port_to_fl_name(), port_from_fl_name(),
    )
    server = build_server(mode=mode)
    server.run()  # stdio transport by default


if __name__ == "__main__":
    main()
