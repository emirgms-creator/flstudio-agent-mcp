---
name: fl-studio-mcp
description: Control FL Studio end-to-end through the flstudio-agent-mcp server — autonomous hands-off beat production, drum/sample discovery & loading, genre workspace setup, Piano Roll & step sequencer authoring, Mix Doctor, calibrated FX/sidechain, Playlist arrangement, and WAV export with ITU-R BS.1770 LUFS mastering analysis. Trigger on FL Studio, FL, Fruity Loops, beat making, mixing, mastering, piano roll, step sequencer, sidechain, or playlist arrangement.
---

# FL Studio Agent MCP

Drive the open FL Studio project directly through the MCP tools. Never ask the user to click through FL Studio manually when a tool can do it.

## 1. Start Every Session

1. Call `fl_ping`. If `status` is not `READY`, stop and give the user the exact `next` step returned (do not retry in a loop).
2. Default server mode is **compact (22 domain tools)** covering all 121 actions via `(action, params)`. If `FLSTUDIO_MCP_TOOL_MODE=full` is active, call the individual `fl_*` tools directly.
3. For Piano Roll note writes, `MCP_Apply` must be run once from FL's Piano Roll Scripting menu per FL session (to arm `Ctrl+Alt+Y` / `Cmd+Opt+Y`). Remind the user once if needed.

## 2. 22-Tool Reference (Compact Mode)

| Tool | Actions (`action=`) | Key `params` Examples |
|---|---|---|
| `fl_ping` | *(none)* | `{}` — check connection & FL version |
| `fl_status` | `ping`, `capabilities`, `ui_state`, `project_state`, `api_probe` | `{"module": "mixer"}` |
| `fl_transport` | `play`, `stop`, `toggle_play`, `record`, `play_state`, `get_tempo`, `set_tempo`, `get_position`, `set_position`, `set_song_mode` | `{"bpm": 134}`, `{"song": true}` |
| `fl_safety` | `snapshot`, `rollback`, `dry_run`, `undo` | `{"enabled": true}` |
| `fl_mixer` | `state`, `volume`, `pan`, `mute`, `solo`, `rename`, `color`, `get_color`, `track_level`, `solo_group`, `mute_group`, `clear_mute_solo` | `{"track": 1, "value": -3.0, "unit": "db"}` |
| `fl_channel` | `state`, `volume`, `pan`, `mute`, `solo`, `color`, `get_color`, `pitch`, `select`, `open_piano_roll`, `route_to_mixer` | `{"channel": 0, "semitones": -2.0}`, `{"channel": 0, "track": 1}` |
| `fl_routing` | `get`, `get_all`, `get_channels`, `set_route`, `group_tracks`, `cleanup_candidates`, `setup_sidechain` | `{"source_track": 1, "target_track": 5, "amount": 0.55}` |
| `fl_mix_doctor` | `diagnose`, `apply_fix`, `watch_start`, `watch_status`, `watch_stop`, `gain_stage`, `reference_match` | `{"kind": "trim_volume", "track": 1, "target_db": -6.0}` |
| `fl_mix_intent` | `eq`, `compression`, `reverb`, `delay`, `distortion` | `{"track": 5, "slot": 0, "style": "warm", "amount": 0.45}` |
| `fl_plugin` | `list`, `get_params`, `find_params`, `set_param`, `set_params`, `overview`, `calibrate`, `set_value`, `intent`, `preset`, `load_info` | `{"track": 1, "slot": 0}` (`slot=-1` = channel generator) |
| `fl_library` | `installed_plugins`, `list_presets`, `suggest_preset`, `list_chains`, `setup_chain` | `{"track": 6, "chain_type": "vocal"}` |
| `fl_pattern` | `list`, `select`, `rename`, `get_length`, `new`, `clone`, `add_marker` | `{"name": "DROP"}`, `{"bar": 9, "name": "Hook"}` |
| `fl_steps` | `get`, `set` | `{"channel": 0, "pattern": "x...x...x...x...", "length": 16}` |
| `fl_piano_roll` | `write`, `quantize`, `write_melody`, `write_chords` | `{"channel": 5, "notes": [...], "mode": "replace"}` |
| `fl_playlist` | `tracks`, `mute`, `solo`, `rename`, `color`, `selection`, `markers` | `{"track": 1, "name": "Drums"}` |
| `fl_arranger` | `get_calibration`, `calibrate`, `place_clip`, `build_arrangement`, `delete_clip`, `scroll` | `{"clips": [...], "dry_run": true}` |
| `fl_samples` | `list`, `load` | `{"role": "kick", "limit": 10}`, `{"sample_path": "...", "mixer_track": 1}` |
| `fl_beat_workspace` | `list_templates`, `setup` | `{"genre": "trap", "bpm": 134, "route_buses": true, "setup_silent_sidechain": true}` |
| `fl_stock_loader` | `add_instrument`, `add_effect` | `{"plugin_name": "FLEX", "mixer_track": 6}`, `{"track": 5, "plugin_name": "Fruity Fast Dist"}` |
| `fl_audio` | `analyze`, `extract_melody`, `extract_chords`, `extract_drums`, `analyze_master` | `{"path": "beat.wav", "genre": "trap"}` |
| `fl_export` | `midi`, `wav`, `save_project` | `{"output_path": "C:\\...\\beat.wav", "genre": "trap", "song_mode": true}` |
| `fl_ui` | `screenshot`, `send_keys`, `click`, `type_text` | `{"whole_screen": false}` |

