#!/usr/bin/env python3
"""Attach a local dialogue WAV and a loudness-driven mouth track to a GD-3D take."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from fractions import Fraction
import json
import os
import sys
from pathlib import Path
import tempfile
from uuid import uuid4
import wave

import av
import numpy as np

from cast import  HOME, references_for, read, verify
from movie import RATE
from timeline import need, number, validate


def sample(t):
    """The same rounding as the movie mixer."""
    return round(Fraction(str(t)) * RATE)


def decode(path, limit):
    need(path.suffix.lower() == ".wav" and path.is_file(), "Expected a local WAV file")
    resample = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    blocks = []
    count = 0
    with path.open("rb") as stream, av.open(stream, format="wav") as source:
        need(len(source.streams.audio) == 1, "Expected one WAV audio stream")
        for packet in source.demux(audio=0):
            need(not packet.is_corrupt, "Damaged or truncated WAV")
            for frame in packet.decode():
                need(not frame.is_corrupt, "Damaged WAV frame")
                for block in resample.resample(frame):
                    count += block.samples
                    need(count <= limit, "Dialogue extends past the end of the take")
                    blocks.append(block.to_ndarray().ravel())
        blocks.extend(block.to_ndarray().ravel() for block in resample.resample(None))
    need(blocks, "Empty WAV")
    pcm = np.concatenate(blocks)
    need(0 < pcm.size <= limit, "Dialogue extends past the end of the take")
    return pcm


def mouth_keys(pcm, start):
    # RMS over 20 ms. Normalize after gating, independently of the mix gain.
    hop = RATE // 50
    power = np.square(pcm.astype(np.float32) / 32768)
    edges = np.arange(0, len(pcm), hop)
    lengths = np.minimum(hop, len(pcm) - edges)
    rms = np.sqrt(np.add.reduceat(power, edges) / lengths)
    gate = max(0.004, float(np.percentile(rms, 95)) * 0.05)
    active = rms[rms > gate]
    high = max(0.04, float(np.percentile(active, 95))) if active.size else 0.04
    amount = np.clip((rms - gate) / (high - gate), 0, 1) ** 0.7
    # A short lead and softer release keep syllables readable across frame rates.
    smooth = np.convolve(amount, [0.15, 0.45, 0.27, 0.13])[1:1 + len(rms)]
    rows = [[start / RATE, 0]]
    for a, size, value in zip(edges, lengths, smooth):
        rows.append([(start + int(a) + int(size) / 2) / RATE, round(float(value), 4)])
    rows.append([(start + len(pcm)) / RATE, 0])
    return [r for i, r in enumerate(rows) if i in (0, len(rows) - 1)
            or not rows[i - 1][1] == r[1] == rows[i + 1][1]]


def articulation(rows, cues):
    """Cue times relative to the WAV. Silence wins, even if a cue is open."""
    start,end = rows[0][0],rows[-1][0]
    labels = {"closed":(0,0),"sealed":(0,0),"open":(1,0),"round":(.9,-1),"wide":(.74,1)}
    need(isinstance(cues,list) and cues, "Expected a non-empty list of [seconds, shape]")
    prev = -1
    for cue in cues:
        need(isinstance(cue,list) and len(cue)==2 and number(cue[0]) and
             prev<cue[0]<end-start and cue[0]>=0 and cue[1] in labels, "Check shape, order and WAV duration")
        prev=cue[0]
    need(cues[0][0]==0, "Start lip cues at 0")
    widths=[[start,0]]
    result=[rows[0]]
    idx=0
    # Insert cue boundaries even when equal loudness compressed a long plateau.
    # A 12 ms lead-in avoids interpolating the new vowel across the whole word.
    times={t for t,_ in rows[1:-1]}
    for i in range(1,len(cues)):
        at=start+cues[i][0]
        times.add(at)
        times.add(at-min(.012,(cues[i][0]-cues[i-1][0])/2))
    times=sorted(t for t in times if start<t<end)
    amplitudes=np.interp(times,*zip(*rows))
    for time,value in zip(times,amplitudes):
        amp=float(value)
        while idx+1<len(cues) and time>=start+cues[idx+1][0]:
            idx+=1
        factor,width=labels[cues[idx][1]]
        result.append([time,round(amp*factor,5)])
        widths.append([time,width if amp>.01 else 0])
    widths.append([end,0])
    result.append(rows[-1])
    return result,widths


def contact_keys(cues, begin, end):
    """Keep a real bilabial closure distinct from an idle smiling pause."""
    marks = {begin:0,end:0}
    for i,(when,cue) in enumerate(cues):
        if cue!="sealed":
            continue
        lo=begin+when
        hi=begin+cues[i+1][0] if i+1<len(cues) else end
        ramp=min(.023,(hi-lo)*.32)
        marks.update({lo:0,lo+ramp:1,hi-ramp:1,hi:0})
    return [[t,marks[t]] for t in sorted(marks)]


def merge(actor, rows, channel="mouth"):
    """Only insert into a resting gap. Adjacent lines may share a closed lip key."""
    begin, end = rows[0][0], rows[-1][0]
    old = actor.get(channel, [])
    before = [k for k in old if k[0] <= begin]
    after = [k for k in old if k[0] >= end]
    need(len(before) + len(after) == len(old)
         and (not before or before[-1][1] == 0)
         and (not after or after[0][1] == 0),
         "Existing mouth keys or motion conflict with this line")
    if before and before[-1][0] == begin:
        rows = rows[1:]
    if after and after[0][0] == end:
        rows = rows[:-1]
    actor[channel] = before + rows + after


def publish(project, original, take, track, pcm, target):
    path = project / track["file"]
    backup = project / f"{target.stem}.before-{path.stem}.json"
    # Reserve unique names exclusively. Publish take.json last in a single rename.
    with ExitStack() as rollback:
        with backup.open("xb") as saved:
            rollback.callback(backup.unlink, missing_ok=True)
            saved.write(original)
        with path.open("xb") as out:
            rollback.callback(path.unlink, missing_ok=True)
            with wave.open(out, "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(pcm.astype("<i2", copy=False).tobytes())
        validate(take, project)
        with tempfile.NamedTemporaryFile(dir=project, mode="w", encoding="utf-8", delete=False) as f:
            rollback.callback(Path(f.name).unlink, missing_ok=True)
            json.dump(take, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
        need(target.read_bytes() == original, "Take changed during import, retry")
        os.replace(f.name, target)
        rollback.pop_all()
    return backup.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("actor_id")
    parser.add_argument("wav", type=Path)
    parser.add_argument("--at", type=float, required=True, help="Absolute start in seconds")
    parser.add_argument("--gain", type=float, default=1.0, help="Linear mix gain")
    parser.add_argument("--take",choices=("group","portraits"))
    parser.add_argument("--shapes", type=Path, help="Local JSON vowel cues relative to this WAV")
    args = parser.parse_args()
    project = args.project.resolve()
    need(not project.is_relative_to(HOME),
         "Use a project outside the skill installations")
    from gd import take_path
    target, audio = take_path(project,args.take), project / "audio"
    need((project / "project.godot").is_file() and target.resolve() == target
         and audio.resolve() == audio and (not audio.exists() or audio.is_dir()), "Expected a local GD-3D project")
    original = target.read_bytes()
    take = json.loads(original.decode("utf-8-sig"))
    validate(take, project)
    verify(project, references_for(read(project/"cast.json"), take["actors"]), take["actors"])
    actor = next((a for a in take["actors"] if a["id"] == args.actor_id), None)
    need(actor, f"Unknown actor: {args.actor_id}")
    need(number(args.at) and 0 <= args.at < take["duration"], "Start outside take")
    need(number(args.gain) and args.gain >= 0, "Expected a finite nonnegative gain")
    start = sample(args.at)
    pcm = decode(args.wav, sample(take["duration"]) - start)
    end = start + len(pcm)
    need(end / RATE <= take["duration"], "Dialogue extends past the end of the take")
    for item in take.get("audio", []):
        if item.get("actor") != args.actor_id:
            continue
        other = sample(item.get("at", 0))
        with wave.open(str(project / item["file"]), "rb") as src:
            need(src.getframerate() == RATE, "Expected 48 kHz for existing dialogue")
            need(end <= other or start >= other + src.getnframes(),
                 f"Dialogue overlaps {item['file']}")
    rows = mouth_keys(pcm, start)
    if args.shapes:
        need("lip_shape" in (project/"film.gd").read_text("utf8") and
             "lip_shape" in (project/"skin.gdshader").read_text("utf8"),
             "This local player does not support lip shapes")
        cues=read(args.shapes)
        rows, widths=articulation(rows,cues)
        if any(cue=="sealed" for _,cue in cues):
            entry=read(project/"cast.json")[actor["cast"]]
            need(("wardrobe" in entry or entry.get("ref")=="relay") and
                 "lip_seal" in (project/"film.gd").read_text("utf8"),
                 "sealed requires the updated Relay player")
            merge(actor,contact_keys(cues,start/RATE,end/RATE),"lip_seal")
        merge(actor,widths,"lip_shape")
    merge(actor, rows)
    name = f"audio/{args.actor_id}-{uuid4().hex}.wav"
    track = dict(file=name, at=args.at, gain=args.gain, actor=args.actor_id)
    take.setdefault("audio", []).append(track)
    audio.mkdir(exist_ok=True)
    backup = publish(project, original, take, track, pcm, target)
    return dict(**track, end=end / RATE, samples=len(pcm), rate=RATE, mouth_keys=len(rows),
                peak=max(k[1] for k in rows), backup=backup, shapes=bool(args.shapes))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), allow_nan=False))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError,
            EOFError, OverflowError, wave.Error, av.error.FFmpegError) as err:
        raise SystemExit(f"GD-3D voice: {err}") from None
