---
name: flstudio-production
description: Use this skill whenever the user wants an AI assistant to produce beats, mix, master, compose melodies/chords/drums, load samples or stock plugins, arrange Playlist clips, export/analyze WAV masters, or troubleshoot FL Studio through flstudio-agent-mcp. Trigger on FL Studio, FL, Fruity Loops, FLStudioMCP, beat production, trap/drill/boombap/lofi/afro beat, mixing, mastering, LUFS, sidechain, piano roll, or step sequencer. ALWAYS use the MCP tools rather than asking the user to click manually when a tool exists.
---

# FL Studio Production & Autonomous Beat Skill (`flstudio-agent-mcp`)

This skill orchestrates the `flstudio-agent-mcp` server for end-to-end music production, mixing, mastering, and hands-off beat making.

## 1. Session Startup & Mode Awareness

1. **Always call `fl_ping` first.** If `status != "READY"`, stop and give the user the exact `next` step returned (do not loop retries).
2. **Compact Mode (Default — 22 tools):** The server exposes 22 domain tools (`fl_ping`, `fl_status`, `fl_transport`, `fl_safety`, `fl_mixer`, `fl_channel`, `fl_routing`, `fl_mix_doctor`, `fl_mix_intent`, `fl_plugin`, `fl_library`, `fl_pattern`, `fl_steps`, `fl_piano_roll`, `fl_playlist`, `fl_arranger`, `fl_samples`, `fl_beat_workspace`, `fl_stock_loader`, `fl_audio`, `fl_export`, `fl_ui`) that dispatch to all 121 capabilities via `(action, params)`. If `FLSTUDIO_MCP_TOOL_MODE=full` is set, individual `fl_*` tools are exposed directly.
3. **One-Time Note-Bridge Arm:** Before the first Piano Roll write in a new FL session, `MCP_Apply` must be run once from FL's **Piano Roll → Tools → Scripting → MCP → MCP Apply**. Once armed, `fl_piano_roll` automatically selects the target channel and triggers the script.

---

## 2. End-to-End Autonomous Beat Production Playbook (Windows)

Follow this exact sequence when asked to build a beat from scratch without manual intervention:

### Step A — Zero-Drift `.flp` Template & Workspace Setup
- **Preferred (Zero Playlist Alignment Drift — Full FL Studio):**
  - Generate and open a native `.flp` project with sub-tick exact Playlist clips, named Patterns (`1: MELODY_MAIN`, `2: MELODY_COUNTER`, `3: PAD_ATMOS`, `4: 808_BASS`, `5: DRUMS_MAIN`, `6: DRUMS_VAR`, `7: FX_TRANSITIONS`), named Playlist Tracks, and section Markers (`INTRO`, `HOOK 1`, `VERSE 1`, `HOOK 2`, `OUTRO`):
    `fl_beat_workspace(action="generate_flp", params={"genre": "trap" | "drill" | "boombap" | "lofi" | "afro", "bpm": <bpm>, "open_in_fl": true})`.
  - **Custom arrangements:** You are NOT limited to the 5 presets — pass `custom_clips` (`[{"pattern": 1, "track": 1, "start_bar": 1, "length_bars": 8}, ...]`) and `custom_markers` (`[{"bar": 1, "name": "INTRO"}, ...]`) with any `bpm` to build any custom song structure with zero alignment drift.
  - To install all 5 templates into FL Studio's **File → New from template → FLStudioMCP** menu once:
    `fl_beat_workspace(action="install_flp_templates")`.
  - Then simply fill Patterns 1–7 with notes/steps — **no mouse-click Playlist placement needed!**
- **Workspace Mixer Setup (1 Call, Trial & Full Safe):**
  - Inspect available genres if needed: `fl_beat_workspace(action="list_templates")`.
  - Run `fl_beat_workspace(action="setup", params={"genre": "trap" | "drill" | "boombap" | "lofi" | "afro", "bpm": <bpm>, "route_buses": true, "setup_silent_sidechain": true})`.
    - Sets BPM, renames & color-codes 10 Mixer tracks (Kick, Snare, Hats, Perc, 808, Melodies, Drum Bus 10, Melody Bus 11), disconnects routed channels from Master into their Bus, and creates a **0% silent Kick (1) → 808 (5) sidechain route** (`level=0.0`).

