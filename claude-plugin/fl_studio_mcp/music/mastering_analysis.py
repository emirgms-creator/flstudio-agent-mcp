"""Phase 4: Mastering & closed-loop audio analysis (ITU-R BS.1770-4 LUFS, True Peak, Stereo).

Pure NumPy + SciPy + SoundFile implementation (zero extra dependencies):
  - Integrated LUFS & max 3s Short-Term LUFS (K-weighting + absolute/relative gating)
  - True Peak in dBTP (4x polyphase oversampling)
  - Stereo L/R phase correlation & Mid/Side width ratio
  - 5-band spectral balance (Sub, Bass, Low-Mid, High-Mid, Air)
  - Genre-aware mastering notes & actionable mix feedback
"""
from __future__ import annotations

import math
from pathlib import Path

GENRE_TARGETS: dict[str, dict] = {
    "trap": {"lufs_min": -11.0, "lufs_max": -7.0, "max_true_peak": -0.5, "max_sub_bass_pct": 78.0, "min_air_pct": 1.5},
    "drill": {"lufs_min": -10.5, "lufs_max": -6.5, "max_true_peak": -0.5, "max_sub_bass_pct": 80.0, "min_air_pct": 1.5},
    "boombap": {"lufs_min": -13.0, "lufs_max": -8.5, "max_true_peak": -0.8, "max_sub_bass_pct": 70.0, "min_air_pct": 2.0},
    "lofi": {"lufs_min": -16.0, "lufs_max": -11.0, "max_true_peak": -1.0, "max_sub_bass_pct": 68.0, "min_air_pct": 1.0},
    "afro": {"lufs_min": -11.5, "lufs_max": -7.5, "max_true_peak": -0.8, "max_sub_bass_pct": 72.0, "min_air_pct": 2.0},
    "pop": {"lufs_min": -11.0, "lufs_max": -7.0, "max_true_peak": -1.0, "max_sub_bass_pct": 65.0, "min_air_pct": 3.0},
    "general": {"lufs_min": -14.0, "lufs_max": -8.0, "max_true_peak": -1.0, "max_sub_bass_pct": 75.0, "min_air_pct": 2.0},
}


def _k_weighting_filters(sr: int):
    """Return (b1, a1), (b2, a2) ITU-R BS.1770-4 K-weighting biquads for any sample rate."""
    # Stage 1: High-shelf pre-filter (+4 dB above ~1681.97 Hz)
    f0 = 1681.974450955533
    G = 3.999843853973347
    Q = 0.7071752369554196
    K = math.tan(math.pi * f0 / sr)
    Vh = 10.0 ** (G / 20.0)
    Vb = Vh ** 0.4996667741545416
    a0 = 1.0 + K / Q + K * K
    b1 = [(Vh + Vb * K / Q + K * K) / a0, 2.0 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0]
    a1 = [1.0, 2.0 * (K * K - 1.0) / a0, (1.0 - K / Q + K * K) / a0]

    # Stage 2: RLB high-pass filter (~38.135 Hz)
    f0_hp = 38.13547087602444
    Q_hp = 0.5003270373238773
    K2 = math.tan(math.pi * f0_hp / sr)
    a0_2 = 1.0 + K2 / Q_hp + K2 * K2
    b2 = [1.0 / a0_2, -2.0 / a0_2, 1.0 / a0_2]
    a2 = [1.0, 2.0 * (K2 * K2 - 1.0) / a0_2, (1.0 - K2 / Q_hp + K2 * K2) / a0_2]
    return (b1, a1), (b2, a2)


