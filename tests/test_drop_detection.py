import base64
import io
import struct
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from mutagen.id3 import GEOB, ID3, TBPM
from mutagen.mp4 import MP4FreeForm

import drop_detection as drops
import main


def markers_blob():
    payload = b"\x01\x01"
    for index, ms in [(0, 1000), (3, 40000), (5, 81000)]:
        cue = struct.pack(">BBI7x", 0, index, ms)
        payload += b"CUE\0" + struct.pack(">I", len(cue)) + cue
    encoded = base64.b64encode(payload + b"\0").rstrip(b"=")
    return b"\x01\x01" + encoded[:25] + b"\n" + encoded[25:] + b"\0"


def beatgrid_blob():
    return struct.pack(">2sIfIffB", b"\x01\x00", 2, 0.25, 5, 4.25, 75, 0)


def test_reads_serato_id3_tags(monkeypatch):
    tags = ID3()
    tags.add(GEOB(desc="Serato Markers2", data=markers_blob()))
    tags.add(GEOB(desc="Serato BeatGrid", data=beatgrid_blob()))
    tags.add(TBPM(text=["75"]))
    monkeypatch.setattr(drops.mutagen, "File", lambda _: SimpleNamespace(tags=tags))
    cues, bpm, grid = drops.read_track_tags("song.mp3")
    assert cues == {1: 1.0, 4: 40.0, 6: 81.0}
    assert bpm == 150
    assert grid.bpm == 75
    np.testing.assert_allclose(grid.beat_times(4.8), np.arange(12) * 0.4 + 0.25)


@pytest.mark.parametrize("encoding", ["padded", "unpadded"])
def test_reads_serato_flac_and_mp4_tags(monkeypatch, encoding):
    def wrapped(name, payload):
        return b"application/octet-stream\0\0" + name + b"\0" + payload

    markers = wrapped(b"Serato Markers2", markers_blob())
    grid = wrapped(b"Serato BeatGrid", beatgrid_blob())

    def encode(payload):
        encoded = base64.b64encode(payload)
        if encoding == "unpadded":
            return encoded[:16] + b"\r\n" + encoded[16:].rstrip(b"=")
        return encoded

    for cls, tags in [
        (drops.FLAC, {
            "SERATO_MARKERS_V2": [encode(markers).decode()],
            "SERATO_BEATGRID": [encode(grid).decode()],
            "BPM": ["75"],
        }),
        (drops.MP4, {
            "----:com.serato.dj:markersv2": [markers],
            "----:com.serato.dj:beatgrid": [grid],
            "tmpo": [75],
        }),
        (drops.MP4, {
            "----:com.serato.dj:markersv2": [MP4FreeForm(encode(markers))],
            "----:com.serato.dj:beatgrid": [MP4FreeForm(encode(grid))],
            "tmpo": [75],
        }),
    ]:
        audio = cls.__new__(cls)
        audio.tags = tags
        monkeypatch.setattr(drops.mutagen, "File", lambda _: audio)
        cues, bpm, parsed_grid = drops.read_track_tags("song")
        assert (cues[4], cues[6], bpm, parsed_grid.bpm) == (40.0, 81.0, 150, 75)


def test_missing_and_malformed_tags(monkeypatch):
    monkeypatch.setattr(drops.mutagen, "File", lambda _: None)
    assert drops.read_track_tags("song.wav") == ({}, None, None)
    assert drops.parse_markers2(b"\x01\x01__*%") == {}
    assert drops.parse_beatgrid(beatgrid_blob()[:9]) is None


@pytest.mark.parametrize(("raw", "expected"), [(75, 150), (100, 100), (145, 145), (0, None), ("bad", None)])
def test_effective_bpm(raw, expected):
    assert drops.effective_bpm(raw) == expected


def test_window_snapping_and_clamping():
    beats = np.arange(0.2, 120, 0.5)
    windows = drops.candidate_windows(42.3, 120, beats, 120)
    assert windows["standard"].start_time == pytest.approx(10.2)
    assert windows["standard"].end_time == pytest.approx(78.2)
    assert windows["short"].start_time == pytest.approx(26.2)
    assert windows["short"].end_time == pytest.approx(74.2)
    windows = drops.candidate_windows(5, 120, beats[:40], 20)
    assert all(window.model_dump() == {"start_time": 0, "end_time": 20} for window in windows.values())


def test_window_counts_grid_beats_across_tempo_change():
    beats = np.concatenate((np.arange(0, 40, 0.5), np.arange(40, 90, 0.375)))
    windows = drops.candidate_windows(43.08, 160, beats, 100)

    assert windows["standard"].start_time == pytest.approx(12)
    assert windows["standard"].end_time == pytest.approx(70)
    assert windows["short"].start_time == pytest.approx(28)
    assert windows["short"].end_time == pytest.approx(67)

    partial_grid = beats[60:120]
    standard = drops.candidate_windows(43.08, 160, partial_grid, 100)["standard"]
    assert standard.start_time == pytest.approx(16.5)
    assert standard.end_time == pytest.approx(70)


