"""Unit tests for v2.1 beat-production features (Phases 1-4)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastmcp import Client

from fl_studio_mcp import connection, safety
from fl_studio_mcp.music import mastering_analysis, samples as sample_lib
from fl_studio_mcp.server import build_server
from fl_studio_mcp.tools import playlist_arranger


# ---------------------------------------------------------------------------
# Phase 1: Sample library, loader, and channel pitch
# ---------------------------------------------------------------------------

def test_sample_classification_and_search(tmp_path):
    (tmp_path / "Kicks").mkdir()
    (tmp_path / "Hats").mkdir()
    (tmp_path / "Bass").mkdir()
    (tmp_path / "Kicks" / "Punchy_Trap_Kick.wav").write_bytes(b"RIFF")
    (tmp_path / "Hats" / "Crisp_Open_Hat.wav").write_bytes(b"RIFF")
    (tmp_path / "Hats" / "Tight_Closed_HH.wav").write_bytes(b"RIFF")
    (tmp_path / "Bass" / "Dark_808_Sub.wav").write_bytes(b"RIFF")
    (tmp_path / "ignore.txt").write_text("not audio", encoding="utf-8")

    res = sample_lib.search_samples(custom_dirs=[str(tmp_path)])
    assert res["found"] is True
    assert res["scanned_files"] == 4
    assert res["role_counts"]["kick"] == 1
    assert res["role_counts"]["open_hat"] == 1
    assert res["role_counts"]["closed_hat"] == 1
    assert res["role_counts"]["808"] == 1

    kicks = sample_lib.search_samples(role="kick", query="trap", custom_dirs=[str(tmp_path)])
    assert kicks["total_matched"] == 1
    assert kicks["samples"][0]["name"] == "Punchy_Trap_Kick"


@pytest.mark.asyncio
async def test_load_sample_respects_dry_run(monkeypatch):
    class NoDaw:
        def call(self, *_):
            pytest.fail("Dry-run must not call DAW")

    monkeypatch.setattr(connection, "_bridge", NoDaw())
    safety.set_dry_run(True)
    try:
        async with Client(build_server()) as client:
            res = await client.call_tool("fl_load_sample", {
                "sample_path": "808_Kick.wav", "mixer_track": 1, "name": "Kick",
            })
        assert res.data["dry_run"] is True
    finally:
        safety.set_dry_run(False)


@pytest.mark.asyncio
async def test_set_channel_pitch_and_rollback(monkeypatch, tmp_path):
    class FakeBridge:
        def __init__(self):
            self.pitch_norm = 0.0

        def call(self, command, params=None):
            params = params or {}
            if command == "get_project_state":
                return {"project_token": "tok-pitch", "project_loading": False}
            if command == "channel_get_pitch":
                return {"ok": True, "channel": 0, "pitch_norm": self.pitch_norm, "range_semitones": 2, "semitones": self.pitch_norm * 2}
            if command == "channel_set_pitch":
                if "semitones" in params:
                    self.pitch_norm = max(-1.0, min(1.0, params["semitones"] / 2.0))
                else:
                    self.pitch_norm = float(params["value"])
                return {"ok": True, "channel": 0, "pitch_norm": self.pitch_norm, "range_semitones": 2, "semitones": self.pitch_norm * 2}
            raise AssertionError(f"Unexpected command: {command}")

    bridge = FakeBridge()
    monkeypatch.setattr(connection, "_bridge", bridge)
    monkeypatch.setattr(safety, "_DIR", tmp_path)
    monkeypatch.setattr(safety, "_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(safety, "_log", safety.ChangeLog())
    safety.set_dry_run(False)

    async with Client(build_server()) as client:
        res = await client.call_tool("fl_set_channel_pitch", {"channel": 0, "semitones": 1.0})

    assert res.data["ok"] is True
    assert bridge.pitch_norm == pytest.approx(0.5)

    rb = safety.rollback_last_change(bridge)
    assert rb["ok"] is True
    assert bridge.pitch_norm == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Phase 2: Beat workspace orchestrator
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_beat_workspace_setup_and_dry_run(monkeypatch, tmp_path):
    class FakeBridge:
        def __init__(self):
            self.bpm = 120.0
            self.names = {}
            self.colors = {}
            self.routes = []

        def call(self, command, params=None):
            params = params or {}
            if command == "get_project_state":
                return {"project_token": "tok-ws", "project_loading": False}
            if command == "get_tempo":
                return {"bpm": self.bpm}
            if command == "set_tempo":
                self.bpm = float(params["bpm"])
                return {"bpm": self.bpm}
            if command == "mixer_set_name":
                self.names[params["track"]] = params["name"]
                return {"ok": True}
            if command == "mixer_set_color":
                self.colors[params["track"]] = params["color"]
                return {"ok": True}
            if command == "mixer_set_route":
                self.routes.append(params)
                return {"ok": True, "enabled": params["enabled"], "level": params.get("level")}
            raise AssertionError(f"Unexpected command: {command}")

    bridge = FakeBridge()
    monkeypatch.setattr(connection, "_bridge", bridge)
    monkeypatch.setattr(safety, "_DIR", tmp_path)
    monkeypatch.setattr(safety, "_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(safety, "_log", safety.ChangeLog())

    # Dry run first
    safety.set_dry_run(True)
    try:
        async with Client(build_server()) as client:
            dry = await client.call_tool("fl_setup_beat_workspace", {"genre": "trap", "bpm": 136.0})
        assert dry.data["dry_run"] is True
        assert bridge.bpm == 120.0
    finally:
        safety.set_dry_run(False)

    # Real run against FakeBridge
    async with Client(build_server()) as client:
        tpls = await client.call_tool("fl_list_beat_templates", {})
        assert "trap" in tpls.data["templates"]
        res = await client.call_tool("fl_setup_beat_workspace", {"genre": "trap", "bpm": 136.0})

    assert res.data["ok"] is True
    assert bridge.bpm == 136.0
    assert bridge.names[1] == "Kick"
    assert bridge.names[5] == "808 Bass"
    assert bridge.names[10] == "DRUM BUS"
    assert any(r["src"] == 1 and r["dst"] == 5 and r.get("level") == 0.0 for r in bridge.routes)


# ---------------------------------------------------------------------------
# Phase 3: Playlist Arranger v2 (delete + scroll offset)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_playlist_scroll_and_delete_clip_dry_run(monkeypatch, tmp_path):
    cal_file = tmp_path / "playlist_grid.json"
    cal_file.write_text(json.dumps({
        "origin_x": 100.0,
        "origin_y": 100.0,
        "px_per_bar": 25.0,
        "px_per_track": 30.0,
        "window_relative": True,
    }), encoding="utf-8")
    monkeypatch.setattr(playlist_arranger, "_CAL_PATH", cal_file)
    monkeypatch.setattr(playlist_arranger, "_fl_window_rect", lambda: {"left": 0, "top": 0, "width": 1000, "height": 600})
    monkeypatch.setattr(sys, "platform", "win32")

    async with Client(build_server()) as client:
        # Scroll offset to bar 32 (calibration update only)
        sc = await client.call_tool("fl_playlist_scroll", {"offset_bars": 32.0, "send_wheel_notches": 0})
        assert sc.data["ok"] is True
        assert sc.data["scroll_offset_bars"] == 32.0

        # Bar 33 should now map near origin_x (100 + 0.25*25 = 106), safely inside 0..1000
        dl = await client.call_tool("fl_playlist_delete_clip", {"track": 1, "bar": 33.0, "dry_run": True})
        assert dl.data["ok"] is True
        assert dl.data["dry_run"] is True
        assert 100 <= dl.data["target"]["x"] <= 120


# ---------------------------------------------------------------------------
# Phase 4: Mastering analysis (LUFS, True Peak, Stereo Correlation, 5-band)
# ---------------------------------------------------------------------------

def test_mastering_analysis_lufs_and_phase_detection(tmp_path):
    sr = 48000
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False)

    # 1. Mono-compatible 1 kHz stereo sine at -12 dBFS peak (~-15 dBFS RMS)
    amp = 10.0 ** (-12.0 / 20.0)
    sine = amp * np.sin(2.0 * np.pi * 1000.0 * t)
    stereo_in_phase = np.column_stack([sine, sine])
    p_ok = tmp_path / "in_phase.wav"
    sf.write(str(p_ok), stereo_in_phase, sr)

    rep_ok = mastering_analysis.analyze_master(str(p_ok), genre="trap")
    assert rep_ok["ok"] is True
    assert rep_ok["stereo"]["phase_correlation"] == pytest.approx(1.0, abs=0.01)
    assert rep_ok["stereo"]["mono_compatible"] is True
    assert -16.0 <= rep_ok["integrated_lufs"] <= -10.0
    assert rep_ok["true_peak_dbtp"] == pytest.approx(-12.0, abs=0.3)
    assert rep_ok["spectral_5band_pct"]["high_mid_800_4khz"] > 90.0

    # 2. Out-of-phase stereo (L = +sine, R = -sine) -> phase correlation = -1.0
    stereo_oop = np.column_stack([sine, -sine])
    p_oop = tmp_path / "out_of_phase.wav"
    sf.write(str(p_oop), stereo_oop, sr)

    rep_oop = mastering_analysis.analyze_master(str(p_oop), genre="trap")
    assert rep_oop["ok"] is True
    assert rep_oop["stereo"]["phase_correlation"] == pytest.approx(-1.0, abs=0.01)
    assert rep_oop["stereo"]["mono_compatible"] is False
    assert any("phase correlation" in n.lower() for n in rep_oop["mix_notes"])


@pytest.mark.asyncio
async def test_fl_analyze_master_tool_on_missing_file():
    async with Client(build_server()) as client:
        res = await client.call_tool("fl_analyze_master", {"path": str(Path("nonexistent_file_xyz.wav"))})
    assert res.data["ok"] is False


def test_macos_hotkey_and_clipboard_helpers(monkeypatch):
    from fl_studio_mcp import pyscript_trigger as pt

    calls = []

    def fake_check_call(cmd, **_kwargs):
        calls.append(cmd)
        return 0

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs.get("input")))
        return None

    monkeypatch.setattr(pt.sys, "platform", "darwin")
    monkeypatch.setattr(pt.subprocess, "check_call", fake_check_call)
    monkeypatch.setattr(pt.subprocess, "run", fake_run)
    monkeypatch.setattr(pt.time, "sleep", lambda *_: None)

    r1 = pt.trigger_hotkey(["ctrl", "l"], settle=0, focus_fl=True)
    assert r1["sent_hotkey"] is True and r1["platform"] == "macos"
    assert any('keystroke "l" using {command down}' in " ".join(c) for c in calls if isinstance(c, list))

    r2 = pt.trigger_hotkey(["f8"], settle=0, focus_fl=False)
    assert r2["sent_hotkey"] is True
    assert any("key code 100" in " ".join(c) for c in calls if isinstance(c, list))

    r3 = pt.paste_text("/Users/test/beat.wav", settle=0)
    assert r3["sent_hotkey"] is True
    assert any(isinstance(c, tuple) and c[0] == ["pbcopy"] and c[1] == b"/Users/test/beat.wav" for c in calls)

