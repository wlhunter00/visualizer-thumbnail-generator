"""Select clip windows from embedded Serato cues and bass returns."""

from __future__ import annotations

import base64
import math
import struct
from dataclasses import dataclass
from pathlib import Path

import librosa
import mutagen
import numpy as np
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from pydantic import BaseModel, Field

from audio_analysis import coerce_tempo


class DropWindow(BaseModel):
    start_time: float
    end_time: float


class DropCandidate(BaseModel):
    id: str
    label: str
    time: float
    windows: dict[str, DropWindow]


class DropAnalysis(BaseModel):
    bpm: float | None = None
    candidates: list[DropCandidate] = Field(default_factory=list)
    selected_candidate_id: str | None = None
    default_window: DropWindow


def fallback_analysis(duration: float) -> DropAnalysis:
    return DropAnalysis(default_window=DropWindow(start_time=0, end_time=min(30, duration)))


def effective_bpm(value: float | str | None) -> float | None:
    try:
        bpm = float(value)
    except (TypeError, ValueError):
        return None
    if not 1 <= bpm <= 1000:
        return None
    return bpm * 2 if bpm < 100 else bpm


def _b64decode_serato(data: str | bytes) -> bytes:
    if isinstance(data, str):
        data = data.encode("ascii")
    encoded = b"".join(data.split(b"\0", 1)[0].split())
    if len(encoded) % 4 == 1:
        encoded += b"A"
    return base64.b64decode(encoded + b"=" * (-len(encoded) % 4), validate=True)


def parse_markers2(data: bytes) -> dict[int, float]:
    version = b"\x01\x01"
    if not data.startswith(version):
        return {}
    try:
        payload = _b64decode_serato(data[2:])
    except ValueError:
        return {}
    if not payload.startswith(version):
        return {}

    cues = {}
    offset = len(version)
    while offset < len(payload):
        end = payload.find(b"\0", offset)
        if end <= offset or end + 5 > len(payload):
            break
        name = payload[offset:end]
        size = struct.unpack_from(">I", payload, end + 1)[0]
        offset = end + 5
        if offset + size > len(payload):
            break
        if name == b"CUE" and size >= 13:
            slot, milliseconds = struct.unpack_from(">BI", payload, offset + 1)
            if slot < 8:
                cues[slot + 1] = milliseconds / 1000
        offset += size
    return cues


@dataclass(frozen=True)
class BeatGrid:
    positions: tuple[float, ...]
    segment_beats: tuple[int, ...]
    bpm: float

    def beat_times(self, duration: float) -> np.ndarray:
        intervals = [
            (end - start) / count
            for start, end, count in zip(self.positions, self.positions[1:], self.segment_beats)
        ]
        intervals.append(60 / self.bpm)
        intervals = [step / 2 if step > 0.6 else step for step in intervals]
        beats = []
        for index, (start, step) in enumerate(zip(self.positions, intervals)):
            next_marker = self.positions[index + 1] if index + 1 < len(self.positions) else math.inf
            end = min(duration, next_marker - 1e-3)
            if start > duration:
                break
            # Extend the first segment back to the start of the file.
            first = math.ceil(-start / step) if index == 0 else max(0, math.ceil(-start / step))
            last = math.ceil((end - start) / step)
            beats.append(start + np.arange(first, last) * step)
        return np.concatenate(beats) if beats else np.array([])


def parse_beatgrid(data: bytes) -> BeatGrid | None:
    if len(data) < 14 or data[:2] != b"\x01\x00":
        return None
    count = struct.unpack_from(">I", data, 2)[0]
    if not count or len(data) not in (6 + 8 * count, 7 + 8 * count):
        return None
    positions = tuple(struct.unpack_from(">f", data, 6 + 8 * i)[0] for i in range(count))
    beats = tuple(struct.unpack_from(">I", data, 10 + 8 * i)[0] for i in range(count - 1))
    bpm = struct.unpack_from(">f", data, 2 + 8 * count)[0]
    if effective_bpm(bpm) is None or not all(map(math.isfinite, positions)):
        return None
    if any(not n or (b - a) / n < 0.06 for a, b, n in zip(positions, positions[1:], beats)):
        return None
    return BeatGrid(positions, beats, bpm)


def _serato_payload(data: str | bytes, name: str) -> bytes:
    header = b"application/octet-stream\0\0" + name.encode("ascii") + b"\0"
    if isinstance(data, str) or not data.startswith(header):
        try:
            data = _b64decode_serato(data)
        except ValueError:
            return b""
    return data[len(header):] if data.startswith(header) else b""


def read_track_tags(path: str) -> tuple[dict[int, float], float | None, BeatGrid | None]:
    try:
        audio = mutagen.File(path)
    except (mutagen.MutagenError, OSError):
        return {}, None, None
    tags = audio.tags if audio is not None else None
    if not tags:
        return {}, None, None

    markers = grid = b""
    bpm = None
    if isinstance(tags, ID3):
        payloads = {frame.desc: frame.data for frame in tags.getall("GEOB")}
        markers = payloads.get("Serato Markers2", b"")
        grid = payloads.get("Serato BeatGrid", b"")
        if "TBPM" in tags and tags["TBPM"].text:
            bpm = tags["TBPM"].text[0]
    elif isinstance(audio, FLAC):
        markers = _serato_payload(tags.get("SERATO_MARKERS_V2", [""])[0], "Serato Markers2")
        grid = _serato_payload(tags.get("SERATO_BEATGRID", [""])[0], "Serato BeatGrid")
        bpm = tags.get("BPM", [None])[0]
    elif isinstance(audio, MP4):
        markers = _serato_payload(tags.get("----:com.serato.dj:markersv2", [b""])[0], "Serato Markers2")
        grid = _serato_payload(tags.get("----:com.serato.dj:beatgrid", [b""])[0], "Serato BeatGrid")
        bpm = tags.get("tmpo", [None])[0]

    return parse_markers2(markers), effective_bpm(bpm), parse_beatgrid(grid)


