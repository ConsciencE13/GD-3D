"""Stream Godot RGB8 frames and project WAVs to a verified, new MP4 file."""

import math
import os
import tempfile
import wave
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path, PureWindowsPath

import av
import numpy as np


RATE = 48_000
AAC_BLOCK = 1024


def _open_tracks(project, tracks, stack):
    root = project.resolve(strict=True)
    sources = []
    for track in tracks:
        name = track["file"]
        if not isinstance(name, str) or not name:
            raise ValueError("Expected a relative WAV path")
        relative = PureWindowsPath(name)
        if relative.anchor or ".." in relative.parts or ":" in name:
            raise ValueError(f"Unsafe WAV path: {name}")
        path = (root / Path(*relative.parts)).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Expected a WAV file inside the project: {name}")

        at, gain = track.get("at", 0.0), track.get("gain", 1.0)
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (at, gain)):
            raise ValueError(f"Invalid WAV timing or gain: {name}")
        start = round(Fraction(str(at)) * RATE)
        src = stack.enter_context(wave.open(str(path), "rb"))
        if (src.getframerate() != RATE or src.getnchannels() not in (1, 2)
                or src.getsampwidth() != 2 or src.getcomptype() != "NONE"):
            raise ValueError(f"Expected mono or stereo 48 kHz PCM16 WAV: {name}")
        end = start + src.getnframes()
        if end > 0:
            if start < 0:
                src.setpos(-start)
            sources.append((src, max(0, start), end, gain / 32768.0))
    return sources


def _mix(sources, offset, size):
    """Accumulate overlapping clips before clamping, duplicating mono to stereo."""
    mix = np.zeros((2, size), dtype=np.float64)
    for src, start, end, scale in sources:
        first, last = max(start, offset), min(end, offset + size)
        if first >= last:
            continue
        n = last - first
        data = src.readframes(n)
        channels = src.getnchannels()
        if len(data) != n * channels * 2:
            raise ValueError("Truncated WAV data")
        pcm = np.frombuffer(data, dtype="<i2").reshape(n, channels)
        mix[:, first - offset:last - offset] += pcm.T * scale
    return np.clip(mix, -1.0, 1.0, out=mix).astype(np.float32)


def _write(raw, path, width, height, fps, count, sources, samples):
    # The default MP4 movie clock rounds edit lists to milliseconds.
    options = {"movflags": "+faststart", "movie_timescale": str(math.lcm(RATE, fps))}
    with av.open(str(path), "w", format="mp4", options=options) as out:
        video = out.add_stream("libx264", rate=fps, options={"crf": "16", "preset": "fast"})
        codec = video.codec_context
        codec.width, codec.height, codec.pix_fmt = width, height, "yuv420p"
        codec.thread_count = 4
        codec.colorspace = codec.color_trc = codec.color_primaries = 1  # BT.709
        codec.color_range = 1  # limited range
        if samples:
            audio = out.add_stream("aac", rate=RATE)
            audio.codec_context.layout = "stereo"
            audio.codec_context.bit_rate = 192_000

        rgb = np.empty((height, width, 3), dtype=np.uint8)
        converter = av.video.reformatter.VideoReformatter()
        offset = 0
        for i in range(count):
            if raw.readinto(rgb) != rgb.nbytes:
                raise ValueError(f"Truncated RGB frame {i}")
            frame = converter.reformat(
                av.VideoFrame.from_numpy_buffer(rgb, format="rgb24"),
                format="yuv420p", dst_colorspace="ITU709",
                src_color_range="JPEG", dst_color_range="MPEG", threads=1,
            )
            frame.pts, frame.time_base = i, Fraction(1, fps)
            out.mux(video.encode(frame))

            # Interleave on the sample clock without accumulating rounded frame durations.
            while offset < samples and offset * fps < (i + 1) * RATE:
                size = min(AAC_BLOCK, samples - offset)
                block = av.AudioFrame.from_ndarray(
                    _mix(sources, offset, size), format="fltp", layout="stereo"
                )
                block.pts, block.time_base, block.sample_rate = offset, Fraction(1, RATE), RATE
                out.mux(audio.encode(block))
                offset += size
        if raw.read(1):
            raise ValueError("Unexpected trailing RGB data")
        out.mux(video.encode())
        if samples:
            out.mux(audio.encode())


