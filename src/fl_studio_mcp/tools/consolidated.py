"""Consolidated MCP tool surface (22 domain tools covering all 121 capabilities).

Reduces LLM tool-schema context by ~82% while delegating directly to the exact
underlying tool implementations (zero duplicated logic, full dry-run & rollback
safety preserved). Enabled by default in `fl-studio-mcp` (`FLSTUDIO_MCP_TOOL_MODE=compact`);
set `FLSTUDIO_MCP_TOOL_MODE=full` to expose all 121 individual tools.
"""
from __future__ import annotations

from typing import Annotated, Any, Callable, Literal

from fastmcp import FastMCP
from pydantic import Field, TypeAdapter

from .compose import RagaNote
from .pianoroll import PianoRollNote
from .playlist_arranger import PlaylistClipSpec


class ToolCollector:
    """Capture underlying tool callables from existing register() modules."""

    def __init__(self) -> None:
        self.fns: dict[str, Callable[..., Any]] = {}

    def tool(self, *args: Any, **kwargs: Any):
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.fns[fn.__name__] = fn
            return fn

        if args and callable(args[0]):
            return decorator(args[0])
        return decorator

    def resource(self, *args: Any, **kwargs: Any):
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            return fn

        return decorator


_NOTES_ADAPTER = TypeAdapter(list[PianoRollNote])
_RAGA_ADAPTER = TypeAdapter(list[RagaNote])
_CLIPS_ADAPTER = TypeAdapter(list[PlaylistClipSpec])


