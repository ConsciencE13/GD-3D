"""Measure RIG-32 support and wrist errors in a full Godot check report."""
import argparse
from bisect import bisect_left, bisect_right
import hashlib
import json
import math
from pathlib import Path
import sys

from jsonschema import Draft202012Validator

from cast import HOME, read, valid_id
from timeline import board, events, keys, need, number, review


SCHEMA = read(HOME / "schemas/contacts.schema.json")
VALIDATOR = Draft202012Validator(SCHEMA)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, f"Repeated JSON key {key}")
        result[key] = value
    return result


def _load(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)


def _grid(take, rows):
    fps, duration = take["fps"], take["duration"]
    need(take["version"] == "0.1" and type(fps) is int and fps > 0
         and number(duration) and duration > 0, "Invalid take or time base")
    count = max(1, math.ceil(duration * fps - 1e-7))
    need(len(rows) == count, "Expected a complete gd.py check report")
    list(events(take["shots"], duration, "shots"))
    actors = set()
    for actor in take["actors"]:
        name = valid_id(actor["id"])
        need(name not in actors, f"Duplicate actor {name}")
        actors.add(name)
        if actor.get("clips"):
            list(events(actor["clips"], duration, name + ".clips"))
    board(take, count)
    # Use the film grid for comparisons, never rounded JSON timestamps.
    times = [i / fps for i in range(count)]
    warnings = review(take, rows, times)
    for i, row in enumerate(rows):
        need(number(row["t"]) and abs(row["t"] - times[i]) < min(1e-5, .5 / fps),
             f"Invalid frame time at {i}")
    return times, actors, warnings


def _target(target, contact, times, rows, actors):
    if isinstance(target, list):
        need(all(map(number, target)), "Invalid target coordinates")
        return lambda i: target
    if "keys" in target:
        track = target["keys"]
        keys(track, 4, contact["id"] + ".target")
        need(track[0][0] <= contact["start"] and track[-1][0] >= contact["end"],
             f"{contact['id']}: target keys must span the window")

        def interpolate(i):
            t = times[i]
            j = bisect_right(track, t, key=lambda key: key[0])
            a, b = track[j - 1], track[j]
            u = (t - a[0]) / (b[0] - a[0])
            return [x + (y - x) * u for x, y in zip(a[1:], b[1:])]

        return interpolate
    other, joint = target["actor"], target["joint"]
    need(other in actors and (other, joint) != (contact["actor"], contact["joint"]),
         f"{contact['id']}: invalid target actor or self reference")
    return lambda i: rows[i]["actors"][other][joint][:3]


def _measure(contact, rows, actors, times, duration):
    name, actor, joint = (contact[k] for k in ("id", "actor", "joint"))
    start, end, tol = (contact[k] for k in ("start", "end", "tolerance_m"))
    need(actor in actors, f"{name}: unknown actor {actor}")
    need(all(map(number, (start, end, tol))) and start < end <= duration,
         f"{name}: invalid window or tolerance")
    first, stop = bisect_left(times, start), bisect_left(times, end)
    support = joint.startswith("Boot")
    need(stop - first >= (2 if support else 1), f"{name}: too few samples")
    result = dict(contact, first=first, last=stop - 1, intervals=[], failed_frames=0)
    if support:
        origin = rows[first]["actors"][actor][joint][:3]
        result.update(anchor_m=origin, metric="drift_xz", max_height_change_m=0)
    else:
        target_at = _target(contact["target"], contact, times, rows, actors)
        result["metric"] = "distance_xyz"
    errors = {}
    for i in range(first, stop):
        pos = rows[i]["actors"][actor][joint][:3]
        target = origin if support else target_at(i)
        delta = [v - ref for v, ref in zip(pos, target)]
        if support:
            result["max_height_change_m"] = max(result["max_height_change_m"], abs(delta[1]))
        error = math.hypot(*(delta[::2] if support else delta))
        need(number(error), f"{name}: non-finite error at frame {i}")
        errors[i] = error
        if error > result.get("peak_m", -1):
            result.update(peak_m=error, peak_frame=i, delta_at_peak_m=delta)
        if error > tol:
            result["failed_frames"] += 1
            intervals = result["intervals"]
            if not intervals or intervals[-1]["last"] + 1 != i:
                intervals.append(dict(first=i, peak_frame=i, peak_m=error))
            run = intervals[-1]
            run["last"] = i
            if error > run["peak_m"]:
                run.update(peak_frame=i, peak_m=error)
    return result, errors


