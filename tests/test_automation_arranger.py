"""Regression tests for automation, playlist arranger, pianoroll, and chains fixes."""
from __future__ import annotations

import json
import sys

import pytest
from fastmcp import Client

from fl_studio_mcp import connection, safety
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools import automation, playlist_arranger


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", [
    ("fl_open_channel_piano_roll", {"channel": 0}),
    ("fl_route_channel_to_mixer", {"channel": 0, "track": 1}),
    ("fl_apply_distortion_intent", {"track": 1, "slot": 0, "amount": 0.5, "style": "warm"}),
    ("fl_setup_sidechain", {"source_track": 1, "target_track": 5, "amount": 0.6}),
    ("fl_save_project", {}),
    ("fl_set_song_mode", {"song": True}),
    ("fl_send_keys", {"keys": ["f5"]}),
    ("fl_click_ui", {"x": 100, "y": 100}),
    ("fl_type_text", {"text": "FLEX"}),
    ("fl_add_stock_effect", {"track": 1, "plugin_name": "Fruity Limiter"}),
    ("fl_add_stock_instrument", {"plugin_name": "FLEX"}),
    ("fl_export_wav", {"output_path": "out.wav"}),
])
async def test_automation_tools_respect_dry_run(monkeypatch, name, args):
    class NoDaw:
        def call(self, *_):
            pytest.fail("Dry-run must not dispatch to the DAW")

    monkeypatch.setattr(connection, "_bridge", NoDaw())
    safety.set_dry_run(True)
    try:
        async with Client(build_server()) as client:
            result = await client.call_tool(name, args)
        assert result.data["dry_run"] is True
    finally:
        safety.set_dry_run(False)


@pytest.mark.asyncio
async def test_distortion_intent_uses_safe_write_group_and_rolls_back(monkeypatch, tmp_path):
    class FakeBridge:
        def __init__(self):
            self.params = {
                0: {"i": 0, "name": "Pre", "v": 0.2},
                1: {"i": 1, "name": "Threshold", "v": 0.8},
                2: {"i": 2, "name": "Mix", "v": 0.5},
                3: {"i": 3, "name": "Post", "v": 0.7},
                4: {"i": 4, "name": "Type", "v": 0.0},
            }

        def call(self, command, params=None):
            params = params or {}
            if command == "get_project_state":
                return {"project_token": "tok-dist", "project_loading": False}
            if command == "plugin_list":
                return {"slots": [{"slot": 0, "name": "Fruity Fast Dist"}]}
            if command == "plugin_get_params":
                return {"plugin": "Fruity Fast Dist", "params": list(self.params.values()), "next_start": None}
            if command == "plugin_get_param":
                idx = params["param"]
                return {"param": idx, "v": self.params[idx]["v"], "name": self.params[idx]["name"]}
            if command == "plugin_set_param":
                idx = params["param"]
                self.params[idx]["v"] = params["value"]
                return {"param": idx, "v": params["value"]}
            raise AssertionError(f"Unexpected command: {command}")

    bridge = FakeBridge()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(connection, "_bridge", bridge)
    monkeypatch.setattr(safety, "_DIR", tmp_path)
    monkeypatch.setattr(safety, "_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(safety, "_log", safety.ChangeLog())
    monkeypatch.setattr(safety.time, "sleep", lambda *_: None)
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_apply_distortion_intent", {"track": 1, "slot": 0, "amount": 0.5, "style": "warm"})

    assert res.data["ok"] is True
    assert res.data["plugin"] == "Fruity Fast Dist"
    assert bridge.params[0]["v"] != 0.2

    rb = safety.rollback_last_change(bridge)
    assert rb["ok"] is True
    assert bridge.params[0]["v"] == pytest.approx(0.2)


@pytest.mark.asyncio
async def test_setup_sidechain_sets_zero_level_and_configures_limiter(monkeypatch, tmp_path):
    class FakeBridge:
        def __init__(self):
            self.route_enabled = False
            self.route_level = None
            self.params = {
                0: {"i": 0, "name": "Comp Sidechain", "v": 0.0},
                1: {"i": 1, "name": "Comp Threshold", "v": 0.8},
                2: {"i": 2, "name": "Comp Ratio", "v": 0.5},
                3: {"i": 3, "name": "Comp Attack", "v": 0.1},
                4: {"i": 4, "name": "Comp Release", "v": 0.3},
            }

        def call(self, command, params=None):
            params = params or {}
            if command == "get_project_state":
                return {"project_token": "tok-sc", "project_loading": False}
            if command == "mixer_get_routing":
                return {"routes_to": [{"dst": 5}] if self.route_enabled else []}
            if command == "mixer_set_route":
                self.route_enabled = bool(params["enabled"])
                if "level" in params:
                    self.route_level = params["level"]
                return {"src": params["src"], "dst": params["dst"], "enabled": self.route_enabled, "level": self.route_level}
            if command == "plugin_list":
                return {"slots": [{"slot": 0, "name": "Fruity Limiter"}]}
            if command == "plugin_get_params":
                return {"plugin": "Fruity Limiter", "params": list(self.params.values()), "next_start": None}
            if command == "plugin_get_param":
                idx = params["param"]
                return {"param": idx, "v": self.params[idx]["v"], "name": self.params[idx]["name"]}
            if command == "plugin_set_param":
                idx = params["param"]
                self.params[idx]["v"] = params["value"]
                return {"param": idx, "v": params["value"]}
            raise AssertionError(f"Unexpected command: {command}")

    bridge = FakeBridge()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(connection, "_bridge", bridge)
    monkeypatch.setattr(safety, "_DIR", tmp_path)
    monkeypatch.setattr(safety, "_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(safety, "_log", safety.ChangeLog())
    monkeypatch.setattr(safety.time, "sleep", lambda *_: None)
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_setup_sidechain", {"source_track": 1, "target_track": 5, "amount": 0.6})

    assert res.data["ok"] is True
    assert bridge.route_enabled is True
    assert bridge.route_level == 0.0
    assert res.data["limiter_configured"] is True


@pytest.mark.asyncio
async def test_playlist_arranger_refuses_out_of_bounds_click(monkeypatch, tmp_path):
    cal_file = tmp_path / "playlist_grid.json"
    cal_file.write_text(json.dumps({
        "origin_x": 100.0,
        "origin_y": 100.0,
        "px_per_bar": 50.0,
        "px_per_track": 30.0,
        "window_relative": True,
    }), encoding="utf-8")
    monkeypatch.setattr(playlist_arranger, "_CAL_PATH", cal_file)
    monkeypatch.setattr(playlist_arranger, "_fl_window_rect", lambda: {"left": 0, "top": 0, "width": 1000, "height": 600})
    monkeypatch.setattr(sys, "platform", "win32")

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_place_playlist_clip", {
            "pattern": 1, "track": 1, "start_bar": 30.0, "repeat_count": 1, "dry_run": False,
        })

    assert res.data["ok"] is False
    assert "outside" in res.data["error"].lower()
    assert len(res.data["out_of_bounds"]) == 1


