"""Phase 3: Hybrid Playlist clip arranger (calibrated grid + pattern placement).

FL Studio's MIDI scripting API cannot place pattern clips on the Playlist.
This module bridges that gap with:
  1. Persistent grid calibration (`~/.flstudio-mcp/playlist_grid.json`) storing
     Bar 1 / Track 1 origin and pixel spacing (`px_per_bar`, `px_per_track`),
     relative to FL Studio's main window so moving the window still works.
  2. Visual `dry_run` preview mode that draws crosshair markers on a fresh FL
     screenshot so the agent can verify alignment BEFORE clicking.
  3. `fl_place_playlist_clip` and `fl_build_arrangement` to select patterns via
     API, focus Playlist + Draw tool (`P`), and place clips cleanly.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Annotated, List, Optional

from fastmcp import FastMCP
from pydantic import BaseModel, Field

from .. import protocol, safety
from ..connection import get_bridge
from ..pyscript_trigger import (
    ensure_dpi_aware,
    find_fl_hwnd,
    focus_fl_window,
    mouse_click,
    mouse_scroll,
    trigger_hotkey,
)

_CAL_PATH = Path.home() / ".flstudio-mcp" / "playlist_grid.json"
_PREVIEW_PATH = Path.home() / ".flstudio-mcp" / "shots" / "playlist_preview.png"


def _fl_window_rect() -> Optional[dict]:
    """Return FL Studio main window {left, top, width, height} on Windows or macOS."""
    if sys.platform == "darwin":
        from .visual import _mac_fl_window

        win = _mac_fl_window()
        if not win:
            return None
        return {
            "left": int(win["x"]),
            "top": int(win["y"]),
            "width": int(win["w"]),
            "height": int(win["h"]),
            "id": win.get("id"),
        }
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
    return {
        "left": int(rect.left),
        "top": int(rect.top),
        "width": int(rect.right - rect.left),
        "height": int(rect.bottom - rect.top),
    }


def _out_of_bounds_points(points: list[dict], win_rect: Optional[dict]) -> list[dict]:
    """Return any target points that fall outside FL Studio's visible window bounds."""
    if not win_rect:
        return []
    left = win_rect["left"]
    top = win_rect["top"]
    right = left + win_rect["width"]
    bottom = top + win_rect["height"]
    return [
        pt for pt in points
        if not (left <= pt["x"] < right and top <= pt["y"] < bottom)
    ]


