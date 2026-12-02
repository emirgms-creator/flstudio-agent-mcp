"""Phase 2: One-command beat workspace orchestrator (Trial-safe & API-driven).

- fl_list_beat_templates: inspect built-in genre workspace blueprints.
- fl_setup_beat_workspace: configure BPM, Mixer track names, colors, Drum/Melody
  bus routing, and Kick->808 silent sidechain in a single structured call.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from fastmcp import FastMCP
from pydantic import Field

from .. import protocol, safety
from ..connection import get_bridge
from ..music import beat_templates as bt
from ..music import flp_templates as flpt
from .color import parse_color


def register(mcp: FastMCP) -> None:
    _RO = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}
    _WR = {"readOnlyHint": False, "destructiveHint": False,
           "idempotentHint": False, "openWorldHint": True}

    @mcp.tool(annotations={"title": "List beat workspace templates", **_RO})
    def fl_list_beat_templates() -> dict:
        """List built-in genre beat workspace templates (trap, drill, boombap, lofi, afro)."""
        return {"ok": True, "templates": bt.list_templates()}

    @mcp.tool(annotations={"title": "Set up a complete genre beat workspace", **_WR})
    def fl_setup_beat_workspace(
        genre: Annotated[
            Literal["trap", "drill", "boombap", "lofi", "afro"],
            Field(description="Target beat genre template."),
        ] = "trap",
        bpm: Annotated[Optional[float], Field(ge=40.0, le=240.0, description="Optional BPM override (defaults to genre BPM).")] = None,
        route_buses: Annotated[bool, Field(description="Route drum tracks -> Drum Bus (10) and melody tracks -> Melody Bus (11).")] = True,
        setup_silent_sidechain: Annotated[bool, Field(description="Create 0% silent sidechain route from Kick (1) -> 808/Bass (5).")] = True,
    ) -> dict:
        """Configure BPM, Mixer track names & colors, Drum/Melody buses, and silent Kick->808 sidechain in one call.

        Works on both FL Studio Trial and Full editions without requiring a pre-saved .flp file.
        Honors global dry-run (`fl_set_dry_run`).
        """
        tpl = bt.get_template(genre)
        if not tpl:
            return {"ok": False, "error": f"Unknown genre template {genre!r}."}

        target_bpm = float(bpm) if bpm is not None else float(tpl["default_bpm"])
        preview = safety.preview_write(
            tool="setup_beat_workspace",
            params={
                "genre": genre,
                "bpm": target_bpm,
                "route_buses": route_buses,
                "setup_silent_sidechain": setup_silent_sidechain,
                "mixer_tracks": [m["track"] for m in tpl["mixer_layout"]],
            },
        )
        if preview is not None:
            return preview

        bridge = get_bridge()
        applied: dict = {
            "tempo": None,
            "tracks_configured": [],
            "bus_routes": [],
            "sidechain_route": None,
            "errors": [],
        }

        # 1. Set tempo
        try:
            applied["tempo"] = safety.safe_write(
                bridge,
                tool="set_tempo",
                scope="tempo",
                command=protocol.CMD_SET_TEMPO,
                params={"bpm": target_bpm},
                build_restore=lambda b: {"command": protocol.CMD_SET_TEMPO, "params": {"bpm": b["bpm"]}},
            )
        except Exception as exc:
            applied["errors"].append(f"tempo: {exc}")

        # 2. Rename & color Mixer tracks
        for item in tpl["mixer_layout"]:
            tr = int(item["track"])
            try:
                bridge.call(protocol.CMD_MIXER_SET_NAME, {"track": tr, "name": item["name"]})
                rgb = parse_color(item["color"])
                if rgb is not None:
                    cint = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
                    bridge.call(protocol.CMD_MIXER_SET_COLOR, {"track": tr, "color": cint})
                applied["tracks_configured"].append({"track": tr, "name": item["name"], "color": item["color"]})
            except Exception as exc:
                applied["errors"].append(f"track {tr}: {exc}")

        # 3. Bus routing (disconnect from Master -> route to Bus, ensure Bus -> Master)
        if route_buses:
            buses_seen: set[int] = set()
            for item in tpl["mixer_layout"]:
                tr = int(item["track"])
                bus = item.get("bus")
                if bus is None or bus == 0:
                    continue
                try:
                    bridge.call(protocol.CMD_MIXER_SET_ROUTE, {"src": tr, "dst": int(bus), "enabled": True})
                    bridge.call(protocol.CMD_MIXER_SET_ROUTE, {"src": tr, "dst": 0, "enabled": False})
                    applied["bus_routes"].append({"src": tr, "dst": int(bus)})
                    buses_seen.add(int(bus))
                except Exception as exc:
                    applied["errors"].append(f"route {tr}->{bus}: {exc}")
            for bus in sorted(buses_seen):
                try:
                    bridge.call(protocol.CMD_MIXER_SET_ROUTE, {"src": bus, "dst": 0, "enabled": True})
                except Exception as exc:
                    applied["errors"].append(f"bus {bus}->0: {exc}")

        # 4. Silent Kick -> 808 sidechain route (level=0.0)
        sc = tpl.get("sidechain")
        if setup_silent_sidechain and sc:
            try:
                applied["sidechain_route"] = bridge.call(
                    protocol.CMD_MIXER_SET_ROUTE,
                    {
                        "src": int(sc["source_track"]),
                        "dst": int(sc["target_track"]),
                        "enabled": True,
                        "level": 0.0,
                    },
                )
            except Exception as exc:
                applied["errors"].append(f"sidechain: {exc}")

        return {
            "ok": len(applied["errors"]) == 0,
            "genre": genre,
            "label": tpl["label"],
            "bpm": target_bpm,
            "suggested_scales": tpl["suggested_scales"],
            "starter_instruments": tpl["starter_instruments"],
            "starter_fx": tpl["starter_fx"],
            "applied": applied,
            "next_steps": [
                "Use fl_list_samples / fl_load_sample to load drums & 808 onto tracks 1-5.",
                "Use fl_add_stock_instrument to load melody synths onto tracks 6-8.",
                "Use fl_add_stock_effect to add starter_fx, then write patterns & arrange on Playlist.",
            ],
        }

    @mcp.tool(annotations={"title": "Generate a zero-drift grid-locked .flp arrangement template", **_WR})
    def fl_generate_flp_template(
        genre: Annotated[
            Literal["trap", "drill", "boombap", "lofi", "afro"],
            Field(description="Genre arrangement template to generate."),
        ] = "trap",
        bpm: Annotated[Optional[float], Field(ge=40.0, le=240.0, description="Optional BPM override.")] = None,
        output_path: Annotated[Optional[str], Field(description="Optional destination .flp file path (defaults to FL Studio's Templates/FLStudioMCP folder).")] = None,
        custom_clips: Annotated[Optional[list[dict[str, Any]]], Field(description="Optional custom Playlist clips list: [{pattern, track, start_bar, length_bars}].")] = None,
        custom_markers: Annotated[Optional[list[dict[str, Any]]], Field(description="Optional custom section markers list: [{bar, name}].")] = None,
        open_in_fl: Annotated[bool, Field(description="If True, immediately launch the generated .flp in FL Studio.")] = False,
    ) -> dict:
        """Generate a native FL Studio `.flp` project file with sub-tick exact Playlist clips, named Patterns, named Playlist Tracks, and section Markers — eliminating mouse-click Playlist alignment drift."""
        preview = safety.preview_write(
            tool="generate_flp_template",
            params={
                "genre": genre,
                "bpm": bpm,
                "output_path": output_path,
                "open_in_fl": open_in_fl,
            },
        )
        if preview is not None:
            return preview

        res = flpt.generate_genre_flp(
            genre,
            output_path=output_path,
            bpm=bpm,
            custom_clips=custom_clips,
            custom_markers=custom_markers,
        )
        if not res.get("ok"):
            return res

        if open_in_fl:
            res["launch"] = flpt.open_flp_in_fl_studio(res["output_path"])
        return res

    @mcp.tool(annotations={"title": "Install all 5 grid-locked genre .flp templates into FL Studio", **_WR})
    def fl_install_flp_templates(
        target_dir: Annotated[Optional[str], Field(description="Optional directory (defaults to Documents/Image-Line/FL Studio/Projects/Templates/FLStudioMCP).")] = None,
    ) -> dict:
        """Generate and install all 5 genre `.flp` templates (trap, drill, boombap, lofi, afro) with exact Playlist arrangements so they appear under FL Studio's File -> New from template -> FLStudioMCP."""
        preview = safety.preview_write(
            tool="install_flp_templates",
            params={"target_dir": target_dir},
        )
        if preview is not None:
            return preview
        return flpt.install_all_genre_templates(target_dir=target_dir)
