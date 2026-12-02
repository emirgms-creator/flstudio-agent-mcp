"""Zero-drift FL Studio (.flp) binary template generator.

Eliminates mouse-click Playlist alignment issues by generating native FL Studio
`.flp` project files with sub-tick exact:
  - BPM (`eid=156`, fine tempo = BPM * 1000)
  - Named Patterns (`eid=65` + `eid=193`)
  - Grid-locked Playlist clips (`eid=233`, 80-byte FL Studio 2024+/2026 PLItem structs)
  - Named Playlist tracks (`eid=238` / `eid=239`)
  - Section timeline markers (`eid=148` + `eid=205`: INTRO, HOOK 1, VERSE 1, etc.)

Instead of shipping third-party binaries in the repository, this module locates
the user's locally installed FL Studio `Empty.flp` base template (Windows or
macOS) and patches its binary event stream cleanly.
"""
from __future__ import annotations

import glob
import os
import struct
import sys
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# FLP binary constants & encoding helpers
# ---------------------------------------------------------------------------

_FLHD_MAGIC = b"FLhd"
_FLDT_MAGIC = b"FLdt"

EID_PATTERN_SELECT = 65
EID_ARRANGEMENT_NEW = 99
EID_TIME_MARKER_POS = 148
EID_FINE_TEMPO = 156
EID_PATTERN_NAME = 193
EID_TIME_MARKER_NAME = 205
EID_PL_ITEMS = 233
EID_PL_TRACK_INFO = 238
EID_PL_TRACK_NAME = 239
EID_ARRANGEMENT_NAME = 241

# Verified from FL Studio 2026 (24.2.99.4720) native templates
_PL_PATTERN_BASE = 0x5000
_PL_MAX_TRACKS = 500
_PL_ITEM_SIZE = 80


def _encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _encode_utf16(text: str) -> bytes:
    return (text + "\x00").encode("utf-16-le")


def parse_flp_events(data: bytes) -> tuple[tuple[int, int, int], list[tuple[int, Any]]]:
    """Parse an FLP file into `((fmt, nch, ppq), [(eid, value), ...])`."""
    if len(data) < 22 or data[:4] != _FLHD_MAGIC:
        raise ValueError("Invalid FLP header (missing FLhd).")
    _magic, hlen, fmt, nch, ppq = struct.unpack("<4sIHHH", data[:14])
    data_offset = 8 + hlen
    dmagic, dlen = struct.unpack("<4sI", data[data_offset : data_offset + 8])
    if dmagic != _FLDT_MAGIC:
        raise ValueError("Invalid FLP data chunk (missing FLdt).")

    pos = data_offset + 8
    end = pos + dlen
    events: list[tuple[int, Any]] = []
    while pos < end:
        eid = data[pos]
        pos += 1
        if eid < 64:
            val: Any = data[pos]
            pos += 1
        elif eid < 128:
            val = struct.unpack("<H", data[pos : pos + 2])[0]
            pos += 2
        elif eid < 192:
            val = struct.unpack("<I", data[pos : pos + 4])[0]
            pos += 4
        else:
            length = 0
            shift = 0
            while True:
                b = data[pos]
                pos += 1
                length |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
            val = data[pos : pos + length]
            pos += length
        events.append((eid, val))
    return (fmt, nch, ppq), events


def serialize_flp_events(header: tuple[int, int, int], events: list[tuple[int, Any]]) -> bytes:
    """Serialize `((fmt, nch, ppq), events)` back into a valid `.flp` byte buffer."""
    fmt, nch, ppq = header
    body = bytearray()
    for eid, val in events:
        body.append(eid)
        if eid < 64:
            body.append(int(val) & 0xFF)
        elif eid < 128:
            body.extend(struct.pack("<H", int(val) & 0xFFFF))
        elif eid < 192:
            body.extend(struct.pack("<I", int(val) & 0xFFFFFFFF))
        else:
            raw = bytes(val)
            body.extend(_encode_varint(len(raw)))
            body.extend(raw)

    hdr = struct.pack("<4sIHHH", _FLHD_MAGIC, 6, fmt, nch, ppq)
    dt = struct.pack("<4sI", _FLDT_MAGIC, len(body))
    return hdr + dt + bytes(body)