WINDOW_BARS = {"standard": (16, 18), "short": (8, 16)}


def candidate_windows(drop: float, bpm: float, beats: np.ndarray, duration: float) -> dict[str, DropWindow]:
    beat_duration = 60 / bpm

    def nearest_beat_index(time: float) -> int | None:
        if not beats.size or not beats[0] <= time <= beats[-1]:
            return None
        right = int(np.searchsorted(beats, time))
        left = max(0, right - 1)
        return left if time - beats[left] <= beats[right] - time else right

    drop_index = nearest_beat_index(drop)

    def boundary(offset: int) -> float:
        if drop_index is None:
            time = drop + offset * beat_duration
        else:
            target = drop_index + offset
            edge = min(len(beats) - 1, max(0, target))
            time = float(beats[edge]) + (target - edge) * beat_duration
        nearest = nearest_beat_index(time)
        if nearest is not None:
            time = float(beats[nearest])
        return min(duration, max(0, time))

    return {
        preset: DropWindow(start_time=boundary(-4 * pre), end_time=boundary(4 * post))
        for preset, (pre, post) in WINDOW_BARS.items()
    }


def detect_bass_returns(y: np.ndarray, sr: int, beats: np.ndarray) -> list[tuple[float, float]]:
    if len(beats) < 8 or not y.size:
        return []
    hop = 128
    fft = 1024
    spectrum = librosa.stft(y, n_fft=fft, hop_length=hop)
    frequencies = librosa.fft_frequencies(sr=sr, n_fft=fft)
    low = np.sum(np.abs(spectrum[(frequencies > 0) & (frequencies < 250)]) ** 2, axis=0)
    boundaries = np.clip(np.rint(beats * sr / hop).astype(int), 0, len(low))
    starts, ends = boundaries[:-1], boundaries[1:]
    valid = ends > starts
    if np.count_nonzero(valid) < 7:
        return []
    beat_starts = beats[:-1][valid]
    power = np.array([low[a:b].mean() for a, b in zip(starts[valid], ends[valid])])
    peak = power.max()
    if peak <= 0:
        return []
    db = 10 * np.log10(np.maximum(power / peak, 1e-6))
    strong_bass = max(-25, float(np.percentile(db, 60)))
    returns = []
    for index in range(4, len(db) - 2):
        before = db[index - 4:index]
        after = float(np.median(db[index:index + 3]))
        gap = after - before.min()
        jump = db[index] - db[index - 1]
        if after >= strong_bass - 1 and db[index] >= after - 3 and jump >= 3 and gap >= 10:
            score = min(gap, 20) + after + min(jump, 20)
            returns.append((float(beat_starts[index]), float(score)))
    return sorted(returns, key=lambda pair: pair[1], reverse=True)


def build_analysis(
    cues: dict[int, float], returns: list[tuple[float, float]], bpm: float | None,
    beats: np.ndarray, duration: float,
) -> DropAnalysis:
    analysis = fallback_analysis(duration)
    analysis.bpm = bpm
    if bpm is None:
        return analysis

    def add(candidate_id: str, label: str, time: float) -> bool:
        windows = candidate_windows(time, bpm, beats, duration)
        if windows["standard"].end_time > windows["standard"].start_time:
            analysis.candidates.append(DropCandidate(id=candidate_id, label=label, time=time, windows=windows))
            return True
        return False

    for slot in (4, 6):
        if slot in cues and 0 <= cues[slot] < duration:
            add(f"cue{slot}", f"Cue {slot}", cues[slot])
    bass_count = 0
    for time, _ in returns:
        if not 0 <= time < duration or any(
            abs(time - candidate.time) < (2 if candidate.id.startswith("cue") else 8)
            for candidate in analysis.candidates
        ):
            continue
        if add(f"drop{bass_count + 1}", f"Drop {bass_count + 1}", time):
            bass_count += 1
        if bass_count == 2:
            break
    if analysis.candidates:
        analysis.selected_candidate_id = analysis.candidates[0].id
        analysis.default_window = analysis.candidates[0].windows["standard"]
    return analysis


def analyze_drops(path: str, duration: float) -> DropAnalysis:
    cues, tagged_bpm, grid = read_track_tags(path)
    bpm = effective_bpm(grid.bpm) if grid else tagged_bpm
    y, sr = librosa.load(path, sr=8000, mono=True)
    beats = grid.beat_times(duration) if grid else np.array([])
    if len(beats) < 2 and y.size:
        hop = 128
        tempo, frames = librosa.beat.beat_track(y=y, sr=sr, hop_length=hop, bpm=bpm, trim=False)
        tracked_bpm = coerce_tempo(tempo)
        beats = librosa.frames_to_time(frames, sr=sr, hop_length=hop)
        if bpm is None:
            bpm = effective_bpm(tracked_bpm)
            if bpm and bpm > tracked_bpm and len(beats) > 1:
                beats = np.sort(np.concatenate((beats, (beats[1:] + beats[:-1]) / 2)))
    returns = detect_bass_returns(y, sr, beats)
    return build_analysis(cues, returns, bpm, beats, duration)
