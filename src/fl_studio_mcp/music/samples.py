"""Sample & drum-kit discovery on disk (version-agnostic across FL Studio releases).

Scans FL Studio's stock Packs (Drums, Instruments, Legacy, Loops) across any
installed FL Studio version plus optional user sample directories from
`FLSTUDIO_MCP_SAMPLE_DIRS` or explicit `custom_dirs`. Pure filesystem logic.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".aif", ".aiff"}

ROLES = (
    "808",
    "kick",
    "snare",
    "clap",
    "closed_hat",
    "open_hat",
    "perc",
    "cymbal",
    "tom",
    "fx",
    "loop",
    "one_shot",
)


def default_sample_dirs() -> list[Path]:
    """Return existing stock FL Studio Packs + user audio directories (newest FL first)."""
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        try:
            if p.is_dir():
                key = str(p.resolve()).lower()
                if key not in seen:
                    seen.add(key)
                    dirs.append(p.resolve())
        except OSError:
            pass

    # 1. Explicit env var directories (highest priority)
    env_dirs = os.environ.get("FLSTUDIO_MCP_SAMPLE_DIRS", "")
    for raw in env_dirs.split(os.pathsep):
        raw = raw.strip()
        if raw:
            _add(Path(raw).expanduser())

    # 2. User FL Studio Audio / Recorded / Sliced Beats
    home = Path.home()
    for sub in (
        home / "Documents" / "Image-Line" / "FL Studio" / "Audio",
        home / "Documents" / "Image-Line" / "Data",
    ):
        _add(sub)

    # 3. Stock FL Studio Packs (version-agnostic: FL Studio 2024, 2025, 2026, 2027, ...)
    if sys.platform == "win32":
        for root_str in (
            os.environ.get("PROGRAMFILES", r"C:\Program Files"),
            os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        ):
            il_root = Path(root_str) / "Image-Line"
            if il_root.is_dir():
                fl_dirs = sorted(
                    [d for d in il_root.iterdir() if d.is_dir() and d.name.lower().startswith("fl studio")],
                    key=lambda d: d.name,
                    reverse=True,
                )
                for fl_dir in fl_dirs:
                    _add(fl_dir / "Data" / "Patches" / "Packs" / "Drums")
                    _add(fl_dir / "Data" / "Patches" / "Packs" / "Loops")
                    _add(fl_dir / "Data" / "Patches" / "Packs" / "SFX")
    elif sys.platform == "darwin":
        apps = Path("/Applications")
        if apps.is_dir():
            fl_apps = sorted(
                [d for d in apps.iterdir() if d.is_dir() and d.name.lower().startswith("fl studio")],
                key=lambda d: d.name,
                reverse=True,
            )
            for app in fl_apps:
                packs = app / "Contents" / "Resources" / "FL" / "Data" / "Patches" / "Packs"
                _add(packs / "Drums")
                _add(packs / "Loops")
                _add(packs / "SFX")

    return dirs


def classify_sample_role(path: Path) -> str:
    """Infer drum/sample role from filename and parent folder names."""
    text = f"{path.parent.name} {path.stem}".lower().replace("-", " ").replace("_", " ")
    if "808" in text or "sub bass" in text or "subbass" in text:
        if "kick" in text and "long" not in text and "bass" not in text:
            return "kick"
        return "808"
    if "loop" in text or "bpm" in text:
        return "loop"
    if "open" in text and ("hat" in text or "hh" in text or "oh" in text):
        return "open_hat"
    if "hat" in text or "hh" in text or "chh" in text or "hihat" in text:
        return "closed_hat"
    if "kick" in text or "bd " in text or text.startswith("bd") or "bassdrum" in text:
        return "kick"
    if "clap" in text or "clp" in text:
        return "clap"
    if "snare" in text or "snr" in text or "rim" in text:
        return "snare"
    if "tom" in text:
        return "tom"
    if any(k in text for k in ("crash", "ride", "cymbal", "china", "splash")):
        return "cymbal"
    if any(k in text for k in ("riser", "sweep", "impact", "fx", "sfx", "downlifter", "uplifter", "transition")):
        return "fx"
    if any(k in text for k in ("perc", "shaker", "tamb", "conga", "bongo", "cowbell", "clave", "wood", "snap")):
        return "perc"
    return "one_shot"


def search_samples(
    role: str | None = None,
    query: str | None = None,
    limit: int = 30,
    custom_dirs: list[str] | None = None,
) -> dict:
    """Scan sample directories and return matching audio files with inferred roles."""
    roots: list[Path] = []
    if custom_dirs:
        for raw in custom_dirs:
            p = Path(raw).expanduser()
            if p.is_dir():
                roots.append(p.resolve())
    else:
        roots = default_sample_dirs()

    if not roots:
        return {
            "found": False,
            "searched_dirs": [],
            "total_matched": 0,
            "samples": [],
            "hint": "No FL Studio Packs or sample directories found. Pass custom_dirs or set FLSTUDIO_MCP_SAMPLE_DIRS.",
        }

    want_role = role.strip().lower() if role else None
    tokens = [t for t in (query or "").lower().split() if t]

    matches: list[dict] = []
    role_counts: dict[str, int] = {}
    scanned = 0

    for root in roots:
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in sorted(filenames):
                p = Path(dirpath) / fname
                if p.suffix.lower() not in AUDIO_EXTS:
                    continue
                scanned += 1
                inferred = classify_sample_role(p)
                role_counts[inferred] = role_counts.get(inferred, 0) + 1
                if want_role and inferred != want_role:
                    continue
                hay = f"{p.parent.name} {p.stem}".lower()
                if tokens and not all(tok in hay for tok in tokens):
                    continue
                matches.append({
                    "name": p.stem,
                    "role": inferred,
                    "folder": p.parent.name,
                    "ext": p.suffix.lower(),
                    "path": str(p),
                })

    return {
        "found": True,
        "searched_dirs": [str(r) for r in roots],
        "scanned_files": scanned,
        "total_matched": len(matches),
        "role_counts": dict(sorted(role_counts.items())),
        "samples": matches[: max(1, int(limit))],
        "truncated": len(matches) > max(1, int(limit)),
    }