def _load_calibration() -> Optional[dict]:
    if not _CAL_PATH.is_file():
        return None
    try:
        return json.loads(_CAL_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _save_calibration(data: dict) -> None:
    _CAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CAL_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _cell_screen_xy(
    cal: dict,
    bar: float,
    track: int,
    win_rect: Optional[dict],
    scroll_offset_bars: Optional[float] = None,
) -> tuple[int, int]:
    """Compute absolute screen (x, y) for a 1-based (bar, track) cell."""
    ox = float(cal["origin_x"])
    oy = float(cal["origin_y"])
    if cal.get("window_relative", True) and win_rect:
        ox += float(win_rect["left"])
        oy += float(win_rect["top"])
    px_bar = float(cal["px_per_bar"])
    px_tr = float(cal["px_per_track"])
    offset = float(cal.get("scroll_offset_bars", 0.0)) if scroll_offset_bars is None else float(scroll_offset_bars)
    x = int(round(ox + (float(bar) - 1.0 - offset) * px_bar + px_bar * 0.25))
    y = int(round(oy + (int(track) - 1) * px_tr + px_tr * 0.50))
    return x, y


def _render_preview_overlay(points: list[dict], win_rect: Optional[dict]) -> Optional[str]:
    """Take a screenshot of FL Studio and draw red crosshairs on target points."""
    try:
        from PIL import Image, ImageDraw

        _PREVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            from .visual import _capture_screencapture

            wid = win_rect.get("id") if win_rect else None
            region = (
                [win_rect["left"], win_rect["top"], win_rect["width"], win_rect["height"]]
                if (win_rect and wid is None)
                else None
            )
            _capture_screencapture(_PREVIEW_PATH, region, window_id=wid)
            img = Image.open(_PREVIEW_PATH)
            off_x = win_rect["left"] if win_rect else 0
            off_y = win_rect["top"] if win_rect else 0
            scale_x = (img.width / float(win_rect["width"])) if (win_rect and win_rect["width"] > 0) else 1.0
            scale_y = (img.height / float(win_rect["height"])) if (win_rect and win_rect["height"] > 0) else 1.0
        else:
            import pyautogui

            if win_rect:
                region = (win_rect["left"], win_rect["top"], win_rect["width"], win_rect["height"])
                img = pyautogui.screenshot(region=region)
                off_x, off_y = win_rect["left"], win_rect["top"]
            else:
                img = pyautogui.screenshot()
                off_x, off_y = 0, 0
            scale_x = scale_y = 1.0
        draw = ImageDraw.Draw(img)
        for pt in points:
            rx = int(round((pt["x"] - off_x) * scale_x))
            ry = int(round((pt["y"] - off_y) * scale_y))
            r = 8
            draw.ellipse((rx - r, ry - r, rx + r, ry + r), outline=(255, 50, 50), width=3)
            draw.line((rx - 12, ry, rx + 12, ry), fill=(255, 50, 50), width=2)
            draw.line((rx, ry - 12, rx, ry + 12), fill=(255, 50, 50), width=2)
        img.save(_PREVIEW_PATH, format="PNG")
        return str(_PREVIEW_PATH)
    except Exception:
        return None


class PlaylistClipSpec(BaseModel):
    pattern: int = Field(ge=1, description="1-based pattern index to place.")
    track: int = Field(ge=1, le=500, description="1-based Playlist track row.")
    start_bar: float = Field(ge=1.0, description="1-based starting bar number.")
    repeat_count: int = Field(default=1, ge=1, le=64, description="How many consecutive clips to place.")
    pattern_bars: float = Field(default=4.0, gt=0.0, description="Length of one clip in bars (default 4).")


def register(mcp: FastMCP) -> None:
    _RO = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}
    _WR = {"readOnlyHint": False, "destructiveHint": False,
           "idempotentHint": False, "openWorldHint": True}

    @mcp.tool(annotations={"title": "Get Playlist grid calibration & FL window bounds", **_RO})
    def fl_playlist_get_calibration() -> dict:
        """Read saved Playlist grid calibration and current FL Studio window rectangle."""
        return {
            "ok": True,
            "calibration": _load_calibration(),
            "calibration_file": str(_CAL_PATH),
            "fl_window": _fl_window_rect(),
        }

    @mcp.tool(annotations={"title": "Calibrate Playlist grid coordinates for clip placement", **_WR})
    def fl_playlist_calibrate_grid(
        origin_x: Annotated[float, Field(description="X pixel of Bar 1 left edge (relative to FL window if window_relative=True).")],
        origin_y: Annotated[float, Field(description="Y pixel of Track 1 top edge (relative to FL window if window_relative=True).")],
        px_per_bar: Annotated[float, Field(gt=1.0, description="Horizontal pixels per 1 bar at current Playlist zoom.")],
        px_per_track: Annotated[float, Field(gt=4.0, description="Vertical pixels per 1 Playlist track row.")],
        window_relative: Annotated[bool, Field(description="True = coordinates relative to FL Studio window top-left (recommended).")] = True,
        render_preview: Annotated[bool, Field(description="Draw a calibration verification preview PNG for Bars 1, 5, 9 on Tracks 1-3.")] = True,
    ) -> dict:
        """Save Playlist grid pixel geometry so `fl_place_playlist_clip` and `fl_build_arrangement` can click exact bars/tracks."""
        win_rect = _fl_window_rect()
        cal = {
            "origin_x": float(origin_x),
            "origin_y": float(origin_y),
            "px_per_bar": float(px_per_bar),
            "px_per_track": float(px_per_track),
            "window_relative": bool(window_relative),
            "calibrated_window": win_rect,
        }
        _save_calibration(cal)
        preview_path = None
        if render_preview:
            pts = []
            for tr in (1, 2, 3):
                for bar in (1, 5, 9):
                    x, y = _cell_screen_xy(cal, bar, tr, win_rect)
                    pts.append({"bar": bar, "track": tr, "x": x, "y": y})
            preview_path = _render_preview_overlay(pts, win_rect)
        return {
            "ok": True,
            "calibration": cal,
            "preview_image": preview_path,
            "note": "Inspect preview_image to confirm red crosshairs sit inside Bars 1, 5, 9 on Tracks 1-3.",
        }

    @mcp.tool(annotations={"title": "Place pattern clip(s) on the Playlist", **_WR})
    def fl_place_playlist_clip(
        pattern: Annotated[int, Field(ge=1, description="1-based pattern index.")],
        track: Annotated[int, Field(ge=1, le=500, description="1-based Playlist track row.")],
        start_bar: Annotated[float, Field(ge=1.0, description="1-based start bar.")],
        repeat_count: Annotated[int, Field(ge=1, le=64, description="Number of consecutive clips to place.")] = 1,
        pattern_bars: Annotated[float, Field(gt=0.0, description="Bar length per clip (default 4).")] = 4.0,
        dry_run: Annotated[bool, Field(description="If True, do not click; only return target (x, y) points and a preview PNG.")] = False,
    ) -> dict:
        """Select a pattern, focus Playlist Draw tool (P), and place clip(s) at calibrated (bar, track) cells."""
        cal = _load_calibration()
        if not cal:
            return {
                "ok": False,
                "error": "Playlist grid is not calibrated yet. Take a screenshot with fl_screenshot and call fl_playlist_calibrate_grid first.",
            }
        win_rect = _fl_window_rect()
        targets = []
        for k in range(int(repeat_count)):
            bar = float(start_bar) + k * float(pattern_bars)
            x, y = _cell_screen_xy(cal, bar, int(track), win_rect)
            targets.append({"pattern": int(pattern), "track": int(track), "bar": bar, "x": x, "y": y})

        if dry_run or safety.is_dry_run():
            preview_path = _render_preview_overlay(targets, win_rect) if dry_run else None
            return {"ok": True, "dry_run": True, "targets": targets, "preview_image": preview_path}

        if sys.platform not in ("win32", "darwin"):
            return {"ok": False, "error": "Playlist clip placement is supported on Windows and macOS."}

        oob = _out_of_bounds_points(targets, win_rect)
        if oob:
            return {
                "ok": False,
                "error": "One or more target clips fall outside the visible FL Studio window; zoom out or recalibrate Playlist before placing.",
                "out_of_bounds": oob,
                "fl_window": win_rect,
            }

        bridge = get_bridge()
        pat_res = bridge.call(protocol.CMD_PATTERN_SELECT, {"index": int(pattern)})
        if not pat_res.get("ok"):
            return {"ok": False, "error": "pattern_select failed", "detail": pat_res}

        bridge.call(protocol.CMD_FOCUS_PLAYLIST)
        focus_fl_window()
        time.sleep(0.2)
        trigger_hotkey(["p"], settle=0.1, focus_fl=False)  # Draw tool
        time.sleep(0.1)

        for pt in targets:
            mouse_click(pt["x"], pt["y"])
            time.sleep(0.28)

        return {
            "ok": True,
            "placed": len(targets),
            "pattern": int(pattern),
            "targets": targets,
        }

    @mcp.tool(annotations={"title": "Build a multi-clip Playlist arrangement", **_WR})
    def fl_build_arrangement(
        clips: Annotated[List[PlaylistClipSpec], Field(min_length=1, description="Ordered list of clip placements.")],
        dry_run: Annotated[bool, Field(description="If True, render a visual crosshair preview without clicking.")] = False,
    ) -> dict:
        """Place an entire multi-section song arrangement onto the Playlist using calibrated grid coordinates."""
        cal = _load_calibration()
        if not cal:
            return {
                "ok": False,
                "error": "Playlist grid is not calibrated yet. Call fl_playlist_calibrate_grid first.",
            }
        win_rect = _fl_window_rect()
        all_targets = []
        for spec in clips:
            for k in range(spec.repeat_count):
                bar = float(spec.start_bar) + k * float(spec.pattern_bars)
                x, y = _cell_screen_xy(cal, bar, spec.track, win_rect)
                all_targets.append({
                    "pattern": spec.pattern,
                    "track": spec.track,
                    "bar": bar,
                    "x": x,
                    "y": y,
                })

        if dry_run or safety.is_dry_run():
            preview_path = _render_preview_overlay(all_targets, win_rect) if dry_run else None
            return {
                "ok": True,
                "dry_run": True,
                "total_clips": len(all_targets),
                "targets": all_targets,
                "preview_image": preview_path,
            }

        if sys.platform not in ("win32", "darwin"):
            return {"ok": False, "error": "Playlist arrangement builder is supported on Windows and macOS."}

        oob = _out_of_bounds_points(all_targets, win_rect)
        if oob:
            return {
                "ok": False,
                "error": "One or more arrangement clips fall outside the visible FL Studio window; zoom out or recalibrate Playlist before building.",
                "out_of_bounds": oob,
                "fl_window": win_rect,
            }

        bridge = get_bridge()
        bridge.call(protocol.CMD_FOCUS_PLAYLIST)
        focus_fl_window()
        time.sleep(0.2)
        trigger_hotkey(["p"], settle=0.1, focus_fl=False)  # Draw tool
        time.sleep(0.1)

        current_pattern = None
        for pt in all_targets:
            if pt["pattern"] != current_pattern:
                pat_res = bridge.call(protocol.CMD_PATTERN_SELECT, {"index": pt["pattern"]})
                if not pat_res.get("ok"):
                    return {"ok": False, "error": "pattern_select failed", "detail": pat_res, "placed_before_error": pt}
                current_pattern = pt["pattern"]
                time.sleep(0.08)
            mouse_click(pt["x"], pt["y"])
            time.sleep(0.28)

        return {
            "ok": True,
            "total_clips": len(all_targets),
            "targets": all_targets,
        }

    @mcp.tool(annotations={"title": "Delete a Playlist clip at a calibrated cell", **_WR})
    def fl_playlist_delete_clip(
        track: Annotated[int, Field(ge=1, le=500, description="1-based Playlist track row.")],
        bar: Annotated[float, Field(ge=1.0, description="1-based bar position inside the clip to delete.")],
        dry_run: Annotated[bool, Field(description="If True, render a visual crosshair preview without clicking.")] = False,
    ) -> dict:
        """Right-click a calibrated (bar, track) cell in FL Studio's Playlist Draw tool (P) to delete a clip."""
        cal = _load_calibration()
        if not cal:
            return {
                "ok": False,
                "error": "Playlist grid is not calibrated yet. Call fl_playlist_calibrate_grid first.",
            }
        win_rect = _fl_window_rect()
        x, y = _cell_screen_xy(cal, float(bar), int(track), win_rect)
        target = [{"track": int(track), "bar": float(bar), "x": x, "y": y}]

        if dry_run or safety.is_dry_run():
            preview_path = _render_preview_overlay(target, win_rect) if dry_run else None
            return {"ok": True, "dry_run": True, "target": target[0], "preview_image": preview_path}

        if sys.platform not in ("win32", "darwin"):
            return {"ok": False, "error": "Playlist clip deletion is supported on Windows and macOS."}

        oob = _out_of_bounds_points(target, win_rect)
        if oob:
            return {
                "ok": False,
                "error": "Target clip falls outside the visible FL Studio window; scroll or recalibrate Playlist first.",
                "out_of_bounds": oob,
                "fl_window": win_rect,
            }

        bridge = get_bridge()
        bridge.call(protocol.CMD_FOCUS_PLAYLIST)
        focus_fl_window()
        time.sleep(0.2)
        trigger_hotkey(["p"], settle=0.1, focus_fl=False)
        time.sleep(0.1)
        mouse_click(x, y, button="right")
        time.sleep(0.2)
        return {"ok": True, "deleted_at": target[0]}

    @mcp.tool(annotations={"title": "Set or scroll Playlist horizontal bar offset", **_WR})
    def fl_playlist_scroll(
        offset_bars: Annotated[float, Field(ge=0.0, le=512.0, description="New horizontal scroll offset in bars (0.0 = Bar 1 at origin_x).")],
        send_wheel_notches: Annotated[int, Field(ge=-200, le=200, description="Optional Shift+MouseWheel notches to physically scroll Playlist right (negative) or left (positive). 0 = update calibration offset only.")] = 0,
        dry_run: Annotated[bool, Field(description="Preview without modifying calibration or scrolling.")] = False,
    ) -> dict:
        """Update the Playlist calibration's horizontal bar offset (and optionally scroll FL Playlist) for 64-128+ bar songs."""
        cal = _load_calibration()
        if not cal:
            return {
                "ok": False,
                "error": "Playlist grid is not calibrated yet. Call fl_playlist_calibrate_grid first.",
            }
        prev_offset = float(cal.get("scroll_offset_bars", 0.0))
        if dry_run or safety.is_dry_run():
            return {
                "ok": True,
                "dry_run": True,
                "previous_offset_bars": prev_offset,
                "new_offset_bars": float(offset_bars),
                "send_wheel_notches": int(send_wheel_notches),
            }

        if send_wheel_notches != 0:
            if sys.platform not in ("win32", "darwin"):
                return {"ok": False, "error": "Physical Playlist scrolling is supported on Windows and macOS."}
            win_rect = _fl_window_rect()
            cx, cy = _cell_screen_xy(cal, prev_offset + 2.0, 1, win_rect, scroll_offset_bars=prev_offset)
            oob = _out_of_bounds_points([{"x": cx, "y": cy}], win_rect)
            if oob:
                return {"ok": False, "error": "Playlist viewport center is outside FL window bounds.", "fl_window": win_rect}

            bridge = get_bridge()
            bridge.call(protocol.CMD_FOCUS_PLAYLIST)
            focus_fl_window()
            time.sleep(0.15)
            mouse_scroll(cx, cy, int(send_wheel_notches), shift=True)
            time.sleep(0.15)

        cal["scroll_offset_bars"] = float(offset_bars)
        _save_calibration(cal)
        return {
            "ok": True,
            "previous_offset_bars": prev_offset,
            "scroll_offset_bars": float(offset_bars),
            "sent_wheel_notches": int(send_wheel_notches),
        }