@pytest.mark.parametrize(
    ("cue", "expected_start", "expected_end"),
    [(10.8, 0, 46.75), (75.2, 43.25, 111.2)],
)
def test_window_snaps_fallback_cuts_for_cues_outside_grid(cue, expected_start, expected_end):
    beats = np.arange(30.25, 70, 0.5)
    standard = drops.candidate_windows(cue, 120, beats, 120)["standard"]
    assert standard.start_time == pytest.approx(expected_start)
    assert standard.end_time == pytest.approx(expected_end)


def test_bass_return_requires_a_cut():
    sr = 8000
    t = np.arange(sr * 20) / sr
    beats = np.arange(0, 20.5, 0.5)
    bass = 0.8 * np.sin(2 * np.pi * 80 * t)
    treble = 0.2 * np.sin(2 * np.pi * 800 * t)
    assert drops.detect_bass_returns(bass + treble, sr, beats) == []
    gap = (t >= 8) & (t < 10)
    quiet_bass = bass.copy()
    quiet_bass[gap] *= 0.5  # About 6 dB below the return.
    assert drops.detect_bass_returns(quiet_bass + treble, sr, beats) == []
    bass[gap] *= 0.03
    assert drops.detect_bass_returns(bass + treble, sr, beats)[0][0] == 10


def test_grid_boundary_does_not_create_a_false_bass_return():
    grid = drops.BeatGrid(positions=(0, 3.125), segment_beats=(29,), bpm=120)
    beats = grid.beat_times(10)
    assert np.all(np.diff(beats) > 1e-3)
    assert beats[29] == 3.125

    sr = 8000
    time = np.arange(sr * 10) / sr
    bass = np.sin(2 * np.pi * 80 * time)
    overlapping_beats = np.insert(beats, 29, [beats[29] - 1e-4, beats[29]])
    assert drops.detect_bass_returns(bass, sr, overlapping_beats) == []
    assert drops.detect_bass_returns(bass, sr, np.full(12, 3.125)) == []


def test_candidate_priority_dedup_and_empty_fallback():
    beats = np.arange(0, 120, 0.5)
    returns = [(41, 10), (65, 9), (70, 8), (110, 7), (99, 6)]
    result = drops.build_analysis({4: 40, 6: 81, 8: 100}, returns, 120, beats, 120)
    assert [candidate.id for candidate in result.candidates] == ["cue4", "cue6", "drop1", "drop2"]
    assert [candidate.time for candidate in result.candidates] == [40, 81, 65, 110]
    assert result.selected_candidate_id == "cue4"
    assert result.default_window == result.candidates[0].windows["standard"]
    assert drops.build_analysis({6: 81}, returns, 120, beats, 120).selected_candidate_id == "cue6"
    assert drops.build_analysis({}, returns, 120, beats, 120).selected_candidate_id == "drop1"
    empty = drops.build_analysis({}, [], None, np.array([]), 19)
    assert empty.candidates == []
    assert empty.selected_candidate_id is None
    assert empty.default_window.model_dump() == {"start_time": 0, "end_time": 19}


def test_upload_caches_drop_analysis_and_recovers_on_reupload(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(main, "sessions", {})
    analyzed = drops.build_analysis({4: 50}, [], 120, np.arange(0, 100, 0.5), 100)
    durations = []

    def analyze(_, duration):
        durations.append(duration)
        if len(durations) > 1:
            raise RuntimeError("drop detection failed")
        return analyzed

    def wav(seconds):
        audio = io.BytesIO()
        sf.write(audio, np.zeros(seconds * 8000), 8000, format="WAV")
        return {"file": ("audio.wav", audio.getvalue(), "audio/wav")}

    monkeypatch.setattr(main, "analyze_drops", analyze)
    client = TestClient(main.app)
    session_id = client.post("/session/create").json()["session_id"]
    endpoint = f"/audio/drops/{session_id}"
    assert client.get("/audio/drops/missing").status_code == 404
    assert client.get(endpoint).status_code == 400

    upload = f"/upload/audio/{session_id}"
    response = client.post(upload, files=wav(100))
    assert response.status_code == 200
    assert response.json()["drop_analysis"] == analyzed.model_dump() == client.get(endpoint).json()
    assert (main.sessions[session_id].start_time, main.sessions[session_id].end_time) == (18, 86)

    response = client.post(upload, files=wav(12))
    assert response.status_code == 200
    assert response.json()["drop_analysis"] == drops.fallback_analysis(12).model_dump()
    assert response.json()["drop_analysis"] == client.get(endpoint).json()
    assert durations == [100, 12]
    assert (main.sessions[session_id].start_time, main.sessions[session_id].end_time) == (0, 12)
