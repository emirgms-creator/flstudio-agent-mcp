"""Tests for zero-drift binary `.flp` arrangement template generation."""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from fl_studio_mcp.music import flp_templates as flpt


def _make_synthetic_empty_flp(ppq: int = 96, num_tracks: int = 10) -> bytes:
    """Create a minimal valid FL Studio `.flp` buffer for offline unit tests."""
    events: list[tuple[int, object]] = [
        (flpt.EID_FINE_TEMPO, 140000),
        (flpt.EID_ARRANGEMENT_NEW, 0),
        (flpt.EID_ARRANGEMENT_NAME, ("Arrangement\x00").encode("utf-16-le")),
        (36, 0),
        (flpt.EID_PL_ITEMS, b""),
    ]
    for i in range(1, num_tracks + 1):
        events.append((flpt.EID_PL_TRACK_INFO, struct.pack("<I", i) + b"\x00" * 12))
        events.append((43, 0))
    return flpt.serialize_flp_events((0, 1, ppq), events)


def test_pack_pl_item_exact_80_byte_layout() -> None:
    raw = flpt.pack_pl_item(
        position_ticks=3072,   # Bar 9 at PPQ=96 (8 * 384)
        length_ticks=1536,     # 4 bars
        pattern_index=4,       # 808_BASS
        track_1based=4,        # Track 4 -> 500 - 4 = 496
        unique_id=105,
    )
    assert len(raw) == 80
    pos, base, item_idx, length, track_idx = struct.unpack_from("<iHHII", raw, 0)
    assert pos == 3072
    assert base == 0x5000
    assert item_idx == 0x5004
    assert length == 1536
    assert track_idx == 496
    start_off, end_off, uid, flag1 = struct.unpack_from("<iiII", raw, 24)
    assert start_off == 0
    assert end_off == 1536
    assert uid == 105
    assert flag1 == 1
    (scale,) = struct.unpack_from("<d", raw, 64)
    assert scale == pytest.approx(1.0)


@pytest.mark.parametrize("genre", ["trap", "drill", "boombap", "lofi", "afro"])
def test_generate_genre_flp_roundtrip(tmp_path: Path, genre: str) -> None:
    base_flp = tmp_path / "Empty.flp"
    base_flp.write_bytes(_make_synthetic_empty_flp(ppq=96, num_tracks=12))

    out_flp = tmp_path / f"{genre}.flp"
    res = flpt.generate_genre_flp(genre, output_path=out_flp, base_flp=base_flp)
    assert res["ok"] is True
    assert out_flp.is_file()

    (fmt, nch, ppq), events = flpt.parse_flp_events(out_flp.read_bytes())
    assert ppq == 96

    # Check fine tempo
    tempos = [v for eid, v in events if eid == flpt.EID_FINE_TEMPO]
    assert tempos == [int(round(res["bpm"] * 1000))]

    # Check named patterns
    pat_names = [
        v.decode("utf-16-le").rstrip("\x00")
        for eid, v in events
        if eid == flpt.EID_PATTERN_NAME
    ]
    assert pat_names == [p["name"] for p in res["patterns"]]
    assert len(pat_names) == 7

    # Check exact 80-byte Playlist clips (zero alignment drift)
    pl_blobs = [v for eid, v in events if eid == flpt.EID_PL_ITEMS]
    assert len(pl_blobs) == 1
    blob = pl_blobs[0]
    assert len(blob) == res["clip_count"] * 80

    ticks_per_bar = 4 * ppq
    for i in range(0, len(blob), 80):
        pos, base, item_idx, length, track_idx = struct.unpack_from("<iHHII", blob, i)
        assert base == 0x5000
        assert 1 <= (item_idx - 0x5000) <= 7
        assert pos >= 0
        assert pos % ticks_per_bar == 0, "Every clip must sit on an exact bar boundary"
        assert length > 0 and length % ticks_per_bar == 0
        assert 1 <= (500 - track_idx) <= 7

    # Check section markers
    marker_names = [
        v.decode("utf-16-le").rstrip("\x00")
        for eid, v in events
        if eid == flpt.EID_TIME_MARKER_NAME
    ]
    assert len(marker_names) == res["marker_count"]
    assert marker_names[0] == "INTRO"

    # Check Playlist track names
    tr_names = [
        v.decode("utf-16-le").rstrip("\x00")
        for eid, v in events
        if eid == flpt.EID_PL_TRACK_NAME
    ]
    assert len(tr_names) == 7


def test_install_all_genre_templates(tmp_path: Path) -> None:
    base_flp = tmp_path / "Empty.flp"
    base_flp.write_bytes(_make_synthetic_empty_flp(ppq=96, num_tracks=12))
    out_dir = tmp_path / "FLStudioMCP"

    res = flpt.install_all_genre_templates(target_dir=out_dir, base_flp=base_flp)
    assert res["ok"] is True
    assert len(res["installed"]) == 5
    for item in res["installed"]:
        assert Path(item["output_path"]).is_file()