def pack_pl_item(
    *,
    position_ticks: int,
    length_ticks: int,
    pattern_index: int,
    track_1based: int,
    unique_id: int,
) -> bytes:
    """Pack one 80-byte FL Studio 2024+/2026 Playlist pattern clip (`eid=233`)."""
    if pattern_index < 1 or pattern_index > 999:
        raise ValueError(f"pattern_index must be 1..999, got {pattern_index}")
    if track_1based < 1 or track_1based > _PL_MAX_TRACKS:
        raise ValueError(f"track_1based must be 1..{_PL_MAX_TRACKS}, got {track_1based}")

    item_index = _PL_PATTERN_BASE + int(pattern_index)
    track_idx = _PL_MAX_TRACKS - int(track_1based)

    # Exact 80-byte layout verified from FL Studio 2026 native templates:
    #  0..3  : position (int32 ticks)
    #  4..5  : pattern_base (uint16 = 0x5000)
    #  6..7  : item_index (uint16 = 0x5000 + pattern_index)
    #  8..11 : length (uint32 ticks)
    # 12..15 : track_index (uint32 = 500 - track_1based)
    # 16..23 : flags / defaults (0x0078, 0x0040, 0x6440, 0x8080)
    # 24..27 : start_offset (int32 = 0)
    # 28..31 : end_offset (int32 = length_ticks)
    # 32..35 : unique_id (uint32)
    # 36..63 : reserved zeros (28 bytes; dword at 36 = 1)
    # 64..71 : scale / time-stretch double = 1.0
    # 72..79 : trailing zeros (8 bytes)
    buf = bytearray(_PL_ITEM_SIZE)
    struct.pack_into(
        "<iHHI I HHHH ii II",
        buf,
        0,
        int(position_ticks),
        _PL_PATTERN_BASE,
        item_index,
        int(length_ticks),
        track_idx,
        0x0078,
        0x0040,
        0x6440,
        0x8080,
        0,
        int(length_ticks),
        int(unique_id),
        1,
    )
    struct.pack_into("<d", buf, 64, 1.0)
    return bytes(buf)


# ---------------------------------------------------------------------------
# Built-in grid-locked genre arrangement blueprints
# ---------------------------------------------------------------------------

# Standard 7-pattern layout shared across genres so AI assistants always know
# which pattern & Playlist track owns which musical element:
#   Pattern 1 / Track 1 : MELODY_MAIN
#   Pattern 2 / Track 2 : MELODY_COUNTER
#   Pattern 3 / Track 3 : PAD_ATMOS
#   Pattern 4 / Track 4 : 808_BASS
#   Pattern 5 / Track 5 : DRUMS_MAIN
#   Pattern 6 / Track 6 : DRUMS_VAR
#   Pattern 7 / Track 7 : FX_TRANSITIONS

_STANDARD_PATTERNS: list[tuple[int, str]] = [
    (1, "MELODY_MAIN"),
    (2, "MELODY_COUNTER"),
    (3, "PAD_ATMOS"),
    (4, "808_BASS"),
    (5, "DRUMS_MAIN"),
    (6, "DRUMS_VAR"),
    (7, "FX_TRANSITIONS"),
]

_STANDARD_TRACK_NAMES: dict[int, str] = {
    1: "Melody Main",
    2: "Counter / Bell",
    3: "Pad / Atmos",
    4: "808 / Bass",
    5: "Drums Main",
    6: "Drums Var / Perc",
    7: "FX / Transitions",
}


def _clips_for_bars(
    pattern: int,
    track: int,
    bar_ranges: list[tuple[int, int]],
    clip_bars: int = 4,
) -> list[dict[str, Any]]:
    """Expand inclusive-start, exclusive-end bar ranges into exact grid-locked clips."""
    out: list[dict[str, Any]] = []
    for start_bar, end_bar in bar_ranges:
        b = start_bar
        while b < end_bar:
            length = min(clip_bars, end_bar - b)
            out.append({
                "pattern": pattern,
                "track": track,
                "start_bar": b,
                "length_bars": length,
            })
            b += length
    return out


