"""Align user audio or encode Godot RGB8 with the exact exposure clock from reel.py."""
import argparse
from bisect import bisect_right
from contextlib import ExitStack
from fractions import Fraction as F
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import wave

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import reel
from shotmap import clock, read

RATE = 48000
EDGE_FRAMES = 2


def aligned(path, origin, samples):
    """PCM16 stereo. Silence is permitted only at the ends. Reject inner clock breaks."""
    size = 0
    start = None
    rs = av.AudioResampler(format="s16", layout="stereo", rate=RATE)
    data = np.zeros((samples, 2), dtype="<i2")
    with av.open(str(path)) as source:
        if not source.streams.audio:
            raise ValueError("Missing audio track")
        def blocks():
            for frame in source.decode(audio=0):
                yield from rs.resample(frame)
            yield from rs.resample(None)
        for frame in blocks():
            index = round((reel.at(frame) - origin)*RATE)
            if start is None:
                start = index
            if index >= samples:
                break
            if index != start+size:
                raise ValueError(f"Audio discontinuity at sample {index}")
            lo, hi = max(0,index), min(samples,index+frame.samples)
            if lo < hi:
                data[lo:hi] = frame.to_ndarray().reshape(-1,2)[lo-index:hi-index]
            size += frame.samples
            if index+frame.samples >= samples:
                break
    if start is None or start >= samples or start+size <= 0:
        raise ValueError("Audio does not overlap the video window")
    return data, dict(samples=samples, lead=max(0,start), tail=max(0,samples-start-size))


def sound(meta, source, dest, pad):
    if os.path.lexists(dest):
        raise ValueError(f"Нужен свободный путь WAV, такой файл уже есть: {dest}")
    if reel.digest(source) != meta["sha256"]:
        raise ValueError("Wrong source for timing.json")
    _, end = clock(meta)
    pcm, info = aligned(source, F(meta["video_origin"]), round(end*RATE))
    # Перекодированные ролики часто теряют кадр-другой звука на краю. Больше двух кадров — уже не тот файл.
    span = end*RATE/meta["count"]
    edges = (info["lead"],info["tail"])
    short = max(edges) <= EDGE_FRAMES*span
    info.update(lead_frames=round(float(edges[0]/span),3),tail_frames=round(float(edges[1]/span),3),
                silence="none" if not any(edges) else "tolerance" if short else "pad")
    if not pad and not short:
        raise ValueError(f"Uncovered audio edges {info}. Inspect before using --pad")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open("xb") as fh, wave.open(fh,"wb") as track:
        track.setparams((2,2,RATE,0,"NONE","not compressed"))
        track.writeframes(pcm.tobytes())
    return info


def audio_block(track, stream, pos, n):
    buf = track.readframes(n)
    if len(buf) != n*4:
        raise ValueError("Truncated PCM")
    frame = av.AudioFrame.from_ndarray(np.frombuffer(buf, "<i2").reshape(1,-1), format="s16", layout="stereo")
    frame.pts, frame.time_base, frame.sample_rate = pos, F(1,RATE), RATE
    return stream.encode(frame)