## 3. Autonomous Beat Production Workflow (Windows)

1. **Workspace Setup:** Call `fl_beat_workspace(action="setup", params={"genre": "trap", "bpm": 134})` to set BPM, rename & color 10 Mixer tracks, wire Drum/Melody buses, and create a 0% silent Kick → 808 sidechain route in one call (works on FL Trial and Full).
2. **Load Sounds:** Use `fl_samples(action="list")` + `fl_samples(action="load")` for stock drums/808s, and `fl_stock_loader(action="add_instrument")` for melody synths (`FLEX`, `Sytrus`, `FL Keys`, `3x Osc`). Tune 808s with `fl_channel(action="pitch")`.
3. **Author Patterns:** Create named patterns with `fl_pattern(action="new")`. Write drums with `fl_steps(action="set")` and melodies/chords/808 slides (`porta: true`) with `fl_piano_roll(action="write", params={"channel": <idx>, ...})` (auto-retargets the Piano Roll).
4. **FX & Mixing:** Load FX with `fl_stock_loader(action="add_effect")`, shape them with `fl_mix_intent` (`eq`, `compression`, `reverb`, `delay`, `distortion`) and `fl_routing(action="setup_sidechain")`. Check levels via `fl_mix_doctor`.
5. **Arrange on Playlist:** Verify grid calibration with `fl_arranger(action="get_calibration")` (or preview with `dry_run=true`), then place sections with `fl_arranger(action="build_arrangement")`. Use `fl_arranger(action="scroll")` for 64–128+ bar songs and `delete_clip` to fix mistakes.
6. **Render & Closed-Loop Master Check:** Export via `fl_export(action="wav", params={"output_path": "...", "genre": "trap", "song_mode": true})`. Inspect `integrated_lufs`, `true_peak_dbtp`, `stereo.phase_correlation`, and `spectral_5band_pct`; revise mix/limiter if clipping or unbalanced and re-export.
7. **Save:** Call `fl_export(action="save_project")`.

## 4. Safety, Verification & Platform Limits

- **Read before writing** and always trust `verified` / `after` readback instead of assuming success.
- **Reversible changes:** Most writes log a project-bound snapshot; undo with `fl_safety(action="rollback")`. Preview risky changes with `fl_safety(action="dry_run", params={"enabled": true})`.
- **Platform support:** Both **Windows and macOS** support all FL API tools and hybrid UI automation (`fl_samples(load)`, `fl_stock_loader`, `fl_channel(route_to_mixer)`, `fl_arranger`, `fl_export(wav)`). On macOS, Accessibility + Screen Recording permissions are required for UI shortcuts/clicks.
- **Errors:** `FL_BUSY` = close the modal dialog in FL Studio; `FLNotRunning` = open FL Studio with a project; `FLTimeout` = reload `FLStudioMCP` in FL's Script output / MIDI Settings.
