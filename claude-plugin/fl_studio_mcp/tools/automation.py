"""Phase 1 workflow automation + stock distortion & sidechain tools.

Bridges FL Studio's scripting API gaps using zero-coordinate keyboard shortcuts
paired with deterministic API readback verification:
  - fl_ui_state: read focused window caption + active channel/mixer selection
  - fl_open_channel_piano_roll: auto-select channel + retarget/open Piano Roll
  - fl_route_channel_to_mixer: select channel + mixer track + Ctrl+L + verify
  - fl_apply_distortion_intent: calibrated stock distortion (Fast Dist / Blood Overdrive / Soft Clipper)
  - fl_setup_sidechain: route src -> dst send + configure Fruity Limiter sidechain comp
  - fl_save_project: focus FL Studio and send Ctrl+S
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastmcp import FastMCP
from pydantic import Field

from .. import protocol, safety
from ..connection import fetch_all_pages, get_bridge
from ..pyscript_trigger import (
    ensure_dpi_aware,
    find_fl_hwnd,
    force_focus,
    paste_text,
    trigger_export_wav,
    trigger_hotkey,
    trigger_open_piano_roll,
    trigger_plugin_picker,
    trigger_route_channel_to_mixer,
    trigger_save_project,
    type_ascii,
)
from .mixing import _lerp, _named_params, _param_write, _plugin_name_at


def _fl_window_bounds() -> Optional[tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) for FL Studio's main window on Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    ensure_dpi_aware()
    hwnd = find_fl_hwnd()
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _file_is_unlocked(path: Path) -> bool:
    """Best-effort check that a rendered WAV is no longer exclusively locked."""
    try:
        with path.open("rb+") as fh:
            fh.seek(0)
        return True
    except OSError:
        return False


def _find_param(params: dict[str, dict], *needles: str) -> Optional[dict]:
    """Case-insensitive substring match against a plugin's named params."""
    lower_map = {k.lower(): v for k, v in params.items()}
    for needle in needles:
        n = needle.lower()
        if n in lower_map:
            return lower_map[n]
    for needle in needles:
        n = needle.lower()
        for k, v in lower_map.items():
            if n in k:
                return v
    return None