ARRANGEMENT_TEMPLATES: dict[str, dict[str, Any]] = {
    "trap": {
        "label": "Dark / Modern Trap (64 Bars)",
        "default_bpm": 134.0,
        "total_bars": 64,
        "patterns": _STANDARD_PATTERNS,
        "track_names": _STANDARD_TRACK_NAMES,
        "markers": [
            {"bar": 1, "name": "INTRO"},
            {"bar": 9, "name": "HOOK 1"},
            {"bar": 25, "name": "VERSE 1"},
            {"bar": 41, "name": "HOOK 2"},
            {"bar": 57, "name": "OUTRO"},
        ],
        "clips": (
            _clips_for_bars(1, 1, [(1, 65)], 4)                 # Melody throughout
            + _clips_for_bars(2, 2, [(9, 25), (41, 57)], 4)     # Counter melody on Hooks
            + _clips_for_bars(3, 3, [(1, 9), (25, 33), (57, 65)], 4)  # Pad on Intro/Verse1/Outro
            + _clips_for_bars(4, 4, [(9, 25), (29, 57)], 4)     # 808 on Hooks + Verse
            + _clips_for_bars(5, 5, [(9, 25), (25, 57)], 4)     # Main drums
            + _clips_for_bars(6, 6, [(17, 25), (49, 57)], 4)    # Drum variation 2nd half of Hooks
            + _clips_for_bars(7, 7, [(5, 9), (37, 41)], 4)      # Risers before Hooks
        ),
    },
    "drill": {
        "label": "UK / NY Drill (64 Bars)",
        "default_bpm": 142.0,
        "total_bars": 64,
        "patterns": _STANDARD_PATTERNS,
        "track_names": {
            **_STANDARD_TRACK_NAMES,
            4: "Sliding 808",
            5: "Drill Drums",
            6: "Counter Snare / Perc",
        },
        "markers": [
            {"bar": 1, "name": "INTRO"},
            {"bar": 9, "name": "DROP / HOOK 1"},
            {"bar": 25, "name": "VERSE 1"},
            {"bar": 41, "name": "DROP / HOOK 2"},
            {"bar": 57, "name": "OUTRO"},
        ],
        "clips": (
            _clips_for_bars(1, 1, [(1, 65)], 4)
            + _clips_for_bars(2, 2, [(9, 25), (41, 57)], 4)
            + _clips_for_bars(3, 3, [(1, 9), (57, 65)], 4)
            + _clips_for_bars(4, 4, [(9, 25), (29, 57)], 4)
            + _clips_for_bars(5, 5, [(9, 25), (25, 57)], 4)
            + _clips_for_bars(6, 6, [(13, 25), (45, 57)], 4)
            + _clips_for_bars(7, 7, [(5, 9), (37, 41)], 4)
        ),
    },
    "boombap": {
        "label": "Classic Boom Bap (48 Bars)",
        "default_bpm": 90.0,
        "total_bars": 48,
        "patterns": _STANDARD_PATTERNS,
        "track_names": {
            **_STANDARD_TRACK_NAMES,
            1: "Chords / Sample",
            4: "Boom Bap Bass",
        },
        "markers": [
            {"bar": 1, "name": "INTRO"},
            {"bar": 5, "name": "VERSE 1"},
            {"bar": 21, "name": "HOOK"},
            {"bar": 29, "name": "VERSE 2"},
            {"bar": 45, "name": "OUTRO"},
        ],
        "clips": (
            _clips_for_bars(1, 1, [(1, 49)], 4)
            + _clips_for_bars(2, 2, [(21, 29)], 4)
            + _clips_for_bars(3, 3, [(1, 5), (21, 29), (45, 49)], 4)
            + _clips_for_bars(4, 4, [(5, 45)], 4)
            + _clips_for_bars(5, 5, [(5, 45)], 4)
            + _clips_for_bars(6, 6, [(21, 29)], 4)
            + _clips_for_bars(7, 7, [(17, 21)], 4)
        ),
    },
    "lofi": {
        "label": "Lo-Fi Chillhop (48 Bars)",
        "default_bpm": 78.0,
        "total_bars": 48,
        "patterns": _STANDARD_PATTERNS,
        "track_names": {
            **_STANDARD_TRACK_NAMES,
            1: "Rhodes / Chords",
            2: "Guitar / Pluck",
            3: "Vinyl / Ambience",
            4: "Warm Sub",
        },
        "markers": [
            {"bar": 1, "name": "INTRO"},
            {"bar": 9, "name": "SECTION A"},
            {"bar": 25, "name": "BRIDGE"},
            {"bar": 33, "name": "SECTION B"},
        ],
        "clips": (
            _clips_for_bars(1, 1, [(1, 49)], 4)
            + _clips_for_bars(2, 2, [(17, 25), (33, 49)], 4)
            + _clips_for_bars(3, 3, [(1, 49)], 4)
            + _clips_for_bars(4, 4, [(9, 25), (33, 49)], 4)
            + _clips_for_bars(5, 5, [(9, 25), (33, 45)], 4)
            + _clips_for_bars(6, 6, [(37, 45)], 4)
        ),
    },
    "afro": {
        "label": "Afrobeats / Afrotrap (64 Bars)",
        "default_bpm": 104.0,
        "total_bars": 64,
        "patterns": _STANDARD_PATTERNS,
        "track_names": {
            **_STANDARD_TRACK_NAMES,
            1: "Pluck / Guitar",
            4: "Log Drum / Sub",
            6: "Shaker / Perc",
        },
        "markers": [
            {"bar": 1, "name": "INTRO"},
            {"bar": 9, "name": "HOOK 1"},
            {"bar": 25, "name": "VERSE 1"},
            {"bar": 41, "name": "HOOK 2"},
            {"bar": 57, "name": "OUTRO"},
        ],
        "clips": (
            _clips_for_bars(1, 1, [(1, 65)], 4)
            + _clips_for_bars(2, 2, [(9, 25), (41, 57)], 4)
            + _clips_for_bars(3, 3, [(1, 9), (25, 33), (57, 65)], 4)
            + _clips_for_bars(4, 4, [(9, 25), (29, 57)], 4)
            + _clips_for_bars(5, 5, [(9, 57)], 4)
            + _clips_for_bars(6, 6, [(5, 57)], 4)
            + _clips_for_bars(7, 7, [(5, 9), (37, 41)], 4)
        ),
    },
}