def pair_frame(ref, rgb, i, shot, w, h):
    canvas = Image.new("RGB",(2*w+4,h+46),"#17171f")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=max(8,min(17,w//19)))
    draw.text((12,14),f"REF    /    {shot:02d}",font=font,fill="#eae3da")
    draw.text((w+16,14),f"GODOT    /    {i:05d}",font=font,fill="#f6c489")
    for x,frame in [(0,ref),(w+4,rgb)]:
        canvas.paste(frame.to_image(width=w,height=h,interpolation="BICUBIC",src_colorspace=reel.matrix(frame)),(x,46))
    return av.VideoFrame.from_image(canvas)


def draft_size(meta, raw):
    """Размер черновика берём из записки take.py render, а не угадываем по длине файла."""
    note = raw.with_name(raw.name+".json")
    if not note.is_file():
        raise ValueError(f"Для --draft нужен {note.name} рядом с кадрами. Его пишет take.py render --width")
    shot = read(note)
    if shot["source_sha256"] != meta["sha256"]:
        raise ValueError("Черновик снят по другой разметке, чем эта папка ledger")
    if shot["frames"] != list(range(meta["count"])):
        raise ValueError("Черновику нужны все кадры: сними его без --frames")
    width, height = shot["size"]
    full_w, full_h = meta["size"]
    if not (type(width) is type(height) is int and 2 <= width <= full_w and 2 <= height <= full_h
            and not width % 2 and not height % 2):
        raise ValueError(f"Черновик {width}x{height}: нужны чётные стороны не больше {full_w}x{full_h}")
    if abs(width*full_h/(height*full_w)-1) > .01:      # тот же допуск, что у likeness.py
        raise ValueError(f"Пропорции черновика {width}x{height} расходятся с референсом {full_w}x{full_h}")
    return width, height


def encode(meta, raw, dest, wav=None, pair=None, draft=False):
    times, end = clock(meta)
    width, height = meta["size"]
    if meta["rotation"] or min(width,height)<2 or width%2 or height%2:
        raise ValueError("Use unrotated even-sized RGB8 and its corresponding ledger")
    if draft:
        width, height = draft_size(meta, raw)
    if raw.stat().st_size != width*height*3*len(times):
        raise ValueError(f"Wrong RGB8 length: ждём {len(times)} кадров {width}x{height}"
                         + ("" if draft else ". Черновик меньшего размера кодируется ключом --draft"))
    if dest.suffix.lower() != ".mp4" or os.path.lexists(dest):
        raise ValueError("Choose a free MP4 path")
    if pair and reel.digest(pair) != meta["sha256"]:
        raise ValueError("Wrong reference")
    ticks = 1
    for t in [*times,end]:
        ticks = math.lcm(ticks,t.denominator)
        if math.lcm(ticks,RATE) > 2147483647:
            raise ValueError("Exposure time base cannot be represented exactly")
    # A finer video time base avoids MP4 rounding at very low nominal rates.
    ticks = math.lcm(ticks, 1000) if math.lcm(ticks, RATE, 1000)<=2147483647 else ticks
    unit = F(1,ticks)
    stamps = [int(t*ticks) for t in times+[end]]
    spans = {a:b-a for a,b in zip(stamps,stamps[1:])}
    rate = 1 / sorted([b-a for a,b in zip(times,times[1:]+[end])])[len(times)//2]
    samples = round(end*RATE) if wav else 0
    tw = min(width,540)
    th = 2*round(height*tw/(2*width))
    size = [tw*2+4,th+46] if pair else [width,height]
    dest.parent.mkdir(parents=True,exist_ok=True)
    with ExitStack() as stack:
        if os.name == "nt":
            # A Windows rename preserves the source ACL. Use a sibling file so
            # both movies inherit the actual output directory's permissions.
            with tempfile.NamedTemporaryFile(dir=dest.parent,prefix=".gd3d-",
                                             suffix=".partial.mp4",delete=False) as temp:
                path = Path(temp.name)
                stack.callback(path.unlink,missing_ok=True)
        else:
            folder = stack.enter_context(tempfile.TemporaryDirectory(dir=dest.parent))
            path = Path(folder)/"film.mp4"
        if wav:
            track = stack.enter_context(wave.open(str(wav),"rb"))
            if track.getparams()[:4] != (2,2,RATE,samples) or not samples:
                raise ValueError(f"Expected PCM16 stereo 48 kHz with {samples} samples per channel")
        if pair:
            frames = reel.sequence(pair,meta["start"],len(times))
            stack.callback(frames.close)
        options = {"movflags":"+faststart","movie_timescale":str(math.lcm(RATE,ticks))}
        with raw.open("rb") as data, av.open(str(path),"w",options=options) as mux:
            v = mux.add_stream("libx264",rate=rate)
            v.codec_context.width,v.codec_context.height = size
            v.codec_context.pix_fmt = "yuv420p"
            # Tag and convert as BT.709. Untagged BT.601 shifts hue against the reference.
            v.codec_context.colorspace = v.codec_context.color_trc = v.codec_context.color_primaries = 1
            v.codec_context.color_range = 1
            to_yuv = av.video.reformatter.VideoReformatter()
            v.codec_context.thread_count = 5
            v.codec_context.max_b_frames = 0
            v.time_base = v.codec_context.time_base = unit
            v.codec_context.options = {"crf":"16","preset":"fast" if not pair else "veryfast"}
            if wav:
                a = mux.add_stream("aac",rate=RATE)
                a.codec_context.layout, a.codec_context.bit_rate = "stereo",192000
            def video(frame=None):
                for packet in v.encode(frame):
                    packet.duration = spans[packet.pts]
                    mux.mux(packet)
            pos = 0
            for i,t in enumerate(times):
                pixels = np.frombuffer(data.read(width*height*3),np.uint8).reshape(height,width,3)
                frame = av.VideoFrame.from_ndarray(pixels,format="rgb24")
                if pair:
                    ref = next(frames)
                    if reel.at(ref) != F(meta["video_origin"])+t:
                        raise ValueError(f"Reference clock mismatch at {i}")
                    frame = pair_frame(ref,frame,i,1+bisect_right(meta["cuts"],i),tw,th)
                frame = to_yuv.reformat(frame,format="yuv420p",dst_colorspace="ITU709",
                                        src_color_range="JPEG",dst_color_range="MPEG",threads=1)
                frame.pts, frame.time_base = stamps[i],unit
                video(frame)
                while pos<samples and pos*ticks<stamps[i+1]*RATE:
                    n = min(1024,samples-pos)
                    mux.mux(audio_block(track,a,pos,n))
                    pos += n
            video()
            if wav:
                mux.mux(a.encode())
        check = reel.inspect(path)
        if (check["size"] != size or list(map(F,check["pts"])) != times or F(check["duration"]) != end or
                F(check["video_origin"]) or check["damaged"] or check["audio_streams"] != int(bool(wav))):
            raise ValueError("Decoded video does not match exposure clock")
        if wav:
            with av.open(str(path)) as result:
                count = 0
                for block in result.decode(audio=0):
                    if reel.at(block)*RATE != count or block.sample_rate != RATE or block.is_corrupt:
                        raise ValueError(f"Broken AAC clock at {count}")
                    count += block.samples
                if count != samples:
                    raise ValueError(f"AAC length mismatch {count}/{samples}")
        if os.name == "nt":
            path.rename(dest)
        else:
            os.link(path,dest)
    return dict(frames=len(times),duration=str(end),size=size,samples=samples,sha256=check["sha256"],
                **({"draft": True} if draft else {}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="cmd",required=True)
    audio=commands.add_parser("sound")
    audio.add_argument("--pad",action="store_true")
    film=commands.add_parser("encode")
    film.add_argument("--pair",type=Path,help="Reference for a labelled side-by-side instead of a master")
    film.add_argument("--wav",type=Path)
    film.add_argument("--draft",action="store_true",
                      help="Черновик меньшего размера для likeness.py; размер берётся из RGB.json. Не для сдачи")
    for cmd in (audio,film):
        cmd.add_argument("ledger",type=Path)
        cmd.add_argument("source" if cmd is audio else "rgb",type=Path)
        cmd.add_argument("dest",type=Path)
    args=parser.parse_args()
    meta=read(args.ledger/"timing.json")
    if args.cmd=="sound":
        return sound(meta,args.source,args.dest,args.pad)
    return encode(meta,args.rgb,args.dest,args.wav,args.pair,args.draft)


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main()))
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, wave.Error, av.FFmpegError) as exc:
        sys.exit(f"reel_export: {exc}")
