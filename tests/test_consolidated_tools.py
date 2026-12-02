"""Tests for consolidated (compact) 22-tool MCP mode."""
from __future__ import annotations

import pytest
from fastmcp import Client

from fl_studio_mcp import connection, safety
from fl_studio_mcp.server import build_server


@pytest.mark.asyncio
async def test_compact_mode_exposes_22_tools_and_full_mode_123():
    async with Client(build_server(mode="compact")) as compact_client:
        compact_tools = await compact_client.list_tools()
    async with Client(build_server(mode="full")) as full_client:
        full_tools = await full_client.list_tools()

    assert len(compact_tools) == 22
    assert len(full_tools) == 123
    names = {t.name for t in compact_tools}
    assert {"fl_ping", "fl_status", "fl_transport", "fl_mixer", "fl_channel",
            "fl_routing", "fl_piano_roll", "fl_arranger", "fl_samples",
            "fl_beat_workspace", "fl_audio", "fl_export"}.issubset(names)


@pytest.mark.asyncio
async def test_compact_dispatch_and_model_coercion(monkeypatch):
    class FakeBridge:
        def call(self, command, params=None):
            if command == "get_project_state":
                return {"tempo_bpm": 134.0, "channel_count": 5}
            if command == "channel_select":
                return {"ok": True, "focused_caption": "Piano roll - Kick"}
            raise AssertionError(f"Unexpected command: {command}")

        def apply_notes(self, notes, mode):
            return {"ok": True, "count": len(notes), "mode": mode}

    monkeypatch.setattr(connection, "_bridge", FakeBridge())
    safety.set_dry_run(False)

    async with Client(build_server(mode="compact")) as client:
        st = await client.call_tool("fl_status", {"action": "project_state"})
        assert st.data["tempo_bpm"] == 134.0

        tpl = await client.call_tool("fl_beat_workspace", {"action": "list_templates"})
        assert "trap" in tpl.data["templates"]

        # Verify raw dict -> PianoRollNote coercion works seamlessly
        pr = await client.call_tool("fl_piano_roll", {
            "action": "write",
            "params": {
                "channel": 0,
                "notes": [{"pitch": 60, "time_bars": 0.0, "length_bars": 0.5, "velocity": 0.8}],
            },
        })
        assert pr.data["ok"] is True
        assert pr.data["count"] == 1

        # Verify dry-run works via fl_safety
        dr = await client.call_tool("fl_safety", {"action": "dry_run", "params": {"enabled": True}})
        assert dr.data["dry_run"] is True
        ws_dry = await client.call_tool("fl_beat_workspace", {"action": "setup", "params": {"genre": "drill"}})
        assert ws_dry.data["dry_run"] is True
        await client.call_tool("fl_safety", {"action": "dry_run", "params": {"enabled": False}})