# ---------------------------------------------------------------------------
# Base Empty.flp discovery & user Templates directory
# ---------------------------------------------------------------------------

def find_base_empty_flp() -> Optional[Path]:
    """Locate FL Studio's native `Empty.flp` template on Windows or macOS."""
    candidates: list[str] = []
    if sys.platform == "win32":
        candidates.extend(sorted(
            glob.glob(r"C:\Program Files\Image-Line\FL Studio*\Data\Templates\Minimal\Empty\Empty.flp"),
            reverse=True,
        ))
        candidates.extend(sorted(
            glob.glob(r"C:\Program Files\Image-Line\FL Studio*\Data\Templates\Empty\Empty.flp"),
            reverse=True,
        ))
    elif sys.platform == "darwin":
        candidates.extend(sorted(
            glob.glob("/Applications/FL Studio*.app/Contents/Resources/FL/Data/Templates/Minimal/Empty/Empty.flp"),
            reverse=True,
        ))
        candidates.extend(sorted(
            glob.glob("/Applications/FL Studio*.app/Contents/Resources/FL/Data/Templates/Empty/Empty.flp"),
            reverse=True,
        ))

    for c in candidates:
        p = Path(c)
        if p.is_file():
            return p
    return None


def default_user_templates_dir() -> Path:
    """Return FL Studio's user Templates subfolder `FLStudioMCP`."""
    return Path.home() / "Documents" / "Image-Line" / "FL Studio" / "Projects" / "Templates" / "FLStudioMCP"


# ---------------------------------------------------------------------------
# Core .flp patcher
# ---------------------------------------------------------------------------

def build_flp_bytes(
    base_flp_bytes: bytes,
    *,
    bpm: float,
    patterns: list[tuple[int, str]],
    track_names: dict[int, str],
    clips: list[dict[str, Any]],
    markers: list[dict[str, Any]],
) -> bytes:
    """Patch a base FL Studio `Empty.flp` byte buffer with exact grid-locked arrangement."""
    header, events = parse_flp_events(base_flp_bytes)
    _fmt, _nch, ppq = header
    ticks_per_bar = 4 * ppq

    # Build packed Playlist clips (`eid=233`)
    pl_blob = bytearray()
    for uid, clip in enumerate(clips, start=101):
        start_bar = float(clip["start_bar"])
        length_bars = float(clip.get("length_bars", 4.0))
        pos_ticks = int(round((start_bar - 1.0) * ticks_per_bar))
        len_ticks = int(round(length_bars * ticks_per_bar))
        pl_blob.extend(
            pack_pl_item(
                position_ticks=pos_ticks,
                length_ticks=len_ticks,
                pattern_index=int(clip["pattern"]),
                track_1based=int(clip["track"]),
                unique_id=uid,
            )
        )

    out_events: list[tuple[int, Any]] = []
    tempo_set = False
    patterns_inserted = False
    pl_track_counter = 0
    pending_track_name: Optional[str] = None

    for eid, val in events:
        # 1. Update fine tempo
        if eid == EID_FINE_TEMPO and not tempo_set:
            out_events.append((EID_FINE_TEMPO, int(round(float(bpm) * 1000.0))))
            tempo_set = True
            continue

        # 2. Insert named patterns right before the Arrangement section (`eid=99`)
        if eid == EID_ARRANGEMENT_NEW and not patterns_inserted:
            for pat_idx, pat_name in patterns:
                out_events.append((EID_PATTERN_SELECT, int(pat_idx)))
                out_events.append((EID_PATTERN_NAME, _encode_utf16(pat_name)))
            patterns_inserted = True
            out_events.append((eid, val))
            continue

        # 3. Replace Playlist clips (`eid=233`) and insert section markers right after
        if eid == EID_PL_ITEMS:
            out_events.append((EID_PL_ITEMS, bytes(pl_blob)))
            for m in markers:
                m_bar = float(m["bar"])
                m_ticks = int(round((m_bar - 1.0) * ticks_per_bar))
                out_events.append((EID_TIME_MARKER_POS, m_ticks))
                out_events.append((EID_TIME_MARKER_NAME, _encode_utf16(str(m["name"]))))
            continue

        # 4. Name Playlist tracks (`eid=238` followed by `eid=43`, then insert `eid=239`)
        if eid == EID_PL_TRACK_INFO:
            pl_track_counter += 1
            pending_track_name = track_names.get(pl_track_counter)
            out_events.append((eid, val))
            continue

        if eid == 43 and pending_track_name is not None:
            out_events.append((eid, val))
            out_events.append((EID_PL_TRACK_NAME, _encode_utf16(pending_track_name)))
            pending_track_name = None
            continue

        out_events.append((eid, val))

    return serialize_flp_events(header, out_events)


