"""Genre beat-production workspace templates (pure data + planning logic).

Trial-safe and OS-agnostic: defines BPM, recommended key/scale, mixer track
names/colors, bus grouping (Drum Bus + Melody Bus), Kick->808 sidechain pair,
and recommended starter instruments/effects per genre.
"""
from __future__ import annotations

BEAT_TEMPLATES: dict[str, dict] = {
    "trap": {
        "label": "Dark / Modern Trap",
        "default_bpm": 134.0,
        "bpm_range": [126, 150],
        "suggested_scales": ["F minor", "C# minor", "G minor", "D minor"],
        "mixer_layout": [
            {"track": 1, "name": "Kick", "color": "red", "bus": 10},
            {"track": 2, "name": "Snare / Clap", "color": "orange", "bus": 10},
            {"track": 3, "name": "Hi-Hat", "color": "yellow", "bus": 10},
            {"track": 4, "name": "Open Hat / Perc", "color": "yellow", "bus": 10},
            {"track": 5, "name": "808 Bass", "color": "purple", "bus": None},
            {"track": 6, "name": "Melody Lead", "color": "blue", "bus": 11},
            {"track": 7, "name": "Counter / Bell", "color": "cyan", "bus": 11},
            {"track": 8, "name": "Pad / Atmosphere", "color": "teal", "bus": 11},
            {"track": 10, "name": "DRUM BUS", "color": "red", "bus": 0},
            {"track": 11, "name": "MELODY BUS", "color": "blue", "bus": 0},
        ],
        "sidechain": {"source_track": 1, "target_track": 5},
        "starter_instruments": ["FLEX", "Sytrus"],
        "starter_fx": {
            "5": ["Fruity Fast Dist", "Fruity Limiter"],
            "10": ["Fruity Soft Clipper"],
            "11": ["Fruity Parametric EQ 2", "Fruity Reeverb 2"],
            "0": ["Fruity Soft Clipper", "Fruity Limiter"],
        },
    },
    "drill": {
        "label": "UK / NY Drill",
        "default_bpm": 142.0,
        "bpm_range": [138, 146],
        "suggested_scales": ["C minor", "F# minor", "A minor", "E minor"],
        "mixer_layout": [
            {"track": 1, "name": "Kick", "color": "red", "bus": 10},
            {"track": 2, "name": "Snare / Counter", "color": "orange", "bus": 10},
            {"track": 3, "name": "Drill Hats", "color": "yellow", "bus": 10},
            {"track": 4, "name": "Perc / Rim", "color": "yellow", "bus": 10},
            {"track": 5, "name": "Sliding 808", "color": "purple", "bus": None},
            {"track": 6, "name": "Dark Piano / Strings", "color": "blue", "bus": 11},
            {"track": 7, "name": "Vocal Chop / Bell", "color": "cyan", "bus": 11},
            {"track": 10, "name": "DRUM BUS", "color": "red", "bus": 0},
            {"track": 11, "name": "MELODY BUS", "color": "blue", "bus": 0},
        ],
        "sidechain": {"source_track": 1, "target_track": 5},
        "starter_instruments": ["FL Keys", "FLEX"],
        "starter_fx": {
            "5": ["Fruity Blood Overdrive", "Fruity Limiter"],
            "10": ["Fruity Soft Clipper"],
            "11": ["Fruity Parametric EQ 2", "Fruity Reeverb 2"],
            "0": ["Fruity Soft Clipper"],
        },
    },
    "boombap": {
        "label": "Classic Boom Bap",
        "default_bpm": 90.0,
        "bpm_range": [84, 96],
        "suggested_scales": ["D minor", "A minor", "E minor", "G minor"],
        "mixer_layout": [
            {"track": 1, "name": "Kick", "color": "red", "bus": 10},
            {"track": 2, "name": "Snare", "color": "orange", "bus": 10},
            {"track": 3, "name": "Hi-Hat", "color": "yellow", "bus": 10},
            {"track": 4, "name": "Perc / Breaks", "color": "yellow", "bus": 10},
            {"track": 5, "name": "Bass", "color": "purple", "bus": None},
            {"track": 6, "name": "Chords / Rhodes", "color": "blue", "bus": 11},
            {"track": 7, "name": "Sample / Horn", "color": "cyan", "bus": 11},
            {"track": 10, "name": "DRUM BUS", "color": "red", "bus": 0},
            {"track": 11, "name": "MELODY BUS", "color": "blue", "bus": 0},
        ],
        "sidechain": {"source_track": 1, "target_track": 5},
        "starter_instruments": ["FL Keys", "FLEX"],
        "starter_fx": {
            "10": ["Fruity Limiter"],
            "11": ["Fruity Parametric EQ 2", "Fruity Delay 3"],
            "0": ["Fruity Limiter"],
        },
    },
    "lofi": {
        "label": "Lo-Fi Chillhop",
        "default_bpm": 78.0,
        "bpm_range": [70, 86],
        "suggested_scales": ["C major", "F major", "A minor", "D Dorian"],
        "mixer_layout": [
            {"track": 1, "name": "Soft Kick", "color": "red", "bus": 10},
            {"track": 2, "name": "Snare / Rim", "color": "orange", "bus": 10},
            {"track": 3, "name": "Shaker / Hat", "color": "yellow", "bus": 10},
            {"track": 5, "name": "Warm Sub", "color": "purple", "bus": None},
            {"track": 6, "name": "Rhodes / Keys", "color": "blue", "bus": 11},
            {"track": 7, "name": "Guitar / Pluck", "color": "cyan", "bus": 11},
            {"track": 8, "name": "Vinyl / Ambience", "color": "teal", "bus": 11},
            {"track": 10, "name": "DRUM BUS", "color": "red", "bus": 0},
            {"track": 11, "name": "MELODY BUS", "color": "blue", "bus": 0},
        ],
        "sidechain": {"source_track": 1, "target_track": 5},
        "starter_instruments": ["FL Keys", "FLEX"],
        "starter_fx": {
            "11": ["Fruity Parametric EQ 2", "Fruity Reeverb 2"],
            "0": ["Fruity Soft Clipper"],
        },
    },
    "afro": {
        "label": "Afrobeats / Afrotrap",
        "default_bpm": 104.0,
        "bpm_range": [96, 114],
        "suggested_scales": ["G minor", "C minor", "A minor", "D minor"],
        "mixer_layout": [
            {"track": 1, "name": "Kick", "color": "red", "bus": 10},
            {"track": 2, "name": "Rim / Snare", "color": "orange", "bus": 10},
            {"track": 3, "name": "Shaker / Hat", "color": "yellow", "bus": 10},
            {"track": 4, "name": "Log Drum / Perc", "color": "yellow", "bus": 10},
            {"track": 5, "name": "Sub Bass", "color": "purple", "bus": None},
            {"track": 6, "name": "Pluck / Guitar", "color": "blue", "bus": 11},
            {"track": 7, "name": "Pad / Vox", "color": "cyan", "bus": 11},
            {"track": 10, "name": "DRUM BUS", "color": "red", "bus": 0},
            {"track": 11, "name": "MELODY BUS", "color": "blue", "bus": 0},
        ],
        "sidechain": {"source_track": 1, "target_track": 5},
        "starter_instruments": ["FLEX", "Sytrus"],
        "starter_fx": {
            "10": ["Fruity Limiter"],
            "11": ["Fruity Parametric EQ 2", "Fruity Reeverb 2", "Fruity Delay 3"],
            "0": ["Fruity Limiter"],
        },
    },
}


def get_template(genre: str) -> dict | None:
    return BEAT_TEMPLATES.get((genre or "").strip().lower())


def list_templates() -> dict:
    return {
        key: {
            "label": tpl["label"],
            "default_bpm": tpl["default_bpm"],
            "bpm_range": tpl["bpm_range"],
            "suggested_scales": tpl["suggested_scales"],
            "tracks": len(tpl["mixer_layout"]),
            "starter_instruments": tpl["starter_instruments"],
        }
        for key, tpl in BEAT_TEMPLATES.items()
    }