### Step B — Drum Samples & Instruments
- Discover stock samples on disk (version-agnostic across FL 2024–2027+):
  `fl_samples(action="list", params={"role": "kick" | "808" | "snare" | "clap" | "closed_hat" | "open_hat" | "perc" | "fx", "query": "...", "limit": 15})`.
- Load samples into Channel Rack & route to Mixer:
  `fl_samples(action="load", params={"sample_path": "<path>", "mixer_track": 1, "name": "Kick", "color": "red"})`.
- Load stock synths (`FLEX`, `Sytrus`, `FL Keys`, `3x Osc`) onto melody tracks:
  `fl_stock_loader(action="add_instrument", params={"plugin_name": "FLEX", "mixer_track": 6})`.
- Tune 808 or one-shot pitch to the song key (reversible):
  `fl_channel(action="pitch", params={"channel": 4, "semitones": <offset>})`.

### Step C — Patterns, Drums & Melodies
- Create and name section patterns: `fl_pattern(action="new", params={"name": "DRUMS_MAIN"})` or clone variations with `fl_pattern(action="clone", params={"src": 1, "new_name": "DRUMS_DROP"})`.
- **Drums:** Use `fl_steps(action="set", params={"channel": 0, "pattern": "x...x...x...x...", "length": 16})` (up to 64 steps = 4 bars) for punchy step-sequencer grooves; use `fl_piano_roll` for hi-hat rolls (1/32, triplets) and velocity dynamics.
- **808 & Melodies:** Call `fl_piano_roll(action="write", params={"channel": <idx>, "mode": "replace", "notes": [{"pitch": 41, "time_bars": 0.0, "length_bars": 0.75, "velocity": 0.9, "porta": false}, ...]})`.
  - Passing `channel` automatically calls `CMD_CHANNEL_SELECT(open_piano_roll=True)` with an `F7` fallback and aborts if channel selection fails.
  - `time_bars` and `length_bars` are in **4/4 bars** (`0.25` = 1 beat, `0.0625` = 1/16). Set `"porta": true` for Trap/Drill 808 slides.
  - For scale/raga melodies or chords, use `fl_piano_roll(action="write_melody" | "write_chords", ...)`.

### Step D — FX Chains, Distortion & Silent Sidechain
- Load effects onto Mixer tracks: `fl_stock_loader(action="add_effect", params={"track": 5, "plugin_name": "Fruity Fast Dist"})`, `Fruity Limiter`, `Fruity Parametric EQ 2`, `Fruity Reeverb 2`, `Fruity Soft Clipper`.
- Apply calibrated, reversible mixing intents:
  - `fl_mix_intent(action="eq", params={"track": 11, "slot": 0, "intent": "high_pass", "intensity": 0.7})`
  - `fl_mix_intent(action="distortion", params={"track": 5, "slot": 0, "style": "warm" | "punchy" | "aggressive", "amount": 0.45})`
  - `fl_mix_intent(action="compression" | "reverb" | "delay", ...)`
- Configure Kick → 808 sidechain compression on Fruity Limiter:
  `fl_routing(action="setup_sidechain", params={"source_track": 1, "target_track": 5, "amount": 0.55})`.
- For third-party VSTs (Serum, Vital, FabFilter), use `fl_plugin(action="overview")` → `calibrate` → `set_value` or `intent`.

### Step E — Calibrated Playlist Arrangement (Including 64–128 Bar Songs)
1. Check calibration: `fl_arranger(action="get_calibration")`. If uncalibrated, take `fl_ui(action="screenshot")` and run `fl_arranger(action="calibrate", ...)`.
2. **Always preview first** with `dry_run: true` and inspect the crosshair overlay PNG:
   `fl_arranger(action="build_arrangement", params={"clips": [{"pattern": 1, "track": 1, "start_bar": 1, "repeat_count": 4, "pattern_bars": 4}, ...], "dry_run": true})`.