def generate_genre_flp(
    genre: str,
    *,
    output_path: Optional[Path | str] = None,
    bpm: Optional[float] = None,
    custom_clips: Optional[list[dict[str, Any]]] = None,
    custom_markers: Optional[list[dict[str, Any]]] = None,
    base_flp: Optional[Path | str] = None,
) -> dict[str, Any]:
    """Generate a grid-locked `.flp` template file for `genre` on disk."""
    key = (genre or "").strip().lower()
    tpl = ARRANGEMENT_TEMPLATES.get(key)
    if not tpl:
        return {
            "ok": False,
            "error": f"Unknown genre {genre!r}. Valid genres: {sorted(ARRANGEMENT_TEMPLATES)}",
        }

    base_path = Path(base_flp) if base_flp else find_base_empty_flp()
    if not base_path or not base_path.is_file():
        return {
            "ok": False,
            "error": (
                "Could not locate FL Studio's native Empty.flp base template. "
                "Pass `base_flp` explicitly or ensure FL Studio is installed."
            ),
        }

    target_bpm = float(bpm) if bpm is not None else float(tpl["default_bpm"])
    clips = custom_clips if custom_clips is not None else tpl["clips"]
    markers = custom_markers if custom_markers is not None else tpl["markers"]

    flp_bytes = build_flp_bytes(
        base_path.read_bytes(),
        bpm=target_bpm,
        patterns=tpl["patterns"],
        track_names=tpl["track_names"],
        clips=clips,
        markers=markers,
    )

    if output_path is None:
        out_dir = default_user_templates_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"FLStudioMCP_{key}_{int(round(target_bpm))}bpm.flp"
    else:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)

    out_file.write_bytes(flp_bytes)
    return {
        "ok": True,
        "genre": key,
        "label": tpl["label"],
        "bpm": target_bpm,
        "total_bars": tpl["total_bars"],
        "output_path": str(out_file),
        "base_flp": str(base_path),
        "patterns": [{"index": idx, "name": name} for idx, name in tpl["patterns"]],
        "track_names": tpl["track_names"],
        "clip_count": len(clips),
        "marker_count": len(markers),
    }


def install_all_genre_templates(
    target_dir: Optional[Path | str] = None,
    base_flp: Optional[Path | str] = None,
) -> dict[str, Any]:
    """Generate all 5 genre `.flp` templates into `target_dir` (defaults to FL Studio's Templates folder)."""
    out_dir = Path(target_dir) if target_dir else default_user_templates_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    errors: list[str] = []
    for key, tpl in ARRANGEMENT_TEMPLATES.items():
        bpm = int(round(float(tpl["default_bpm"])))
        out_file = out_dir / f"FLStudioMCP_{key}_{bpm}bpm.flp"
        res = generate_genre_flp(key, output_path=out_file, base_flp=base_flp)
        if res.get("ok"):
            results.append(res)
        else:
            errors.append(f"{key}: {res.get('error')}")

    return {
        "ok": len(errors) == 0,
        "directory": str(out_dir),
        "installed": results,
        "errors": errors,
    }


def open_flp_in_fl_studio(flp_path: Path | str) -> dict[str, Any]:
    """Launch a `.flp` file with the OS default handler (FL Studio)."""
    p = Path(flp_path)
    if not p.is_file():
        return {"ok": False, "error": f"File not found: {p}"}
    try:
        if sys.platform == "win32":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", str(p)])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(p)])
        return {"ok": True, "opened": str(p)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