def compute_lufs(data, sr: int) -> tuple[float | None, float | None]:
    """Compute (integrated_lufs, short_term_max_lufs) per ITU-R BS.1770-4."""
    import numpy as np
    from scipy.signal import lfilter

    if data.ndim == 1:
        data = data[:, None]
    n_samples, n_ch = data.shape
    if n_samples == 0:
        return None, None

    (b1, a1), (b2, a2) = _k_weighting_filters(sr)
    filtered = lfilter(b2, a2, lfilter(b1, a1, data, axis=0), axis=0)
    sq = filtered ** 2

    # Channel weights: L, R, C = 1.0; Ls, Rs = 1.41
    weights = np.ones(n_ch, dtype=np.float64)
    if n_ch >= 5:
        weights[3:5] = 1.41

    # 400 ms blocks, 100 ms hop (75% overlap)
    blk = max(1, int(round(0.400 * sr)))
    hop = max(1, int(round(0.100 * sr)))

    if n_samples < blk:
        z = float(np.sum(np.mean(sq, axis=0) * weights))
        lufs = round(-0.691 + 10.0 * math.log10(max(z, 1e-12)), 2)
        return lufs, lufs

    # Fast cumulative-sum block means
    csum = np.vstack([np.zeros((1, n_ch)), np.cumsum(sq, axis=0)])
    starts = np.arange(0, n_samples - blk + 1, hop)
    block_means = (csum[starts + blk] - csum[starts]) / float(blk)
    z_blocks = np.sum(block_means * weights[None, :], axis=1)
    l_blocks = -0.691 + 10.0 * np.log10(np.maximum(z_blocks, 1e-12))

    # Gate 1: absolute threshold -70 LUFS
    above_abs = z_blocks[l_blocks > -70.0]
    if above_abs.size == 0:
        integrated = -70.0
    else:
        gamma_r = -0.691 + 10.0 * math.log10(max(float(np.mean(above_abs)), 1e-12)) - 10.0
        above_rel = z_blocks[(l_blocks > -70.0) & (l_blocks > gamma_r)]
        if above_rel.size == 0:
            integrated = round(gamma_r + 10.0, 2)
        else:
            integrated = round(-0.691 + 10.0 * math.log10(max(float(np.mean(above_rel)), 1e-12)), 2)

    # Short-term max (3.0 s window, 100 ms hop)
    st_blk = max(1, int(round(3.0 * sr)))
    if n_samples >= st_blk:
        st_starts = np.arange(0, n_samples - st_blk + 1, hop)
        st_means = (csum[st_starts + st_blk] - csum[st_starts]) / float(st_blk)
        st_z = np.sum(st_means * weights[None, :], axis=1)
        st_max = round(-0.691 + 10.0 * math.log10(max(float(np.max(st_z)), 1e-12)), 2)
    else:
        st_max = integrated

    return integrated, st_max


def compute_true_peak_dbtp(data) -> float:
    """Compute 4x oversampled True Peak in dBTP."""
    import numpy as np
    from scipy.signal import resample_poly

    if data.size == 0:
        return -120.0
    over = resample_poly(data, 4, 1, axis=0)
    tp = float(np.max(np.abs(over)))
    return round(20.0 * math.log10(max(tp, 1e-12)), 2)


def compute_stereo_metrics(data) -> dict:
    """Compute L/R phase correlation and Mid/Side energy ratio."""
    import numpy as np

    if data.ndim == 1 or data.shape[1] < 2:
        return {
            "channels": 1,
            "phase_correlation": 1.0,
            "side_energy_pct": 0.0,
            "mono_compatible": True,
        }
    left = data[:, 0].astype(np.float64)
    right = data[:, 1].astype(np.float64)
    denom = float(np.sqrt(np.sum(left ** 2) * np.sum(right ** 2)))
    corr = round(float(np.sum(left * right)) / denom, 3) if denom > 1e-12 else 1.0
    mid = 0.5 * (left + right)
    side = 0.5 * (left - right)
    e_mid = float(np.sum(mid ** 2))
    e_side = float(np.sum(side ** 2))
    side_pct = round(100.0 * e_side / max(e_mid + e_side, 1e-12), 1)
    return {
        "channels": int(data.shape[1]),
        "phase_correlation": corr,
        "side_energy_pct": side_pct,
        "mono_compatible": corr >= 0.2,
    }