@pytest.mark.asyncio
async def test_click_ui_refuses_click_outside_fl_window(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(automation, "_fl_window_bounds", lambda: (0, 0, 1000, 600))
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_click_ui", {"x": 1500, "y": 200, "focus_fl": True})

    assert res.data["ok"] is False
    assert "outside" in res.data["error"].lower()


@pytest.mark.asyncio
async def test_pianoroll_aborts_when_channel_select_fails(monkeypatch):
    class FakeBridge:
        def call(self, command, params=None):
            if command == "channel_select":
                return {"ok": False, "error": "index out of range"}
            raise AssertionError(f"Unexpected command: {command}")

        def apply_notes(self, *_):
            pytest.fail("apply_notes must not run if channel_select failed")

    monkeypatch.setattr(connection, "_bridge", FakeBridge())
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_write_piano_roll_notes", {
            "notes": [{"pitch": 60, "time_bars": 0.0, "length_bars": 0.25, "velocity": 0.8}],
            "channel": 99,
        })

    assert res.data["ok"] is False
    assert "channel_select failed" in res.data["error"]


@pytest.mark.asyncio
async def test_setup_chain_no_shadowing_bug(monkeypatch):
    class FakeBridge:
        def call(self, command, params=None):
            if command == "plugin_list":
                return {"slots": [{"slot": 0, "name": "Fruity Parametric EQ 2"}]}
            raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(connection, "_bridge", FakeBridge())

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_setup_chain", {"track": 1, "chain_type": "vocal"})

    assert res.data["ok"] is True
    assert res.data["chain_type"] == "vocal"


@pytest.mark.asyncio
async def test_add_stock_effect_uses_mixer_slot_menu_and_verifies(monkeypatch):
    events = []

    class FakeBridge:
        def __init__(self):
            self.slots = [{"slot": 0, "name": "Fruity Parametric EQ 2"}]

        def call(self, command, params=None):
            params = params or {}
            if command == "plugin_list":
                return {"slots": list(self.slots)}
            if command == "mixer_select_track":
                events.append(("select_track", params["track"]))
                return {"ok": True, "track": params["track"]}
            raise AssertionError(f"Unexpected command: {command}")

    bridge = FakeBridge()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(connection, "_bridge", bridge)
    monkeypatch.setattr(automation, "_fl_window_bounds", lambda: (0, 0, 1920, 1020))
    monkeypatch.setattr(automation, "focus_fl_window", lambda: True)
    monkeypatch.setattr(automation.time, "sleep", lambda *_: None)

    def fake_click(x, y, button="left", double=False):
        events.append(("click", x, y, button))

    def fake_hotkey(keys, **_kw):
        events.append(("hotkey", keys))
        if keys == ["enter"] and ("type", "Fruity Fast Dist") in events:
            bridge.slots.append({"slot": 1, "name": "Fruity Fast Dist"})
        return {"sent_hotkey": True}

    def fake_type(text, **_kw):
        events.append(("type", text))
        return {"ok": True, "typed": len(text)}

    monkeypatch.setattr(automation, "mouse_click", fake_click)
    monkeypatch.setattr(automation, "trigger_hotkey", fake_hotkey)
    monkeypatch.setattr(automation, "type_ascii", fake_type)
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_add_stock_effect", {"track": 5, "plugin_name": "Fruity Fast Dist"})

    assert res.data["ok"] is True
    assert res.data["verified"] is True
    assert res.data["name_matched"] is True
    assert res.data["target_slot"] == 1
    assert ("click", 1750, 227, "left") in events
    assert ("hotkey", ["down"]) in events
    assert ("type", "Fruity Fast Dist") in events