def _coerce_params(tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
    """Convert raw dict payloads into Pydantic models where underlying tools expect them."""
    out = dict(params)
    if tool_name == "fl_write_piano_roll_notes" and isinstance(out.get("notes"), list):
        out["notes"] = _NOTES_ADAPTER.validate_python(out["notes"])
    elif tool_name in ("fl_write_raga_melody", "fl_write_raga_chords") and isinstance(out.get("notes"), list):
        out["notes"] = _RAGA_ADAPTER.validate_python(out["notes"])
    elif tool_name == "fl_build_arrangement" and isinstance(out.get("clips"), list):
        out["clips"] = _CLIPS_ADAPTER.validate_python(out["clips"])
    return out


def _dispatch(
    fns: dict[str, Callable[..., Any]],
    action_map: dict[str, str],
    action: str,
    params: dict[str, Any] | None = None,
) -> dict:
    tool_name = action_map.get(action)
    if not tool_name:
        return {"ok": False, "error": f"Unknown action {action!r}. Valid: {sorted(action_map)}"}
    fn = fns.get(tool_name)
    if fn is None:
        return {"ok": False, "error": f"Underlying tool {tool_name!r} is not registered."}
    try:
        coerced = _coerce_params(tool_name, params or {})
        return fn(**coerced)
    except TypeError as exc:
        return {"ok": False, "error": f"Invalid params for {action} ({tool_name}): {exc}"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register_consolidated(mcp: FastMCP, fns: dict[str, Callable[..., Any]]) -> None:
    """Register 22 compact domain tools backed by the full `fns` registry."""
    _RO = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": True}
    _WR = {"readOnlyHint": False, "destructiveHint": False,
           "idempotentHint": False, "openWorldHint": True}

    # 1. Direct fl_ping (universal connection check)
    @mcp.tool(annotations={"title": "Check FL Studio connection", **_RO})
    def fl_ping() -> dict:
        """Check whether FL Studio is running and connected. Call first."""
        return fns["fl_ping"]()

    # 2. Status & introspection
    _STATUS_MAP = {
        "ping": "fl_ping",
        "capabilities": "fl_capabilities",
        "ui_state": "fl_ui_state",
        "project_state": "fl_get_project_state",
        "api_probe": "fl_api_probe",
    }

    @mcp.tool(annotations={"title": "FL Studio status & introspection", **_RO})
    def fl_status(
        action: Annotated[
            Literal["ping", "capabilities", "ui_state", "project_state", "api_probe"],
            Field(description="Status action to run."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Optional params (e.g. {'module':'mixer'} for api_probe).")] = None,
    ) -> dict:
        """Read FL connection, capabilities, focused UI window/selection, project state, or API probe."""
        return _dispatch(fns, _STATUS_MAP, action, params)

    # 3. Transport & tempo
    _TRANSPORT_MAP = {
        "play": "fl_play",
        "stop": "fl_stop",
        "toggle_play": "fl_toggle_play",
        "record": "fl_record",
        "play_state": "fl_get_play_state",
        "get_tempo": "fl_get_tempo",
        "set_tempo": "fl_set_tempo",
        "get_position": "fl_get_song_position",
        "set_position": "fl_set_song_position",
        "set_song_mode": "fl_set_song_mode",
    }

    @mcp.tool(annotations={"title": "FL transport, tempo, and PAT/SONG mode", **_WR})
    def fl_transport(
        action: Annotated[
            Literal["play", "stop", "toggle_play", "record", "play_state",
                    "get_tempo", "set_tempo", "get_position", "set_position", "set_song_mode"],
            Field(description="Transport action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: set_tempo={'bpm'}, set_position={'beats'}, set_song_mode={'song': True|False}.")] = None,
    ) -> dict:
        """Control FL Studio playback, recording, tempo (BPM), playhead position, and PAT/SONG mode."""
        return _dispatch(fns, _TRANSPORT_MAP, action, params)

    # 4. Safety, snapshots & undo
    _SAFETY_MAP = {
        "snapshot": "fl_take_snapshot",
        "rollback": "fl_rollback_last_change",
        "dry_run": "fl_set_dry_run",
        "undo": "fl_undo",
    }

    @mcp.tool(annotations={"title": "Snapshots, dry-run, rollback, and FL undo", **_WR})
    def fl_safety(
        action: Annotated[
            Literal["snapshot", "rollback", "dry_run", "undo"],
            Field(description="Safety/undo action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: snapshot={'scope'}, dry_run={'enabled': bool}.")] = None,
    ) -> dict:
        """Take state snapshots, toggle dry-run preview mode, rollback the last write, or trigger FL undo."""
        return _dispatch(fns, _SAFETY_MAP, action, params)

    # 5. Mixer & bulk track control
    _MIXER_MAP = {
        "state": "fl_get_mixer_state",
        "volume": "fl_set_mixer_volume",
        "pan": "fl_set_mixer_pan",
        "mute": "fl_set_mixer_mute",
        "solo": "fl_set_mixer_solo",
        "rename": "fl_set_mixer_name",
        "color": "fl_set_track_color",
        "get_color": "fl_get_track_color",
        "track_level": "fl_get_track_level",
        "solo_group": "fl_solo_tracks",
        "mute_group": "fl_mute_tracks",
        "clear_mute_solo": "fl_clear_mute_solo",
    }

    @mcp.tool(annotations={"title": "Mixer track read/write, color, level, and bulk mute/solo", **_WR})
    def fl_mixer(
        action: Annotated[
            Literal["state", "volume", "pan", "mute", "solo", "rename",
                    "color", "get_color", "track_level", "solo_group", "mute_group", "clear_mute_solo"],
            Field(description="Mixer action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params for the action (e.g. {'track': 1, 'value': -3.0, 'unit': 'db'} for volume).")] = None,
    ) -> dict:
        """Read or modify FL Mixer tracks: volume, pan, mute, solo, rename, color, meter level, and group mute/solo."""
        return _dispatch(fns, _MIXER_MAP, action, params)

    # 6. Channel Rack control
    _CHANNEL_MAP = {
        "state": "fl_get_channel_state",
        "volume": "fl_set_channel_volume",
        "pan": "fl_set_channel_pan",
        "mute": "fl_set_channel_mute",
        "solo": "fl_set_channel_solo",
        "color": "fl_set_channel_color",
        "get_color": "fl_get_channel_color",
        "pitch": "fl_set_channel_pitch",
        "select": "fl_arrange_select_channel",
        "open_piano_roll": "fl_open_channel_piano_roll",
        "route_to_mixer": "fl_route_channel_to_mixer",
    }

    @mcp.tool(annotations={"title": "Channel Rack read/write, pitch, Piano Roll target, and mixer link", **_WR})
    def fl_channel(
        action: Annotated[
            Literal["state", "volume", "pan", "mute", "solo", "color", "get_color",
                    "pitch", "select", "open_piano_roll", "route_to_mixer"],
            Field(description="Channel Rack action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params (e.g. {'channel': 0, 'semitones': -2.0} for pitch, {'channel': 0, 'track': 1} for route_to_mixer).")] = None,
    ) -> dict:
        """Read/modify Channel Rack channels: volume, pan, mute, solo, color, semitone pitch, Piano Roll focus, and Ctrl+L mixer routing."""
        return _dispatch(fns, _CHANNEL_MAP, action, params)

    # 7. Routing & sidechain
    _ROUTING_MAP = {
        "get": "fl_get_routing",
        "get_all": "fl_get_routing_all",
        "get_channels": "fl_get_channel_routing",
        "set_route": "fl_set_route",
        "group_tracks": "fl_group_tracks",
        "cleanup_candidates": "fl_detect_cleanup_candidates",
        "setup_sidechain": "fl_setup_sidechain",
    }

    @mcp.tool(annotations={"title": "Mixer routing, bus grouping, and silent sidechain", **_WR})
    def fl_routing(
        action: Annotated[
            Literal["get", "get_all", "get_channels", "set_route",
                    "group_tracks", "cleanup_candidates", "setup_sidechain"],
            Field(description="Routing action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params (e.g. {'source_track': 1, 'target_track': 5, 'amount': 0.55} for setup_sidechain).")] = None,
    ) -> dict:
        """Inspect or modify Mixer routing, group tracks into buses, detect unused tracks, or configure 0% silent Kick->808 sidechain."""
        return _dispatch(fns, _ROUTING_MAP, action, params)

    # 8. Mix Doctor & gain staging
    _MIX_DOCTOR_MAP = {
        "diagnose": "fl_diagnose_mix",
        "apply_fix": "fl_apply_mix_fix",
        "watch_start": "fl_mix_watch_start",
        "watch_status": "fl_mix_watch_status",
        "watch_stop": "fl_mix_watch_stop",
        "gain_stage": "fl_gain_stage",
        "reference_match": "fl_reference_match",
    }

    @mcp.tool(annotations={"title": "Mix Doctor diagnosis, peak watch, gain staging, and reference match", **_WR})
    def fl_mix_doctor(
        action: Annotated[
            Literal["diagnose", "apply_fix", "watch_start", "watch_status",
                    "watch_stop", "gain_stage", "reference_match"],
            Field(description="Mix Doctor action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params (e.g. {'kind':'trim_volume','track':1,'target_db':-6} or {'reference_audio_path': '...'}).")] = None,
    ) -> dict:
        """Diagnose mix issues, watch full-song peaks, run gain staging, compare to a reference track, and apply gated fixes."""
        return _dispatch(fns, _MIX_DOCTOR_MAP, action, params)

    # 9. Calibrated processing intents (EQ, Comp, Reverb, Delay, Distortion)
    _INTENT_MAP = {
        "eq": "fl_apply_eq_intent",
        "compression": "fl_apply_compression_intent",
        "reverb": "fl_apply_reverb_intent",
        "delay": "fl_apply_delay_intent",
        "distortion": "fl_apply_distortion_intent",
    }

    @mcp.tool(annotations={"title": "Calibrated mixing intents (EQ, Comp, Reverb, Delay, Distortion)", **_WR})
    def fl_mix_intent(
        action: Annotated[
            Literal["eq", "compression", "reverb", "delay", "distortion"],
            Field(description="Processing intent category."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: {'track', 'slot', 'intent'/'style', 'intensity'/'amount'}.")] = None,
    ) -> dict:
        """Apply calibrated, reversible EQ, compression, reverb, delay, or distortion intents to loaded plugins."""
        return _dispatch(fns, _INTENT_MAP, action, params)

    # 10. Deep plugin & VST control
    _PLUGIN_MAP = {
        "list": "fl_plugin_list",
        "get_params": "fl_plugin_get_params",
        "find_params": "fl_plugin_find_params",
        "set_param": "fl_plugin_set_param",
        "set_params": "fl_plugin_set_params",
        "overview": "fl_plugin_overview",
        "calibrate": "fl_plugin_calibrate_param",
        "set_value": "fl_plugin_set_param_value",
        "intent": "fl_plugin_intent",
        "preset": "fl_plugin_preset",
        "load_info": "fl_load_plugin",
    }

    @mcp.tool(annotations={"title": "Plugin & VST parameter control, calibration, and presets", **_WR})
    def fl_plugin(
        action: Annotated[
            Literal["list", "get_params", "find_params", "set_param", "set_params",
                    "overview", "calibrate", "set_value", "intent", "preset", "load_info"],
            Field(description="Plugin control action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: track, slot (-1 for channel generator, 0..9 for mixer FX), param, value/target, etc.")] = None,
    ) -> dict:
        """Inspect, calibrate, and control any native or third-party VST/generator plugin parameter and navigate presets."""
        return _dispatch(fns, _PLUGIN_MAP, action, params)

    # 11. Installed library, presets & chains
    _LIBRARY_MAP = {
        "installed_plugins": "fl_list_installed_plugins",
        "list_presets": "fl_list_presets",
        "suggest_preset": "fl_suggest_preset",
        "list_chains": "fl_list_chains",
        "setup_chain": "fl_setup_chain",
    }

    @mcp.tool(annotations={"title": "Installed plugins, preset suggestions, and genre FX chains", **_RO})
    def fl_library(
        action: Annotated[
            Literal["installed_plugins", "list_presets", "suggest_preset", "list_chains", "setup_chain"],
            Field(description="Library query action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params (e.g. {'track': 1, 'chain_type': 'vocal'} for setup_chain).")] = None,
    ) -> dict:
        """Browse installed FL plugins, search/suggest synth presets on disk, and plan genre FX chains."""
        return _dispatch(fns, _LIBRARY_MAP, action, params)

    # 12. Pattern management & markers
    _PATTERN_MAP = {
        "list": "fl_pattern_list",
        "select": "fl_pattern_select",
        "rename": "fl_pattern_rename",
        "get_length": "fl_pattern_get_length",
        "new": "fl_arrange_new_pattern",
        "clone": "fl_arrange_clone_pattern",
        "add_marker": "fl_arrange_add_marker",
    }

    @mcp.tool(annotations={"title": "Patterns (list, select, rename, new, clone) and timeline markers", **_WR})
    def fl_pattern(
        action: Annotated[
            Literal["list", "select", "rename", "get_length", "new", "clone", "add_marker"],
            Field(description="Pattern action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: index/name/src/new_name/bar.")] = None,
    ) -> dict:
        """List, select, rename, inspect length, create, or clone FL Studio patterns and add timeline section markers."""
        return _dispatch(fns, _PATTERN_MAP, action, params)

    # 13. Step sequencer
    _STEPS_MAP = {
        "get": "fl_get_step_grid",
        "set": "fl_set_step_grid",
    }

    @mcp.tool(annotations={"title": "Step sequencer drum grid read/write", **_WR})
    def fl_steps(
        action: Annotated[Literal["get", "set"], Field(description="Step grid action.")],
        params: Annotated[dict[str, Any] | None, Field(description="Params: {'channel': int, 'pattern': 'x...x...', 'steps': [0,4], 'length': 16}.")] = None,
    ) -> dict:
        """Read or write a channel's step-sequencer drum pattern in the current FL pattern (reversible)."""
        return _dispatch(fns, _STEPS_MAP, action, params)

    # 14. Piano Roll authoring
    _PR_MAP = {
        "write": "fl_write_piano_roll_notes",
        "quantize": "fl_quantize_pattern",
        "write_melody": "fl_write_raga_melody",
        "write_chords": "fl_write_raga_chords",
    }

    @mcp.tool(annotations={"title": "Piano Roll notes, melodies, chords, and quantization", **_WR})
    def fl_piano_roll(
        action: Annotated[
            Literal["write", "quantize", "write_melody", "write_chords"],
            Field(description="Piano Roll action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: notes=[{pitch,time_bars,length_bars,velocity,porta}], channel, mode, quantize, raga, root.")] = None,
    ) -> dict:
        """Write notes, melodies, chords, or slide/porta notes into FL's Piano Roll (with auto channel retargeting) or quantize."""
        return _dispatch(fns, _PR_MAP, action, params)

    # 15. Playlist tracks & arrangement reads
    _PLAYLIST_MAP = {
        "tracks": "fl_playlist_tracks",
        "mute": "fl_playlist_mute_track",
        "solo": "fl_playlist_solo_track",
        "rename": "fl_playlist_rename_track",
        "color": "fl_playlist_set_track_color",
        "selection": "fl_arrangement_selection",
        "markers": "fl_arrangement_markers",
    }

    @mcp.tool(annotations={"title": "Playlist track state, markers, and timeline selection", **_WR})
    def fl_playlist(
        action: Annotated[
            Literal["tracks", "mute", "solo", "rename", "color", "selection", "markers"],
            Field(description="Playlist track action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: track, muted/solo/name/color/start/limit.")] = None,
    ) -> dict:
        """List, mute, solo, rename, or color Playlist tracks and inspect arrangement markers or selection."""
        return _dispatch(fns, _PLAYLIST_MAP, action, params)

    # 16. Calibrated Playlist clip arranger
    _ARRANGER_MAP = {
        "get_calibration": "fl_playlist_get_calibration",
        "calibrate": "fl_playlist_calibrate_grid",
        "place_clip": "fl_place_playlist_clip",
        "build_arrangement": "fl_build_arrangement",
        "delete_clip": "fl_playlist_delete_clip",
        "scroll": "fl_playlist_scroll",
    }

    @mcp.tool(annotations={"title": "Playlist clip placement, deletion, scroll, and calibration", **_WR})
    def fl_arranger(
        action: Annotated[
            Literal["get_calibration", "calibrate", "place_clip",
                    "build_arrangement", "delete_clip", "scroll"],
            Field(description="Playlist arranger action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params for calibration, clip placement, arrangement clips list, deletion, or horizontal scroll.")] = None,
    ) -> dict:
        """Calibrate Playlist grid, place or delete pattern clips, build full arrangements, and scroll long timelines."""
        return _dispatch(fns, _ARRANGER_MAP, action, params)

    # 17. Sample & drum-kit discovery + loading
    _SAMPLES_MAP = {
        "list": "fl_list_samples",
        "load": "fl_load_sample",
    }

    @mcp.tool(annotations={"title": "Discover and load drum/audio samples into Channel Rack", **_WR})
    def fl_samples(
        action: Annotated[Literal["list", "load"], Field(description="Sample action.")],
        params: Annotated[dict[str, Any] | None, Field(description="list={'role','query','limit'} | load={'sample_path','mixer_track','name','color'}.")] = None,
    ) -> dict:
        """Scan FL Studio stock Packs / sample folders by role and load samples into new Channel Rack channels."""
        return _dispatch(fns, _SAMPLES_MAP, action, params)

    # 18. One-command Beat Workspace orchestrator
    _WORKSPACE_MAP = {
        "list_templates": "fl_list_beat_templates",
        "setup": "fl_setup_beat_workspace",
        "generate_flp": "fl_generate_flp_template",
        "install_flp_templates": "fl_install_flp_templates",
    }

    @mcp.tool(annotations={"title": "One-command genre beat workspace setup & zero-drift .flp templates", **_WR})
    def fl_beat_workspace(
        action: Annotated[
            Literal["list_templates", "setup", "generate_flp", "install_flp_templates"],
            Field(description="Beat workspace action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="setup={'genre','bpm','route_buses','setup_silent_sidechain'} | generate_flp={'genre','bpm','output_path','custom_clips','custom_markers','open_in_fl'} | install_flp_templates={'target_dir'}.")] = None,
    ) -> dict:
        """List genre blueprints, configure live Mixer/buses/sidechain, or generate/install grid-locked `.flp` arrangement templates (zero mouse-click Playlist drift)."""
        return _dispatch(fns, _WORKSPACE_MAP, action, params)

    # 19. Stock instrument & effect loader (F8 Plugin Picker)
    _LOADER_MAP = {
        "add_instrument": "fl_add_stock_instrument",
        "add_effect": "fl_add_stock_effect",
    }

    @mcp.tool(annotations={"title": "Load stock instruments and effects via Plugin Picker (F8)", **_WR})
    def fl_stock_loader(
        action: Annotated[Literal["add_instrument", "add_effect"], Field(description="Loader action.")],
        params: Annotated[dict[str, Any] | None, Field(description="add_instrument={'plugin_name','mixer_track'} | add_effect={'track','plugin_name'}.")] = None,
    ) -> dict:
        """Load stock instruments into Channel Rack or effects onto Mixer tracks via F8 Plugin Picker with API verification."""
        return _dispatch(fns, _LOADER_MAP, action, params)

    # 20. Audio transcription & mastering analysis
    _AUDIO_MAP = {
        "analyze": "fl_analyze_audio",
        "extract_melody": "fl_extract_melody",
        "extract_chords": "fl_extract_chords",
        "extract_drums": "fl_extract_drums",
        "analyze_master": "fl_analyze_master",
    }

    @mcp.tool(annotations={"title": "Audio-to-MIDI transcription and LUFS/True Peak master analysis", **_RO})
    def fl_audio(
        action: Annotated[
            Literal["analyze", "extract_melody", "extract_chords", "extract_drums", "analyze_master"],
            Field(description="Audio analysis/transcription action."),
        ],
        params: Annotated[dict[str, Any] | None, Field(description="Params: path, bpm, genre, to_channels, etc.")] = None,
    ) -> dict:
        """Analyze tempo/key, transcribe melody/chords/drums to MIDI, or run ITU-R BS.1770 LUFS/True Peak/stereo master analysis."""
        return _dispatch(fns, _AUDIO_MAP, action, params)

    # 21. Export & project save
    _EXPORT_MAP = {
        "midi": "fl_export_midi",
        "wav": "fl_export_wav",
        "save_project": "fl_save_project",
    }

    @mcp.tool(annotations={"title": "Export MIDI / WAV (with master analysis) and save project", **_WR})
    def fl_export(
        action: Annotated[Literal["midi", "wav", "save_project"], Field(description="Export/save action.")],
        params: Annotated[dict[str, Any] | None, Field(description="wav={'output_path','genre','song_mode','analyze'} | midi={'bpm','tracks','filename'}.")] = None,
    ) -> dict:
        """Export multi-track MIDI, export WAV in SONG mode with LUFS/True Peak mastering analysis, or save the FL project (Ctrl+S)."""
        return _dispatch(fns, _EXPORT_MAP, action, params)

    # 22. Visual debugging & bounded UI automation
    _UI_MAP = {
        "screenshot": "fl_screenshot",
        "send_keys": "fl_send_keys",
        "click": "fl_click_ui",
        "type_text": "fl_type_text",
    }

    @mcp.tool(annotations={"title": "FL Studio screenshot and bounded keyboard/mouse UI helpers", **_WR})
    def fl_ui(
        action: Annotated[Literal["screenshot", "send_keys", "click", "type_text"], Field(description="UI helper action.")],
        params: Annotated[dict[str, Any] | None, Field(description="Params: screenshot={'whole_screen','region'}, send_keys={'keys'}, click={'x','y'}, type_text={'text','press_enter'}.")] = None,
    ) -> dict:
        """Capture FL Studio window screenshots or send bounded keyboard shortcuts, text, or window-safe clicks."""
        return _dispatch(fns, _UI_MAP, action, params)
