"""Bake separate, sparse performance channels on the original video clock."""
import argparse
from bisect import bisect_right
from fractions import Fraction as F
import json
import math
from pathlib import Path
import sys

from jsonschema import Draft202012Validator
from reel import check_cuts, write

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/shotmap.schema.json").read_text("utf-8"))


def read(path):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError(f"Duplicate JSON key in {path}")
        return obj
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def clock(meta):
    times = [F(t) for t in meta["pts"]]
    end = F(meta["duration"])
    if (not times or times[0] != 0 or len(times) != meta["count"] or
            any(a >= b for a, b in zip(times, times[1:] + [end]))):
        raise ValueError("Invalid relative frame times or last duration")
    check_cuts(meta["cuts"], len(times))
    if meta["cut_source"] != "manual":
        raise ValueError("Review the cut candidates and rerun scan with --cuts first")
    return times, end


def rotation(name, size):
    """Four numbers on these channels are a quaternion x, y, z, w."""
    return size == 4 and (name.endswith((".quat", ".rot", "_rot")) or ".bone." in name)


def unit(q):
    size = math.hypot(*q)
    if size < 1e-6:
        raise ValueError(f"Zero quaternion {q}")
    return [v/size for v in q]


def slerp(a, b, t):
    dot = min(1., sum(x*y for x, y in zip(a, b)))
    angle = math.acos(dot)
    if angle < 1e-6:
        return b if t else a
    return [(x*math.sin((1-t)*angle)+y*math.sin(t*angle))/math.sin(angle) for x, y in zip(a, b)]


def slopes(ts, ys):
    """Monotone cubic tangents (Fritsch-Carlson) on uneven exposures: speed is continuous
    through each key, and no value leaves the range of its two neighbouring keys."""
    h = [b-a for a, b in zip(ts, ts[1:])]
    d = [(b-a)/c for a, b, c in zip(ys, ys[1:], h)]
    if len(d) < 2:
        return d*2
    def edge(h0, h1, d0, d1):
        m = ((2*h0+h1)*d0-h0*d1)/(h0+h1)
        if m*d0 <= 0:
            return 0.
        return 3*d0 if d0*d1 <= 0 and abs(m) > 3*abs(d0) else m
    inner = []
    for h0, h1, d0, d1 in zip(h, h[1:], d, d[1:]):
        a, b = 2*h1+h0, h1+2*h0
        inner.append((a+b)/(a/d0+b/d1) if d0*d1 > 0 else 0.)
    return [edge(h[0], h[1], d[0], d[1]), *inner, edge(h[-1], h[-2], d[-1], d[-2])]


def hermite(t, span, a, b, ma, mb):
    value = a+t*t*(3-2*t)*(b-a) + span*t*(1-t)*((1-t)*ma-t*mb)
    return min(max(value, min(a, b)), max(a, b))  # Rounding only. The curve itself is monotone.


def upright(meta):
    """Отказать до разметки и съёмки: такой дубль reel_export.py encode всё равно не примет."""
    width, height = meta["size"]
    if meta.get("rotation"):
        raise ValueError(f"Ролик повёрнут метаданными на {meta['rotation']}°, дубль по нему ляжет боком. "
                         "Сохрани прямую копию (например, ffmpeg -i ролик.mp4 копия.mp4) и разметь заново уже её")
    if width % 2 or height % 2:
        raise ValueError(f"Кадр нечётного размера {width}x{height}, такой дубль не закодировать. "
                         "Обрежь копию ролика до чётных сторон и разметь заново уже её")


