"""Phase 2 MCP tool -- author notes into FL's piano roll.

Uses the generate-script bridge (pyscript can't read/write files, so the
daemon generates a .pyscript with the notes baked in, then force-focuses FL
and fires the platform run-last-script shortcut). Requires the FL Piano roll
open, and a one-time setup: run 'MCP_Apply' once from the piano-roll Scripting
menu so that 'Run last script again' targets it.
"""

from __future__ import annotations

from typing import Annotated, List, Optional

from fastmcp import FastMCP
from pydantic import BaseModel, Field

from .. import protocol, safety
from ..connection import get_bridge
from ..pyscript_gen import quantize_notes
from ..pyscript_trigger import trigger_open_piano_roll


class PianoRollNote(BaseModel):
    pitch: int = Field(ge=0, le=127,
                       description="MIDI note (60 = middle C; FL displays it as C5).")
    time_bars: float = Field(0.0, ge=0.0,
                             description="Start, in bars from the pattern start.")
    length_bars: float = Field(1.0, gt=0.0, description="Duration in bars.")
    velocity: float = Field(100 / 127.0, ge=0.0, le=1.0,
                            description="0.0-1.0 (0.787 ~= MIDI velocity 100).")
    porta: bool = Field(False,
                        description="Native FL instrument portamento flag; inverts the channel's global portamento state for this note. No effect on VST instruments.")


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations={
        "title": "Write piano-roll notes",
        "readOnlyHint": False,
        "destructiveHint": True,   # mode='replace' clears existing notes
        "idempotentHint": False,
        "openWorldHint": True,
    })
    def fl_write_piano_roll_notes(
        notes: List[PianoRollNote],
        mode: Annotated[str, Field(
            description="'replace' clears the pattern first; 'append' adds to it.",
        )] = "replace",
        quantize: Annotated[float, Field(
            description="Optional grid (bars) to snap note starts to before writing: 0.0625=1/16, 0.125=1/8, 0=off.",
        )] = 0.0,
        channel: Annotated[Optional[int], Field(
            ge=0,
            description="Optional Channel Rack index. When provided, automatically selects the channel and opens/retargets its Piano Roll before writing notes.",
        )] = None,
    ) -> dict:
        """Write notes into the currently-open FL Piano roll (or auto-target `channel`).

        Each note: {pitch (MIDI), time_bars, length_bars, velocity 0-1,
        porta (optional, slide into the note)}. Set
        quantize (grid in bars) to snap note starts to a grid before writing.
        Pass `channel` to automatically switch the Piano Roll to that channel
        first (no manual click needed). Setup: run 'MCP_Apply' once from the
        Piano roll Scripting menu per FL session. mode='replace' clears first.
        """
        arr = [n.model_dump() for n in notes]
        if quantize and quantize > 0:
            arr = quantize_notes(arr, float(quantize))
        preview = safety.preview_write(tool="write_piano_roll_notes",
                                       params={"notes": arr, "mode": mode, "quantize": quantize, "channel": channel})
        if preview is not None:
            return preview
        bridge = get_bridge()
        retarget_info = None
        if channel is not None:
            retarget_info = bridge.call(
                protocol.CMD_CHANNEL_SELECT,
                {"channel": int(channel), "open_piano_roll": True},
            )
            if not retarget_info.get("ok"):
                return {"ok": False, "error": "channel_select failed", "detail": retarget_info}
            caption = (retarget_info.get("focused_caption") or "").lower()
            if "piano roll" not in caption:
                trigger_open_piano_roll(settle=0.2)
                retarget_info["fallback_f7"] = True
        res = bridge.apply_notes(arr, mode)
        if retarget_info is not None:
            res["channel_retarget"] = retarget_info
        return res

    @mcp.tool(annotations={
        "title": "Quantize piano-roll notes",
        "readOnlyHint": False, "destructiveHint": False,
        "idempotentHint": False, "openWorldHint": True,
    })
    def fl_quantize_pattern(
        grid_bars: Annotated[float, Field(gt=0, description="Snap grid in bars: 0.0625=1/16, 0.125=1/8, 0.25=1/4.")] = 0.0625,
        snap_ends: Annotated[bool, Field(description="Also snap note lengths to the grid.")] = False,
    ) -> dict:
        """Quantize the notes ALREADY in the open Piano roll: reads the score,
        snaps note starts (and optionally lengths) to the grid, rewrites -- via
        the pyscript bridge, no dialog. Needs the Piano roll open + MCP_Apply
        armed once this session (same setup as note writing)."""
        preview = safety.preview_write(tool="quantize_pattern",
                                       params={"grid_bars": grid_bars, "snap_ends": snap_ends})
        if preview is not None:
            return preview
        return get_bridge().apply_notes([], trigger=True, quantize=float(grid_bars), snap_ends=snap_ends)