def analyze(take, poses, plan, *, take_sha256=None):
    """Return measurements in metres. Frame indices in the report are inclusive."""
    if "take_sha256" in poses:
        need(take_sha256 and poses["take_sha256"] == take_sha256,
             "Stale poses: take_sha256 mismatch. Repeat gd.py check for this take")
    error = next(VALIDATOR.iter_errors(plan), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    rows = poses["frames"]
    times, actors, warnings = _grid(take, rows)
    if "take_sha256" not in poses:
        warnings.append("Legacy poses without take_sha256: source take not verified")
    changes = [(s["at"], "shot", None) for s in take["shots"][1:]]
    for actor in take["actors"]:
        changes.extend((c["at"], "clip", actor["id"]) for c in actor.get("clips", [])[1:])
    boundaries = []
    samples = {}
    for at, kind, role in sorted(changes):
        i = bisect_left(times, at)
        for frame in (i - 1, i):
            row = rows[frame]
            samples[frame] = dict(frame=frame, t=times[frame], shot=row["shot"], errors_m={},
                                  xyz_m={a: {j: p[:3] for j, p in bones.items()}
                                         for a, bones in row["actors"].items()})
        boundaries.append(dict(at=at, kind=kind, actor=role, before=i - 1, after=i))
    contacts = []
    ids = set()
    for c in plan["contacts"]:
        need(c["id"] not in ids, f"Duplicate contact id: {c['id']}")
        ids.add(c["id"])
        result, errors = _measure(c, rows, actors, times, take["duration"])
        contacts.append(result)
        for i in samples.keys() & errors.keys():
            samples[i]["errors_m"][c["id"]] = errors[i]
    return dict(version="1.0", engine=poses.get("engine"), take_sha256=poses.get("take_sha256"),
                fps=take["fps"], frames=len(rows),
                ok=not any(c["intervals"] for c in contacts), contacts=contacts,
                boundaries=boundaries, samples=[samples[i] for i in sorted(samples)], warnings=warnings)


def _save(path, data):
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as stream:
        stream.write(payload + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, epilog=(
        "Exit 0: within tolerance. Exit 1: deviations recorded. Exit 2: input/output error. "
        "Always rerun gd.py check on a draft before accepting it."))
    ap.add_argument("take", type=Path, help="take.json used for check")
    ap.add_argument("poses", type=Path, help="poses.json from gd.py check")
    ap.add_argument("plan", type=Path, help="contact windows, targets and tolerances")
    ap.add_argument("--out", type=Path, required=True, help="new report file")
    ap.add_argument("--fit-path", type=Path, help="new draft take with XZ support corrections")
    ap.add_argument("--max-shift-m", type=float, help="required with --fit-path, per-key bound")
    args = ap.parse_args(argv)
    need((args.fit_path is None) == (args.max_shift_m is None),
         "Specify --fit-path and --max-shift-m together")
    outputs = [p.resolve() for p in (args.out, args.fit_path) if p]
    need(len(set(outputs)) == len(outputs) and not any(p.exists() for p in outputs),
         "Use distinct new output paths")
    raw, plan_bytes = args.take.read_bytes(), args.plan.read_bytes()
    take, poses, plan = _load(raw), _load(args.poses.read_bytes()), _load(plan_bytes)
    report = analyze(take, poses, plan, take_sha256=hashlib.sha256(raw).hexdigest())
    report["plan_sha256"] = hashlib.sha256(plan_bytes).hexdigest()
    if args.fit_path:
        from motion_fit import fit
        draft, report["draft_changes"] = fit(take, poses, report, args.max_shift_m)
        report["max_shift_m"] = args.max_shift_m
        if not report["draft_changes"]:
            report["warnings"].append("Unchanged draft: no failing support with adjustable keys")
        _save(args.fit_path, draft)
    _save(args.out, report)
    failed = [c["id"] for c in report["contacts"] if c["intervals"]]
    print(json.dumps(dict(ok=report["ok"], failed=failed, warnings=report["warnings"], out=str(args.out))))
    return int(bool(failed))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError, AttributeError) as exc:
        print(f"contacts: {exc}", file=sys.stderr)
        sys.exit(2)