def register(mcp: FastMCP) -> None:
    _RO = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}
    _WR = {"readOnlyHint": False, "destructiveHint": False,
           "idempotentHint": False, "openWorldHint": True}

    @mcp.tool(annotations={"title": "Get active FL Studio UI state", **_RO})
    def fl_ui_state() -> dict:
        """Return the focused FL Studio form caption, selected channel, and selected mixer track."""
        return get_bridge().call(protocol.CMD_UI_STATE)

    @mcp.tool(annotations={"title": "Open Piano Roll for a channel", **_WR})
    def fl_open_channel_piano_roll(
        channel: Annotated[int, Field(ge=0, description="0-based Channel Rack index.")],
    ) -> dict:
        """Select a Channel Rack channel and open/retarget its Piano Roll automatically.

        Uses FL's controller API (`channels.selectOneChannel` + `ui.showWindow`)
        with a Windows `F7` fallback if the caption does not confirm the switch.
        """
        preview = safety.preview_write(
            tool="open_channel_piano_roll",
            params={"channel": channel},
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        res = bridge.call(
            protocol.CMD_CHANNEL_SELECT,
            {"channel": int(channel), "open_piano_roll": True},
        )
        if not res.get("ok"):
            return res
        caption = (res.get("focused_caption") or "").lower()
        fallback = None
        if "piano roll" not in caption:
            fallback = trigger_open_piano_roll(settle=0.2)
            time.sleep(0.15)
            ui_after = bridge.call(protocol.CMD_UI_STATE)
            res["focused_caption"] = (ui_after.get("focused_caption") or "")
        res["verified"] = bool(
            res.get("piano_roll_retargeted")
            and "piano roll" in (res.get("focused_caption") or "").lower()
        )
        if fallback is not None:
            res["fallback_f7"] = fallback
        return res

    @mcp.tool(annotations={"title": "Route Channel Rack channel to Mixer track", **_WR})
    def fl_route_channel_to_mixer(
        channel: Annotated[int, Field(ge=0, description="0-based Channel Rack index.")],
        track: Annotated[int, Field(ge=1, le=125, description="Target 1-based Mixer track.")],
    ) -> dict:
        """Route a Channel Rack channel to a specific Mixer track via Ctrl+L + API verification.

        Selects the channel, selects & focuses the target Mixer track, sends
        Ctrl+L (FL's built-in 'Route selected channels to this track' shortcut),
        and reads back `target_fx_track` to confirm the link landed.
        """
        preview = safety.preview_write(
            tool="route_channel_to_mixer",
            params={"channel": channel, "track": track},
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        before = bridge.call(protocol.CMD_CHANNEL_GET, {"index": int(channel)})
        sel_ch = bridge.call(
            protocol.CMD_CHANNEL_SELECT,
            {"channel": int(channel), "open_piano_roll": False},
        )
        if not sel_ch.get("ok"):
            return {"ok": False, "error": "channel_select failed", "detail": sel_ch}
        sel_tr = bridge.call(
            protocol.CMD_MIXER_SELECT_TRACK,
            {"track": int(track), "focus_mixer": True},
        )
        if not sel_tr.get("ok"):
            return {"ok": False, "error": "mixer_select_track failed", "detail": sel_tr}
        hotkey = trigger_route_channel_to_mixer(settle=0.25)
        time.sleep(0.2)
        after = bridge.call(protocol.CMD_CHANNEL_GET, {"index": int(channel)})
        landed = after.get("target_fx_track") == int(track)
        return {
            "ok": landed,
            "verified": landed,
            "channel": int(channel),
            "channel_name": after.get("name"),
            "before_track": before.get("target_fx_track"),
            "after_track": after.get("target_fx_track"),
            "target_track": int(track),
            "hotkey": hotkey,
            "hint": None if landed else "Ensure Mixer window is not blocked by a modal dialog and retry.",
        }

    @mcp.tool(annotations={"title": "Apply stock distortion intent (808 / bass / drums)", **_WR})
    def fl_apply_distortion_intent(
        track: Annotated[int, Field(ge=0, description="Mixer track index.")],
        slot: Annotated[int, Field(ge=0, le=9, description="0-based effect slot index.")],
        amount: Annotated[float, Field(ge=0.0, le=1.0, description="Distortion intensity 0.0..1.0.")] = 0.45,
        style: Annotated[
            Literal["warm", "punchy", "aggressive"],
            Field(description="Distortion character: 'warm' (subtle 808 harmonics), 'punchy', or 'aggressive'."),
        ] = "warm",
    ) -> dict:
        """Apply calibrated distortion to Fruity Fast Dist, Fruity Blood Overdrive, or Fruity Soft Clipper.

        Reversible as one rollback unit (`fl_rollback_last_change`).
        """
        preview = safety.preview_write(
            tool="apply_distortion_intent",
            params={"track": track, "slot": slot, "amount": amount, "style": style},
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        pname = _plugin_name_at(bridge, track, slot)
        if not pname:
            return {"ok": False, "error": f"No plugin loaded at mixer track {track} slot {slot}."}
        pl = pname.lower()
        params = _named_params(bridge, track, slot, max_index=64)
        writes = []

        if "fast dist" in pl:
            pre = _find_param(params, "pre", "preamp")
            thresh = _find_param(params, "threshold", "thres")
            mix = _find_param(params, "mix")
            post = _find_param(params, "post")
            kind = _find_param(params, "type")
            if pre:
                v = _lerp(0.38, 0.72 if style == "aggressive" else 0.58, amount)
                writes.append(_param_write(track, slot, pre["i"], v))
            if thresh:
                v = _lerp(0.75, 0.35 if style == "aggressive" else 0.52, amount)
                writes.append(_param_write(track, slot, thresh["i"], v))
            if mix:
                v = _lerp(0.25, 0.85 if style == "aggressive" else 0.55, amount)
                writes.append(_param_write(track, slot, mix["i"], v))
            if post:
                writes.append(_param_write(track, slot, post["i"], _lerp(0.75, 0.58, amount)))
            if kind:
                writes.append(_param_write(track, slot, kind["i"], 1.0 if style == "aggressive" else 0.0))
        elif "blood overdrive" in pl:
            preamp = _find_param(params, "preamp")
            color = _find_param(params, "color")
            preband = _find_param(params, "preband")
            postgain = _find_param(params, "postgain")
            if preamp:
                v = _lerp(0.18, 0.65 if style == "aggressive" else 0.42, amount)
                writes.append(_param_write(track, slot, preamp["i"], v))
            if color:
                writes.append(_param_write(track, slot, color["i"], 0.45 if style == "warm" else 0.65))
            if preband:
                writes.append(_param_write(track, slot, preband["i"], 0.2))
            if postgain:
                writes.append(_param_write(track, slot, postgain["i"], _lerp(0.78, 0.58, amount)))
        elif "soft clipper" in pl:
            thresh = _find_param(params, "threshold", "thres")
            post = _find_param(params, "post")
            if thresh:
                writes.append(_param_write(track, slot, thresh["i"], _lerp(0.8, 0.4, amount)))
            if post:
                writes.append(_param_write(track, slot, post["i"], _lerp(0.85, 0.72, amount)))
        else:
            return {
                "ok": False,
                "plugin": pname,
                "error": f"Unsupported distortion plugin {pname!r}. Load Fruity Fast Dist, Fruity Blood Overdrive, or Fruity Soft Clipper.",
            }

        if not writes:
            return {"ok": False, "plugin": pname, "error": "No matching distortion parameters found."}

        res = safety.safe_write_group(
            bridge,
            tool="apply_distortion_intent",
            scope=f"plugin_dist:{track}:{slot}",
            writes=writes,
            delay=safety.PLUGIN_SETTLE_SECONDS,
        )
        res["plugin"] = pname
        res["style"] = style
        res["amount"] = amount
        return res

    @mcp.tool(annotations={"title": "Set up Kick -> 808 sidechain routing & compression", **_WR})
    def fl_setup_sidechain(
        source_track: Annotated[int, Field(ge=1, description="Trigger mixer track (e.g. Kick = 1).")],
        target_track: Annotated[int, Field(ge=1, description="Ducked mixer track (e.g. 808 Bass = 5).")],
        amount: Annotated[float, Field(ge=0.0, le=1.0, description="Ducking strength 0.0..1.0.")] = 0.55,
        limiter_slot: Annotated[Optional[int], Field(ge=0, le=9, description="Optional Fruity Limiter slot on target_track; auto-detected if omitted.")] = None,
    ) -> dict:
        """Route `source_track` -> `target_track` at 0% send level (silent sidechain) and configure Fruity Limiter compression.

        Enables the mixer route from source -> target with level=0.0. If Fruity Limiter is loaded
        on `target_track`, configures its COMP threshold, ratio, attack, and release
        for tight low-end ducking (Kick -> 808).
        """
        preview = safety.preview_write(
            tool="setup_sidechain",
            params={
                "source_track": source_track,
                "target_track": target_track,
                "amount": amount,
                "limiter_slot": limiter_slot,
            },
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        route_res = safety.safe_write(
            bridge,
            tool="setup_sidechain_route",
            scope=f"route:{source_track}:{target_track}",
            command=protocol.CMD_MIXER_SET_ROUTE,
            params={"src": int(source_track), "dst": int(target_track), "enabled": True, "level": 0.0},
            verify=("enabled", True),
            build_restore=lambda b: {
                "command": protocol.CMD_MIXER_SET_ROUTE,
                "params": {"src": int(source_track), "dst": int(target_track), "enabled": b["enabled"]},
            },
        )

        # Auto-detect Fruity Limiter on target_track
        slot = limiter_slot
        if slot is None:
            listing = bridge.call(protocol.CMD_PLUGIN_LIST, {"track": int(target_track)})
            for s in listing.get("slots", []):
                if "limiter" in (s.get("name") or "").lower():
                    slot = int(s["slot"])
                    break

        if slot is None:
            return {
                "ok": True,
                "route": route_res,
                "limiter_configured": False,
                "hint": f"Silent sidechain route {source_track} -> {target_track} enabled. Load 'Fruity Limiter' on track {target_track}, then re-run fl_setup_sidechain.",
            }

        params = _named_params(bridge, int(target_track), slot, max_index=64)
        writes = []
        comp_sc = _find_param(params, "comp sidechain", "sidechain")
        comp_thr = _find_param(params, "comp threshold", "comp thres")
        comp_ratio = _find_param(params, "comp ratio")
        comp_att = _find_param(params, "comp attack")
        comp_rel = _find_param(params, "comp release")
        if comp_sc:
            # Sidechain index 1 typically maps to the first sidechain input
            writes.append(_param_write(int(target_track), slot, comp_sc["i"], 0.01))
        if comp_thr:
            writes.append(_param_write(int(target_track), slot, comp_thr["i"], _lerp(0.65, 0.30, amount)))
        if comp_ratio:
            writes.append(_param_write(int(target_track), slot, comp_ratio["i"], _lerp(0.62, 0.80, amount)))
        if comp_att:
            writes.append(_param_write(int(target_track), slot, comp_att["i"], 0.02))
        if comp_rel:
            writes.append(_param_write(int(target_track), slot, comp_rel["i"], _lerp(0.18, 0.10, amount)))

        lim_res = (
            safety.safe_write_group(
                bridge,
                tool="setup_sidechain_limiter",
                scope=f"plugin_sidechain:{target_track}:{slot}",
                writes=writes,
                delay=safety.PLUGIN_SETTLE_SECONDS,
            )
            if writes
            else None
        )
        silent_ok = (route_res.get("after") or {}).get("level") == 0.0 or (
            isinstance(route_res.get("result"), dict) and route_res["result"].get("level") == 0.0
        )
        return {
            "ok": True,
            "route": route_res,
            "silent_sidechain": silent_ok,
            "limiter_slot": slot,
            "limiter_configured": bool(writes),
            "limiter_result": lim_res,
            "note": None if silent_ok else "Verify send level from source -> target is 0% (silent sidechain) in FL Mixer.",
        }

    @mcp.tool(annotations={"title": "Save FL Studio project (Ctrl+S)", **_WR})
    def fl_save_project() -> dict:
        """Focus FL Studio and send Ctrl+S to save the current project."""
        preview = safety.preview_write(tool="save_project", params={})
        if preview is not None:
            return preview
        return trigger_save_project(settle=0.25)

    @mcp.tool(annotations={"title": "Switch FL Studio between PAT and SONG mode", **_WR})
    def fl_set_song_mode(
        song: Annotated[bool, Field(description="True = SONG (Playlist) mode, False = PAT (Pattern) mode.")] = True,
    ) -> dict:
        """Switch FL Studio's transport loop mode between PAT and SONG via FL API."""
        preview = safety.preview_write(tool="set_song_mode", params={"song": bool(song)})
        if preview is not None:
            return preview
        return get_bridge().call(protocol.CMD_SET_LOOP_MODE, {"song": bool(song)})

    @mcp.tool(annotations={"title": "Send keyboard shortcut to FL Studio", **_WR})
    def fl_send_keys(
        keys: Annotated[list[str], Field(min_length=1, description="Key combo like ['ctrl','4'], ['f5'], ['f9'], ['down'], ['enter'], ['esc'].")],
        focus_fl: Annotated[bool, Field(description="Focus FL Studio main window before sending.")] = True,
        settle: Annotated[float, Field(ge=0.0, le=2.0, description="Seconds to wait before sending keys.")] = 0.2,
    ) -> dict:
        """Send a layout-independent Windows virtual-key combination to FL Studio."""
        preview = safety.preview_write(
            tool="send_keys",
            params={"keys": keys, "focus_fl": focus_fl, "settle": settle},
        )
        if preview is not None:
            return preview
        return trigger_hotkey(keys, settle=settle, focus_fl=focus_fl)

    @mcp.tool(annotations={"title": "Click a coordinate inside FL Studio UI", **_WR})
    def fl_click_ui(
        x: Annotated[int, Field(ge=0, description="X coordinate in screen pixels (same space as fl_screenshot).")],
        y: Annotated[int, Field(ge=0, description="Y coordinate in screen pixels (same space as fl_screenshot).")],
        button: Annotated[Literal["left", "right"], Field(description="Mouse button: 'left' or 'right'.")] = "left",
        double: Annotated[bool, Field(description="True for double-click.")] = False,
        focus_fl: Annotated[bool, Field(description="Focus FL Studio main window first and require (x, y) inside FL bounds.")] = True,
    ) -> dict:
        """Click an exact (x, y) pixel inside FL Studio (use after fl_screenshot to target Mixer slots, menus, etc.)."""
        preview = safety.preview_write(
            tool="click_ui",
            params={"x": x, "y": y, "button": button, "double": double, "focus_fl": focus_fl},
        )
        if preview is not None:
            return preview
        if sys.platform != "win32":
            return {"ok": False, "error": "fl_click_ui is currently supported on Windows."}

        ensure_dpi_aware()
        if focus_fl:
            bounds = _fl_window_bounds()
            if bounds is None:
                return {"ok": False, "error": "FL Studio window not found; refusing to click."}
            left, top, right, bottom = bounds
            if not (left <= x < right and top <= y < bottom):
                return {
                    "ok": False,
                    "error": f"Click ({x}, {y}) is outside FL Studio window bounds ({left}, {top}, {right}, {bottom}).",
                }
            hwnd = find_fl_hwnd()
            if hwnd:
                force_focus(hwnd)
                time.sleep(0.15)
        import pyautogui
        if double:
            pyautogui.doubleClick(x, y, button=button)
        else:
            pyautogui.click(x, y, button=button)
        return {"ok": True, "x": int(x), "y": int(y), "button": button, "double": double}

    @mcp.tool(annotations={"title": "Type ASCII text into active FL Studio input/search box", **_WR})
    def fl_type_text(
        text: Annotated[str, Field(min_length=1, description="ASCII text to type (e.g. plugin name 'Fruity Parametric EQ 2').")],
        press_enter: Annotated[bool, Field(description="Press Enter after typing.")] = False,
    ) -> dict:
        """Type ASCII text into the currently focused FL Studio search/input field."""
        preview = safety.preview_write(
            tool="type_text",
            params={"text": text, "press_enter": press_enter},
        )
        if preview is not None:
            return preview
        res = type_ascii(text, interval=0.025)
        if press_enter:
            time.sleep(0.25)
            trigger_hotkey(["enter"], settle=0.05, focus_fl=False)
            res["pressed_enter"] = True
        return res

    @mcp.tool(annotations={"title": "Load a stock effect onto a Mixer track (F8 Plugin Picker)", **_WR})
    def fl_add_stock_effect(
        track: Annotated[int, Field(ge=0, le=125, description="Target Mixer track index (0 = Master).")],
        plugin_name: Annotated[str, Field(min_length=2, description="Plugin name to search in Plugin Picker, e.g. 'Fruity Parametric EQ 2', 'Fruity Fast Dist', 'Fruity Limiter', 'Fruity Reverb 2'.")],
    ) -> dict:
        """Load an effect plugin onto a Mixer track via Plugin Picker (F8) + API slot verification.

        Selects & focuses the Mixer track, opens FL Studio's Plugin Picker (F8),
        types `plugin_name`, presses Enter to load it into the first free slot,
        and verifies via `CMD_PLUGIN_LIST` that a new slot appeared.
        """
        preview = safety.preview_write(
            tool="add_stock_effect",
            params={"track": track, "plugin_name": plugin_name},
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        before = bridge.call(protocol.CMD_PLUGIN_LIST, {"track": int(track)})
        before_slots = {s["slot"]: s["name"] for s in before.get("slots", [])}

        sel = bridge.call(
            protocol.CMD_MIXER_SELECT_TRACK,
            {"track": int(track), "focus_mixer": True},
        )
        if not sel.get("ok"):
            return {"ok": False, "error": "mixer_select_track failed", "detail": sel}

        trigger_plugin_picker(settle=0.35)
        time.sleep(0.35)
        type_ascii(plugin_name, interval=0.025)
        time.sleep(0.45)
        trigger_hotkey(["enter"], settle=0.1, focus_fl=False)
        time.sleep(0.95)

        after = bridge.call(protocol.CMD_PLUGIN_LIST, {"track": int(track)})
        after_slots = {s["slot"]: s["name"] for s in after.get("slots", [])}
        added = [
            {"slot": slot, "name": name}
            for slot, name in sorted(after_slots.items())
            if slot not in before_slots
        ]
        if not added:
            # Dismiss picker if it stayed open
            trigger_hotkey(["esc"], settle=0.1, focus_fl=False)
            return {
                "ok": False,
                "verified": False,
                "track": int(track),
                "plugin_name": plugin_name,
                "slots_after": after.get("slots", []),
                "hint": "No new effect slot appeared. Ensure no modal dialog is open and the exact name exists in Plugin Picker (F8).",
            }
        req_low = plugin_name.lower()
        name_matched = any(req_low in (a["name"] or "").lower() for a in added)
        return {
            "ok": True,
            "verified": True,
            "name_matched": name_matched,
            "track": int(track),
            "requested": plugin_name,
            "added": added,
            "slots": after.get("slots", []),
            "warning": None if name_matched else f"Loaded {[a['name'] for a in added]} instead of matching {plugin_name!r}.",
        }

    @mcp.tool(annotations={"title": "Load a stock instrument into Channel Rack (F8 Plugin Picker)", **_WR})
    def fl_add_stock_instrument(
        plugin_name: Annotated[str, Field(min_length=2, description="Instrument name to search in Plugin Picker, e.g. 'FLEX', 'Sytrus', 'FL Keys', '3x Osc'.")],
        mixer_track: Annotated[Optional[int], Field(ge=1, le=125, description="Optional 1-based Mixer track to auto-route the new channel to via Ctrl+L.")] = None,
    ) -> dict:
        """Load a generator/instrument into the Channel Rack via Plugin Picker (F8) + API verification.

        Optionally routes the newly added channel directly to `mixer_track` via Ctrl+L.
        """
        preview = safety.preview_write(
            tool="add_stock_instrument",
            params={"plugin_name": plugin_name, "mixer_track": mixer_track},
        )
        if preview is not None:
            return preview
        bridge = get_bridge()
        before = fetch_all_pages(bridge, protocol.CMD_CHANNEL_LIST, "channels")
        before_channels = before.get("channels", [])
        before_count = len(before_channels)
        before_names = [c.get("name") for c in before_channels]

        trigger_plugin_picker(settle=0.35)
        time.sleep(0.35)
        type_ascii(plugin_name, interval=0.025)
        time.sleep(0.45)
        trigger_hotkey(["enter"], settle=0.1, focus_fl=False)
        time.sleep(1.2)

        after = fetch_all_pages(bridge, protocol.CMD_CHANNEL_LIST, "channels")
        channels_after = after.get("channels", [])
        if len(channels_after) <= before_count:
            trigger_hotkey(["esc"], settle=0.1, focus_fl=False)
            return {
                "ok": False,
                "verified": False,
                "requested": plugin_name,
                "channel_count": len(channels_after),
                "hint": "Channel count did not increase. Check that the plugin name matches FL's Plugin Picker (F8).",
            }

        # Prefer the currently selected channel if it's newly introduced; otherwise diff list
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
            # First index where name diverged, or the appended channel
            for i, ch in enumerate(channels_after):
                if i >= len(before_names) or ch.get("name") != before_names[i]:
                    new_channel = ch
                    break
        if new_channel is None:
            new_channel = channels_after[-1]

        new_idx = int(new_channel["i"])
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
            "requested": plugin_name,
            "channel": new_channel,
            "routing": routing_res,
        }

    @mcp.tool(annotations={"title": "Export project to WAV (Ctrl+R) and analyze mix", **_WR})
    def fl_export_wav(
        output_path: Annotated[str, Field(description="Absolute target .wav path, e.g. 'C:\\Users\\Bekir\\Desktop\\beat.wav'.")],
        timeout_seconds: Annotated[int, Field(ge=10, le=300, description="Max seconds to wait for render completion.")] = 120,
        analyze: Annotated[bool, Field(description="Run loudness, clipping, and spectral mix analysis on the rendered WAV.")] = True,
        song_mode: Annotated[bool, Field(description="Ensure FL Studio is in SONG (Playlist) mode before exporting. Default True.")] = True,
    ) -> dict:
        """Trigger FL Studio's Wave file export (Ctrl+R), save to `output_path`, and optionally analyze the mix."""
        preview = safety.preview_write(
            tool="export_wav",
            params={
                "output_path": output_path,
                "timeout_seconds": timeout_seconds,
                "analyze": analyze,
                "song_mode": song_mode,
            },
        )
        if preview is not None:
            return preview
        if sys.platform != "win32":
            return {"ok": False, "error": "fl_export_wav is currently supported on Windows."}

        out = Path(output_path).expanduser()
        if out.suffix.lower() != ".wav":
            out = out.with_suffix(".wav")
        out = out.resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            try:
                out.unlink()
            except OSError as exc:
                return {
                    "ok": False,
                    "path": str(out),
                    "error": f"Cannot overwrite existing WAV (file may be open in another app): {exc}",
                }

        mode_res = None
        if song_mode:
            try:
                mode_res = get_bridge().call(protocol.CMD_SET_LOOP_MODE, {"song": True})
            except Exception as exc:
                mode_res = {"ok": False, "error": str(exc)}

        trigger_export_wav(settle=0.35)
        time.sleep(0.8)
        paste_text(str(out), settle=0.2)
        time.sleep(0.25)
        trigger_hotkey(["enter"], settle=0.1, focus_fl=False)
        time.sleep(1.1)
        # Confirm FL Studio's Rendering dialog ("Start")
        trigger_hotkey(["enter"], settle=0.1, focus_fl=False)

        deadline = time.time() + int(timeout_seconds)
        last_size = -1
        stable_since = None
        while time.time() < deadline:
            if out.exists():
                try:
                    sz = out.stat().st_size
                except OSError:
                    sz = 0
                if sz > 44:
                    if sz == last_size and _file_is_unlocked(out):
                        if stable_since is None:
                            stable_since = time.time()
                        elif time.time() - stable_since >= 1.5:
                            break
                    else:
                        last_size = sz
                        stable_since = None
            time.sleep(0.4)

        if not out.exists() or out.stat().st_size <= 44:
            return {
                "ok": False,
                "path": str(out),
                "song_mode": mode_res,
                "error": "WAV file was not created before timeout. Check if FL's export dialog is waiting for confirmation.",
            }

        result: dict = {
            "ok": True,
            "path": str(out),
            "size_bytes": out.stat().st_size,
            "song_mode": mode_res,
        }
        if analyze:
            try:
                import numpy as np
                import soundfile as sf

                data, sr = sf.read(str(out), always_2d=True)
                mono = data.mean(axis=1)
                peak = float(np.max(np.abs(data)))
                rms = float(np.sqrt(np.mean(mono ** 2)))
                peak_db = round(20.0 * np.log10(max(peak, 1e-12)), 2)
                rms_db = round(20.0 * np.log10(max(rms, 1e-12)), 2)
                clipped_samples = int(np.sum(np.abs(data) >= 0.999))

                # 3-band spectral energy (Low <200Hz, Mid 200-4000Hz, High >4000Hz)
                spec = np.abs(np.fft.rfft(mono)) ** 2
                freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
                total_e = float(np.sum(spec)) + 1e-12
                low_pct = round(100.0 * float(np.sum(spec[freqs < 200.0])) / total_e, 1)
                mid_pct = round(100.0 * float(np.sum(spec[(freqs >= 200.0) & (freqs < 4000.0)])) / total_e, 1)
                high_pct = round(100.0 * float(np.sum(spec[freqs >= 4000.0])) / total_e, 1)

                notes = []
                if clipped_samples > 0 or peak_db >= -0.1:
                    notes.append(f"Clipping detected ({clipped_samples} samples, peak {peak_db} dBFS). Pull tracks down for -1 dB headroom.")
                elif peak_db < -6.0:
                    notes.append(f"Quiet master peak ({peak_db} dBFS). Plenty of headroom for mastering.")
                if low_pct > 75.0:
                    notes.append(f"Very heavy sub/low end ({low_pct}% <200Hz). Check Kick/808 clash and high-pass melody/pad.")
                if high_pct < 2.0:
                    notes.append(f"Dark top end ({high_pct}% >4kHz). Consider boosting HiHat/Pluck air.")
                if not notes:
                    notes.append("Healthy peak headroom and balanced 3-band spectral distribution.")

                result["analysis"] = {
                    "duration_sec": round(len(mono) / float(sr), 2),
                    "sample_rate": int(sr),
                    "peak_db": peak_db,
                    "rms_db": rms_db,
                    "crest_factor_db": round(peak_db - rms_db, 2),
                    "clipped_samples": clipped_samples,
                    "spectral_pct": {"low_lt_200hz": low_pct, "mid_200_4khz": mid_pct, "high_gt_4khz": high_pct},
                    "mix_notes": notes,
                }
            except Exception as e:
                result["analysis_error"] = f"{type(e).__name__}: {e}"
        return result