def bake(meta, plan):
    error = next(Draft202012Validator(SCHEMA).iter_errors(plan), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    ts, end = clock(meta)
    n, cuts = len(ts), meta["cuts"]
    shot = [bisect_right(cuts, i) for i in range(n)]
    values = {}
    review = {0, n-1, *cuts, *(i-1 for i in cuts)}
    for name, runs in plan["tracks"].items():
        rows = values[name] = [None]*n
        size = len(runs[0]["keys"][0])
        if name.endswith("_xy") and size not in (3, 4):
            raise ValueError(f"{name}: expected frame, x, y and an optional depth in metres")
        turn = rotation(name, size-1)
        last = -1
        for run in runs:
            keys, mode = run["keys"], run.get("mode", "linear")
            lo = keys[0][0]
            for key in keys:
                i, *row = key
                if (type(i) is not int or not last < i < n or len(key) != size or
                        not all(math.isfinite(x) for x in row)):
                    raise ValueError(f"{name}: invalid or overlapping key {key}")
                if shot[lo] != shot[i]:
                    raise ValueError(f"{name}: split the segment at the cut before {i}")
                rows[i] = row
                last = i
                review.add(i)
            if turn:
                # q and -q are the same orientation. Interpolate along the shorter arc.
                fixed = []
                for i, *row in keys:
                    q = unit(row)
                    if fixed and sum(x*y for x, y in zip(q, fixed[-1][1:])) < 0:
                        q = [-v for v in q]
                    rows[i] = q
                    fixed.append([i, *q])
                keys = fixed
            stamps = [float(ts[i]) for i, *_ in keys]
            tangents = ([slopes(stamps, column) for column in list(zip(*keys))[1:]]
                        if mode == "spline" and len(keys) > 1 else None)
            for k, ((a, *left), (b, *right)) in enumerate(zip(keys, keys[1:])):
                for i in range(a+1, b):
                    t = float((ts[i]-ts[a]) / (ts[b]-ts[a]))
                    if mode == "hold":
                        t = 0.
                    elif mode == "smooth":
                        t = t*t*(3-2*t)
                    if tangents:
                        row = [hermite(t, stamps[k+1]-stamps[k], x, y, m[k], m[k+1])
                               for x, y, m in zip(left, right, tangents)]
                        rows[i] = unit(row) if turn else row
                    elif turn:
                        rows[i] = slerp(left, right, t)
                    else:
                        rows[i] = [x+(y-x)*t for x, y in zip(left, right)]
    events = plan.get("events", [])
    for i, name in events:
        if type(i) is not int or not 0 <= i < n:
            raise ValueError(f"Event {name} is outside the video")
        review.update(range(max(0, i-1), min(i+2, n)))
    return dict(version=1, source_sha256=meta["sha256"], pts=list(map(float, ts)),
                duration=float(end), size=meta["size"], shot=shot, tracks=values,
                events=events, review=sorted(review))


def compare(doc, measured, tolerance):
    """Compare only specified screen anchors. Report missing observations separately."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Expected a nonnegative pixel tolerance")
    w, h = doc["size"]
    count = len(doc["pts"])
    if (not isinstance(measured, dict) or measured.get("source_sha256") != doc["source_sha256"]
            or measured.get("size") != doc["size"] or len(measured.get("pts",[])) != count
            or not all(math.isclose(a,b,rel_tol=0.,abs_tol=1e-10)
                       for a,b in zip(measured.get("pts",[]), doc["pts"]))):
        raise ValueError("Projection and target clocks, size or source differ")
    errors, missing, checked = [], [], 0
    summary = {}
    for name, target in doc["tracks"].items():
        if not name.endswith("_xy"):
            continue
        obs = measured["tracks"].get(name, [None]*count)
        if not isinstance(obs, list) or len(obs) != count or len(target) != count:
            raise ValueError(f"{name}: one observation slot per frame required")
        for i, (a,b) in enumerate(zip(target, obs)):
            if a is None:
                continue
            if b is None:
                missing.append([i, name])
                continue
            if (not isinstance(b, list) or len(b) != 2 or
                    not all(type(v) in (int,float) and math.isfinite(v) for v in b)):
                raise ValueError(f"Invalid projection: {name} at {i}")
            delta = math.hypot((b[0]-a[0])*w, (b[1]-a[1])*h)
            checked += 1
            if name not in summary or delta > summary[name]["max_px"]:
                summary[name] = dict(max_px=delta, frame=i)
            if delta > tolerance:
                errors.append(dict(frame=i, shot=doc["shot"][i], track=name, px=delta))
    return dict(checked=checked, missing=missing, outside=errors, worst=summary,
                within_tolerance=bool(checked and not errors and not missing), visual_review="pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("bake")
    build.add_argument("ledger", type=Path)
    build.add_argument("plan", type=Path)
    qa = sub.add_parser("check")
    qa.add_argument("baked", type=Path)
    qa.add_argument("measured", type=Path)
    qa.add_argument("--px", type=float, required=True)
    for item in [qa,build]:
        item.add_argument("dest", type=Path)
    args = parser.parse_args()
    if args.cmd == "bake":
        meta = read(args.ledger / "timing.json")
        upright(meta)
        doc = bake(meta, read(args.plan))
        args.dest.parent.mkdir(parents=True, exist_ok=True)
        write(args.dest, doc)
        print(len(doc["pts"]), "frames,", len(doc["tracks"]), "tracks")
        return 0
    report = compare(read(args.baked), read(args.measured), args.px)
    args.dest.parent.mkdir(parents=True, exist_ok=True)
    write(args.dest, report)
    print(report["checked"], "measured,", len(report["missing"]), "missing,", len(report["outside"]), "outside")
    return 0 if report["within_tolerance"] else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, OverflowError, ZeroDivisionError) as exc:
        sys.exit(f"shotmap: {exc}")