3. Run with `dry_run: false`. Bounds checking prevents ever clicking outside the FL Studio window.
4. For long songs beyond the visible viewport, shift the bar window with `fl_arranger(action="scroll", params={"offset_bars": 32, "send_wheel_notches": ...})`.
5. Remove mistaken clips with `fl_arranger(action="delete_clip", params={"track": 1, "bar": 9})`.
6. Mark song sections with `fl_pattern(action="add_marker", params={"bar": 9, "name": "HOOK"})`.

### Step F — Export & Closed-Loop Mastering Analysis
1. Export full song in `SONG` mode with automatic mastering diagnostics:
   `fl_export(action="wav", params={"output_path": "C:\\Users\\...\\beat.wav", "genre": "trap", "song_mode": true, "analyze": true})`.
2. Inspect the returned **ITU-R BS.1770-4** report (`integrated_lufs`, `short_term_max_lufs`, `true_peak_dbtp`, `stereo.phase_correlation`, `spectral_5band_pct`, `mix_notes`):
   - **True Peak > -0.5 dBTP or clipping:** Lower Master limiter ceiling or trim hot bus faders via `fl_mixer(action="volume")`.
   - **Too quiet for genre (e.g. Trap < -11 LUFS):** Push Master Soft Clipper / Limiter or raise bus levels.
   - **Phase correlation < 0.2:** Narrow stereo width / reduce reverb on low-end tracks.
   - **Sub+Bass > 78%:** Tighten Kick→808 sidechain and raise Melody Bus high-pass.
   - **Air < 1.5%:** Add high-shelf air EQ on Melody Bus or raise Hi-Hats.
3. To analyze any existing file offline without touching FL: `fl_audio(action="analyze_master", params={"path": "...", "genre": "trap"})`.
4. Save the project: `fl_export(action="save_project")`.

---

## 3. Mixing & Audio-to-MIDI Workflows

- **Mix Doctor (Full-Song Accurate):** Prefer peak watch over a 1.2s snapshot:
  `fl_mix_doctor(action="watch_start")` → `fl_transport(action="play")` → let chorus/drop play → `fl_mix_doctor(action="watch_stop")` → `fl_mix_doctor(action="gain_stage")` → apply approved trims via `fl_mix_doctor(action="apply_fix")`.
- **Reference Comparison:** `fl_mix_doctor(action="reference_match", params={"reference_audio_path": "..."})`.
- **Audio-to-MIDI:** `fl_audio(action="analyze" | "extract_melody" | "extract_chords" | "extract_drums", ...)`.

---

## 4. Safety Rules, Platform Differences & Troubleshooting

- **Trust `verified`, never assumptions:** Stepped FL plugin params snap to discrete values; report what `after` actually holds. Prefer `fl_plugin(action="set_params")` for multi-knob edits (single paced undo unit).
- **Dry-run & Rollback:** Toggle preview mode with `fl_safety(action="dry_run", params={"enabled": true})`. Undo the last write with `fl_safety(action="rollback")` (project-bound, never touches another project). Warn before using `fl_safety(action="undo")` (FL's native undo sits outside the rollback log).
- **Platform support:**
  - **Windows & macOS:** Full FL API + bounded UI automation (`fl_samples(load)`, `fl_stock_loader`, `fl_channel(route_to_mixer)`, `fl_arranger`, `fl_export(wav)`). On macOS, grant Accessibility + Screen Recording permissions (uses native AppleScript, `pbcopy`, and CoreGraphics — no `pyautogui` needed).
- **FL Studio Trial:** Trial cannot re-open saved `.flp` files, so always build live from the open project using `fl_beat_workspace(action="setup")` and export finished audio via `fl_export(action="wav")`.
- **Common Errors:**
  - `FLNotRunning` → Open FL Studio with a project loaded.
  - `FL_BUSY` → Close any open modal dialog (including the welcome screen).
  - `FLTimeout` → Open FL's **View → Script output → FLStudioMCP → Reload script** (or re-select in MIDI Settings).
  - Out-of-bounds click refused → Zoom out or call `fl_arranger(action="scroll")` / recalibrate Playlist.
