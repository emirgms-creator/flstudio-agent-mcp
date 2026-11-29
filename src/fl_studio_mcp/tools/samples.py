"""Phase 1: Sample & drum-kit discovery, Windows sample loader, and channel pitch control.

- fl_list_samples: scan FL Studio stock Packs + optional user folders by drum role/query.
- fl_load_sample: load a WAV/MP3 sample into a new Channel Rack channel via FL Browser
  Smart Find + API channel-count verification, with optional rename, color, and Ctrl+L routing.
- fl_set_channel_pitch: tune a channel (e.g. 808 or one-shot) in semitones via FL API (reversible).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Annotated, Optional

from fastmcp import FastMCP
from pydantic import Field

from .. import protocol, safety
from ..connection import fetch_all_pages, get_bridge
from ..music import samples as sample_lib
from ..pyscript_trigger import trigger_hotkey, trigger_route_channel_to_mixer, type_ascii
from .color import parse_color


def register(mcp: FastMCP) -> None:
    _RO = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}
    _WR = {"readOnlyHint": False, "destructiveHint": False,
           "idempotentHint": False, "openWorldHint": True}

    @mcp.tool(annotations={"title": "List available drum & audio samples on disk", **_RO})
    def fl_list_samples(
        role: Annotated[Optional[str], Field(
            description="Optional role filter: 808, kick, snare, clap, closed_hat, open_hat, perc, cymbal, tom, fx, loop, one_shot."
        )] = None,
        query: Annotated[Optional[str], Field(
            description="Optional space-separated keywords to match against filename/folder, e.g. '808' or 'tight trap'."
        )] = None,
        limit: Annotated[int, Field(ge=1, le=200, description="Max samples to return.")] = 30,
        custom_dirs: Annotated[Optional[list[str]], Field(
            description="Optional list of custom sample folders to scan instead of default FL Packs."
        )] = None,
    ) -> dict:
        """Scan FL Studio's stock Packs and configured sample folders and return matching audio files by role."""
        res = sample_lib.search_samples(
            role=role,
            query=query,
            limit=limit,
            custom_dirs=custom_dirs,
        )
        return {"ok": bool(res.get("found")), **res}

    @mcp.tool(annotations={"title": "Load an audio sample into Channel Rack", **_WR})
    def fl_load_sample(
        sample_path: Annotated[str, Field(description="Path or exact stem name of a sample returned by fl_list_samples.")],
        mixer_track: Annotated[Optional[int], Field(ge=1, le=125, description="Optional 1-based Mixer track to auto-route via Ctrl+L.")] = None,
        name: Annotated[Optional[str], Field(description="Optional custom channel name after loading.")] = None,
        color: Annotated[Optional[str], Field(description="Optional channel color name (e.g. 'red', 'purple') or hex '#FF3366'.")] = None,
    ) -> dict:
        """Load a drum/one-shot sample into a new FL Studio Channel Rack channel via Browser Smart Find + API verification.

        Opens FL's Browser (`Alt+F8`), runs Smart Find (`Ctrl+F`) for the sample stem,
        opens it in a new channel, verifies via `CMD_CHANNEL_LIST`, and optionally
        renames, colors, and routes it to `mixer_track`.
        """
        preview = safety.preview_write(
            tool="load_sample",
            params={
                "sample_path": sample_path,
                "mixer_track": mixer_track,
                "name": name,
                "color": color,
            },
        )
        if preview is not None:
            return preview
        if sys.platform not in ("win32", "darwin"):
            return {"ok": False, "error": "fl_load_sample is supported on Windows and macOS."}

        p = Path(sample_path)
        stem = p.stem if p.suffix else sample_path.strip()
        if not stem:
            return {"ok": False, "error": "sample_path must not be empty."}

        bridge = get_bridge()
        before = fetch_all_pages(bridge, protocol.CMD_CHANNEL_LIST, "channels")
        before_channels = before.get("channels", [])
        before_count = len(before_channels)
        before_names = [c.get("name") for c in before_channels]

        # Focus FL Studio Browser (Alt/Option+F8), Smart Find (Ctrl/Cmd+F), type stem, open in new channel
        trigger_hotkey(["alt", "f8"], settle=0.25, focus_fl=True)
        time.sleep(0.25)
        trigger_hotkey(["ctrl", "f"], settle=0.15, focus_fl=False)
        time.sleep(0.2)
        type_ascii(stem, interval=0.02)
        time.sleep(0.35)
        trigger_hotkey(["enter"], settle=0.1, focus_fl=False)
        time.sleep(0.3)
        if sys.platform == "darwin":
            # On macOS FL Browser, Shift+Enter / Enter opens the highlighted sample
            trigger_hotkey(["shift", "enter"], settle=0.1, focus_fl=False)
        else:
            trigger_hotkey(["apps"], settle=0.1, focus_fl=False)
            time.sleep(0.2)
            trigger_hotkey(["o"], settle=0.1, focus_fl=False)
        time.sleep(0.75)

        after = fetch_all_pages(bridge, protocol.CMD_CHANNEL_LIST, "channels")
        channels_after = after.get("channels", [])
        if len(channels_after) <= before_count:
            trigger_hotkey(["esc"], settle=0.1, focus_fl=False)
            return {
                "ok": False,
                "verified": False,
                "requested": stem,
                "channel_count": len(channels_after),
                "hint": "Channel count did not increase. Ensure FL Browser is visible (not hidden/locked) and the folder containing this sample is indexed in FL Browser.",
            }

        ui_info = bridge.call(protocol.CMD_UI_STATE)
        sel_idx = ui_info.get("selected_channel")
        new_channel = None
        if isinstance(sel_idx, int):
            matched = next((c for c in channels_after if int(c["i"]) == sel_idx), None)
            if matched and (
                sel_idx >= before_count
                or (sel_idx < len(before_names) and matched.get("name") != before_names[sel_idx])
            ):
                new_channel = matched
        if new_channel is None:
            for i, ch in enumerate(channels_after):
                if i >= len(before_names) or ch.get("name") != before_names[i]:
                    new_channel = ch
                    break
        if new_channel is None:
            new_channel = channels_after[-1]

        new_idx = int(new_channel["i"])
        if name:
            bridge.call(protocol.CMD_CHANNEL_SET_NAME, {"channel": new_idx, "name": name})
            new_channel["name"] = name
        if color:
            rgb = parse_color(color)
            if rgb is not None:
                cint = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
                bridge.call(protocol.CMD_CHANNEL_SET_COLOR, {"channel": new_idx, "color": cint})

        routing_res = None
        if mixer_track is not None:
            bridge.call(protocol.CMD_CHANNEL_SELECT, {"channel": new_idx, "open_piano_roll": False})
            bridge.call(protocol.CMD_MIXER_SELECT_TRACK, {"track": int(mixer_track), "focus_mixer": True})
            trigger_route_channel_to_mixer(settle=0.25)
            time.sleep(0.2)
            ch_after = bridge.call(protocol.CMD_CHANNEL_GET, {"index": new_idx})
            routing_res = {
                "verified": ch_after.get("target_fx_track") == int(mixer_track),
                "target_fx_track": ch_after.get("target_fx_track"),
            }

        return {
            "ok": True,
            "verified": True,
            "requested": stem,
            "channel": new_channel,
            "routing": routing_res,
        }

    @mcp.tool(annotations={"title": "Tune channel pitch in semitones (reversible)", **_WR})
    def fl_set_channel_pitch(
        channel: Annotated[int, Field(ge=0, description="0-based Channel Rack index.")],
        semitones: Annotated[float, Field(ge=-12.0, le=12.0, description="Target pitch offset in semitones (clamped to channel's FL pitch range, default +-2 st).")],
    ) -> dict:
        """Set a channel's pitch offset in semitones via FL API (snapshot -> write -> readback -> rollback)."""
        bridge = get_bridge()
        return safety.safe_write(
            bridge,
            tool="channel_set_pitch",
            scope=f"channel_pitch:{int(channel)}",
            command=protocol.CMD_CHANNEL_SET_PITCH,
            params={"channel": int(channel), "semitones": float(semitones)},
            build_restore=lambda b: {
                "command": protocol.CMD_CHANNEL_SET_PITCH,
                "params": {"channel": int(channel), "value": b["pitch_norm"]},
            },
        )