def analyze_master(path: str, genre: str = "trap") -> dict:
    """Full mastering report on an audio file (WAV/FLAC/OGG; MP3 via librosa fallback)."""
    import numpy as np
    import soundfile as sf

    p = Path(path).expanduser()
    if not p.is_file():
        return {"ok": False, "error": f"file not found: {path}"}

    try:
        data, sr = sf.read(str(p), always_2d=True)
    except Exception:
        import librosa
        y, sr = librosa.load(str(p), sr=None, mono=False)
        data = y.T if y.ndim == 2 else y[:, None]

    data = np.asarray(data, dtype=np.float64)
    mono = data.mean(axis=1)
    peak = float(np.max(np.abs(data))) if data.size else 0.0
    rms = float(np.sqrt(np.mean(mono ** 2))) if mono.size else 0.0
    peak_db = round(20.0 * math.log10(max(peak, 1e-12)), 2)
    rms_db = round(20.0 * math.log10(max(rms, 1e-12)), 2)
    clipped_samples = int(np.sum(np.abs(data) >= 0.999))

    lufs, st_max_lufs = compute_lufs(data, int(sr))
    true_peak_dbtp = compute_true_peak_dbtp(data)
    stereo = compute_stereo_metrics(data)

    # 5-band spectral energy
    spec = np.abs(np.fft.rfft(mono)) ** 2
    freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
    total_e = float(np.sum(spec)) + 1e-12

    sub_pct = round(100.0 * float(np.sum(spec[freqs < 60.0])) / total_e, 1)
    bass_pct = round(100.0 * float(np.sum(spec[(freqs >= 60.0) & (freqs < 200.0)])) / total_e, 1)
    low_mid_pct = round(100.0 * float(np.sum(spec[(freqs >= 200.0) & (freqs < 800.0)])) / total_e, 1)
    high_mid_pct = round(100.0 * float(np.sum(spec[(freqs >= 800.0) & (freqs < 4000.0)])) / total_e, 1)
    air_pct = round(100.0 * float(np.sum(spec[freqs >= 4000.0])) / total_e, 1)

    low_pct = round(sub_pct + bass_pct, 1)
    mid_pct = round(low_mid_pct + high_mid_pct, 1)
    high_pct = air_pct

    gkey = (genre or "general").strip().lower()
    tgt = GENRE_TARGETS.get(gkey, GENRE_TARGETS["general"])

    notes: list[str] = []
    if clipped_samples > 0 or true_peak_dbtp > tgt["max_true_peak"]:
        notes.append(
            f"True Peak ({true_peak_dbtp} dBTP) / clipping ({clipped_samples} samples) exceeds {gkey} target ({tgt['max_true_peak']} dBTP). Lower Master limiter ceiling or trim source tracks."
        )
    if lufs is not None:
        if lufs < tgt["lufs_min"]:
            notes.append(
                f"Quiet for {gkey} ({lufs} LUFS vs target {tgt['lufs_min']}..{tgt['lufs_max']} LUFS). Push Master limiter / Soft Clipper or raise bus faders."
            )
        elif lufs > tgt["lufs_max"]:
            notes.append(
                f"Over-compressed/very loud for {gkey} ({lufs} LUFS vs target {tgt['lufs_min']}..{tgt['lufs_max']} LUFS). Back off Master limiting to preserve punch."
            )
    if not stereo["mono_compatible"]:
        notes.append(
            f"Low stereo phase correlation ({stereo['phase_correlation']}). Check stereo wideners/reverb on bass or melody for mono cancellation."
        )
    if low_pct > tgt["max_sub_bass_pct"]:
        notes.append(
            f"Heavy low end ({low_pct}% <200Hz; Sub {sub_pct}% + Bass {bass_pct}%). Tighten Kick/808 sidechain and high-pass melody bus."
        )
    if air_pct < tgt["min_air_pct"]:
        notes.append(
            f"Dark top end ({air_pct}% >4kHz). Add air shelf on Melody Bus or brighten Hi-Hats."
        )
    if not notes:
        notes.append(f"Balanced {gkey} master: healthy LUFS, true peak headroom, stereo phase, and 5-band spectrum.")

    return {
        "ok": True,
        "path": str(p.resolve()),
        "target_genre": gkey,
        "duration_sec": round(len(mono) / float(sr), 2),
        "sample_rate": int(sr),
        "integrated_lufs": lufs,
        "short_term_max_lufs": st_max_lufs,
        "true_peak_dbtp": true_peak_dbtp,
        "peak_db": peak_db,
        "rms_db": rms_db,
        "crest_factor_db": round(peak_db - rms_db, 2),
        "clipped_samples": clipped_samples,
        "stereo": stereo,
        "spectral_pct": {"low_lt_200hz": low_pct, "mid_200_4khz": mid_pct, "high_gt_4khz": high_pct},
        "spectral_5band_pct": {
            "sub_lt_60hz": sub_pct,
            "bass_60_200hz": bass_pct,
            "low_mid_200_800hz": low_mid_pct,
            "high_mid_800_4khz": high_mid_pct,
            "air_gt_4khz": air_pct,
        },
        "mix_notes": notes,
    }