def _verify(path, width, height, fps, count, samples):
    frames = decoded = 0
    with av.open(str(path)) as movie:
        if len(movie.streams.video) != 1 or len(movie.streams.audio) != int(bool(samples)):
            raise ValueError("Unexpected MP4 streams")
        video = movie.streams.video[0]
        codec = video.codec_context
        if (codec.name != "h264" or codec.pix_fmt != "yuv420p"
                or (codec.width, codec.height) != (width, height)
                or video.average_rate != fps or video.frames != count
                or video.duration * video.time_base != Fraction(count, fps)):
            raise ValueError("Unexpected H.264 format, frame rate, frame count or duration")
        if samples:
            audio = movie.streams.audio[0]
            codec = audio.codec_context
            if (codec.name != "aac" or codec.sample_rate != RATE or codec.layout.name != "stereo"
                    or audio.duration * audio.time_base != Fraction(samples, RATE)):
                raise ValueError("Unexpected AAC format or duration")

        for frame in movie.decode():
            if frame.is_corrupt or frame.pts is None:
                raise ValueError("Corrupt or untimed MP4 frame")
            time = frame.pts * frame.time_base
            if isinstance(frame, av.VideoFrame):
                if (time * fps != frames or (frame.width, frame.height) != (width, height)
                        or frame.format.name != "yuv420p"):
                    raise ValueError(f"Invalid video frame {frames}")
                frames += 1
            elif isinstance(frame, av.AudioFrame):
                if (time * RATE != decoded or frame.sample_rate != RATE
                        or frame.layout.name != "stereo" or not np.isfinite(frame.to_ndarray()).all()):
                    raise ValueError(f"Invalid AAC block at sample {decoded}")
                decoded += frame.samples
    if frames != count or decoded != samples:
        raise ValueError(f"Decoded {frames}/{count} frames and {decoded}/{samples} samples")
    return {
        "width": width, "height": height, "fps": fps, "frames": frames,
        "duration": frames / fps, "video_codec": "h264", "audio": bool(decoded),
        "audio_codec": "aac" if decoded else None, "sample_rate": RATE if decoded else 0,
        "audio_samples": decoded, "bytes": path.stat().st_size, "verified": True,
    }


def encode(raw: Path, dest: Path, width: int, height: int, fps: int, count: int,
           project: Path, tracks: list) -> dict:
    """Encode tightly packed RGB8. WAV offsets are seconds, gains are linear."""
    raw, dest = Path(raw), Path(dest)
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    if not all(type(v) is int and v > 0 for v in (width, height, fps, count)):
        raise ValueError("Dimensions, FPS and frame count must be positive integers")
    if width % 2 or height % 2:
        raise ValueError("H.264 yuv420p requires even dimensions")
    if raw.stat().st_size != width * height * 3 * count:
        raise ValueError("RGB file size does not match the requested frame count and dimensions")
    samples = round(Fraction(count * RATE, fps)) if tracks else 0
    if tracks and not samples:
        raise ValueError("Movie shorter than one audio sample")

    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".gd-psx-", suffix=".tmp", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with ExitStack() as stack, raw.open("rb") as stream:
            sources = _open_tracks(Path(project), tracks, stack) if tracks else []
            _write(stream, path, width, height, fps, count, sources, samples)
        metrics = _verify(path, width, height, fps, count, samples)
        # Publish atomically without replacing a file created during encoding.
        if os.name == "nt":
            path.rename(dest)
        else:
            os.link(path, dest)
        return metrics
    finally:
        path.unlink(missing_ok=True)
