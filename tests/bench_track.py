"""Точность track.py на синтетике с известной истиной. Запуск: python -B tests/bench_track.py [CRF]
CRF пережимает видео сторонним ffmpeg, чтобы имитировать сжатие соцсети. Числа переносятся на живое видео лишь как ориентир."""
import argparse
import contextlib
from fractions import Fraction as F
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from track_scene import compose, motion, movie, put, texture, vfr
import reel
import track

SIZE = (720, 1280)
W, H = SIZE
N = 48


def cfr(n):
    return [F(i, 24) for i in range(n)], F(n, 24)


def sway(t, size=7):
    return np.array([size*math.sin(5.1*t)+.6*size*math.sin(11.3*t+1), size*math.sin(6.7*t+2)+.5*size*math.sin(14.1*t)])


def render(layers, t, blur=0., noise=None):
    """blur: доля кадра 1/24 с открытым затвором, среднее восьми фаз."""
    if blur:
        image = np.mean([compose(cv2, SIZE, layers(t+blur*(k-3.5)/8/24)).astype(np.float32) for k in range(8)], 0)
    else:
        image = compose(cv2, SIZE, layers(t)).astype(np.float32)
    if noise is not None:
        image = image+noise.normal(0, 5, image.shape)
    return image.clip(0, 255).round().astype(np.uint8)


def squeeze(film, ledger, crf):
    dest = film.with_name(f"{film.stem}-crf.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-i", film, "-fps_mode", "passthrough", "-enc_time_base", "-1", "-c:v", "libx264",
                    "-crf", str(crf), "-video_track_timescale", "120000", dest], check=True)
    old = json.loads((ledger/"timing.json").read_text("utf8"))
    m = reel.inspect(dest)
    if m["pts"] != old["pts"]:
        raise ValueError("ffmpeg изменил PTS")
    (ledger/"timing.json").write_text(json.dumps(dict(m, cuts=old["cuts"], cut_source="manual")), "utf8")
    return dest


def run(command, film, ledger, root, seeds=None, **options):
    out = root/(film.stem+"-"+command)
    base = dict(ledger=ledger, source=film, out=out, px=1., gap=1.5 if command == "points" else .5)
    if command == "points":
        path = root/(film.stem+".json")
        path.write_text(json.dumps(dict(version=1, seeds=seeds)), "utf8")
        base.update(seeds=path, patch=None, min=.5, sheets=False)
    else:
        base["ignore"] = []
    with contextlib.redirect_stdout(io.StringIO()):
        getattr(track, command)(argparse.Namespace(**{**base, **options}))
    plan = out/"plan.json"
    return (json.loads((out/"confidence.json").read_text("utf8")),
            track.bake(json.loads((ledger/"timing.json").read_text("utf8")), json.loads(plan.read_text("utf8")))
            if plan.exists() else None)


def score(doc, baked, truth, hidden=()):
    """Ошибки видимых точек до и после прореживания. hidden: точка закрыта, любой ответ ложный."""
    raw, kept, false, visible, pairs = [], [], [], 0, []
    for name, path in truth.items():
        rows, line = doc["rows"][name], baked["tracks"].get(name) if baked else None
        for i, p in enumerate(path):
            if p is None:
                continue
            closed = (name, i) in hidden
            visible += not closed
            r = rows[i]
            if r and not closed:
                pairs.append((r[2], float(np.hypot(*(np.array(r[:2])*SIZE-p)))))
            if line and line[i]:
                e = float(np.hypot(*(np.array(line[i])*SIZE-p)))
                (false if closed else kept).append(e)
                if not closed:
                    raw.append(float(np.hypot(*(np.array(r[:2])*SIZE-p))))
    return raw, kept, false, visible, pairs


def scenes(rng):
    wall, card, cover = texture(rng, 1500, cv2), texture(rng, 420, cv2), texture(rng, 420, cv2)
    marks = {f"p{k}_xy": np.array(p, float) for k, p in enumerate([(210, 210), (120, 150), (300, 280), (160, 300), (280, 130)])}
    box = (40, 40, 380, 380)

    def item(t):
        return motion(250+120*t, 500+90*math.sin(2*t), 1+.25*t, 20*t, (210, 210))
    still = lambda t: motion(W/2, H/2, 1, 0, (750, 750))

    def hand(t):
        d = sway(t)
        return motion(W/2+d[0], H/2+d[1], 1.02, .6*math.sin(4*t), (750, 750))
    # Закрывающая плашка проходит по всем точкам и уходит.
    blocker = lambda t: motion(-260+900*t, 560, 1, 0, (210, 210))
    yield "предмет, CFR", lambda t: [(wall, still(t), None), (card, item(t), box)], item, marks, cfr(N), {}, None
    yield "то же, VFR и ручная камера", lambda t: [(wall, hand(t), None), (card, item(t), box)], item, marks, vfr(N), {}, None
    yield "смаз 180° и шум 5/255", lambda t: [(wall, still(t), None), (card, item(t), box)], item, marks, cfr(N), \
        dict(blur=.5, noise=np.random.default_rng(3)), None
    yield "перекрытие", lambda t: [(wall, still(t), None), (card, item(t), box), (cover, blocker(t), (100, 0, 320, 420))], \
        item, marks, cfr(N), {}, blocker
    # Вторая такая же карточка остаётся на виду, пока первая закрыта.
    twin = lambda t: motion(560, 1000, 1, 0, (210, 210))
    yield "перекрытие и двойник", lambda t: [(wall, still(t), None), (card, twin(t), box), (card, item(t), box),
                                             (cover, blocker(t), (100, 0, 320, 420))], item, marks, cfr(N), {}, blocker


def main():
    crf = int(sys.argv[1]) if len(sys.argv) > 1 else None
    rng = np.random.default_rng(11)
    everything = []
    print("Сцена | видимых | измерено | медиана / 95% / макс, px | после прореживания 95% / макс | ложных под перекрытием")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for k, (title, layers, place, marks, (pts, end), look, blocker) in enumerate(scenes(rng)):
            film, ledger = movie(root, [render(layers, float(t), **look) for t in pts], pts, end, [], f"s{k}")
            film = squeeze(film, ledger, crf) if crf else film
            truth = {n: [put(place(float(t)), p) for t in pts] for n, p in marks.items()}
            hidden = set()
            if blocker:
                for n, path in truth.items():
                    for i, p in enumerate(path):
                        m = blocker(float(pts[i]))
                        u = p-.5-m[:, 2]
                        if 100 <= u[0] <= 320 and 0 <= u[1] <= 420:
                            hidden.add((n, i))
            seeds = [[n, 0, *(path[0]/SIZE)] for n, path in truth.items()]
            doc, baked = run("points", film, ledger, root, seeds)
            raw, kept, false, visible, pairs = score(doc, baked, truth, hidden)
            everything += pairs
            print(f"{title} | {visible} | {len(kept)} | {np.median(raw):.2f} / {np.percentile(raw, 95):.2f} / {max(raw):.2f} | "
                  f"{np.percentile(kept, 95):.2f} / {max(kept):.2f} | {len(false)} из {len(hidden)}"
                  + (f" (макс {max(false):.1f} px)" if false else ""))
        # Поворот плоскости в глубину: сколько градусов терпит затравка.
        card = texture(rng, 420, cv2)
        wall = texture(rng, 1500, cv2)
        angles = np.linspace(0, 75, N)

        def turn(a):
            c, s, f = math.cos(math.radians(a)), math.sin(math.radians(a)), 1400
            return np.array([[f*c+W/2*s, 0, W/2*1400], [H/2*s, f, H/2*1400], [s, 0, 1400]])@np.array(
                [[1, 0, -210], [0, 1, -210], [0, 0, 1]])
        frames = []
        for a in angles:
            image = compose(cv2, SIZE, [(wall, motion(W/2, H/2, 1, 0, (750, 750)), None)])
            part = cv2.warpPerspective(card, turn(a), SIZE, flags=cv2.INTER_AREA)
            mask = cv2.warpPerspective(np.full((420, 420), 255, np.uint8), turn(a), SIZE) > 127
            image[mask] = part[mask]
            frames.append(image)
        pts, end = cfr(N)
        film, ledger = movie(root, frames, pts, end, [], "turn")
        film = squeeze(film, ledger, crf) if crf else film
        truth = {}
        for n, p in dict(a_xy=(210, 210), b_xy=(140, 250), c_xy=(290, 170)).items():
            q = [turn(a)@[*p, 1] for a in angles]
            truth[n] = [v[:2]/v[2]+.5 for v in q]
        doc, baked = run("points", film, ledger, root, [[n, 0, *(p[0]/SIZE)] for n, p in truth.items()])
        raw, kept, false, visible, pairs = score(doc, baked, truth)
        everything += pairs
        last = {n: max(i for i, r in enumerate(baked["tracks"][n]) if r) for n in truth}
        print(f"поворот плоскости до 75° | {visible} | {len(kept)} | {np.median(raw):.2f} / {np.percentile(raw, 95):.2f} / {max(raw):.2f} | "
              f"{np.percentile(kept, 95):.2f} / {max(kept):.2f} | держится до {[round(float(angles[i])) for i in last.values()]}°")
        print("\nУверенность -> фактическая ошибка, px (все сырые ответы на видимых точках)")
        for lo, hi in ((0, .25), (.25, .5), (.5, .75), (.75, .95), (.95, 1.01)):
            e = [v for c, v in everything if lo <= c < hi]
            if e:
                print(f"[{lo}, {min(hi, 1)}): {len(e)} шт., медиана {np.median(e):.2f}, 95% {np.percentile(e, 95):.2f}, макс {max(e):.1f}")
        cameras(root, rng, crf)


def cameras(root, rng, crf):
    far, near, actor = texture(rng, 2200, cv2), texture(rng, 2200, cv2), texture(rng, 900, cv2)
    body = lambda t: (actor, motion(W*.5+60*math.sin(3*t), H*.62+25*math.sin(5*t), 1, 5*math.sin(3*t), (450, 450)), (190, 60, 710, 840))
    kinds = {
        "статичный": lambda t: motion(W/2, H/2, 1, 0, (1100, 1100)),
        "панорама": lambda t: motion(W/2-160*t, H/2+10*t, 1, 0, (1100, 1100)),
        "наезд": lambda t: motion(W/2, H/2, 1+.12*t, 0, (1100, 1100)),
        "ручная камера": lambda t: motion(W/2+sway(t)[0], H/2+sway(t)[1], 1, .4*math.sin(4*t), (1100, 1100)),
    }
    print("\nКамера | слой актёра | ответ | измерено | ошибка углов кадра 95% / макс, px")
    for k, (kind, path) in enumerate(kinds.items()):
        for person in (False, True):
            pts, end = vfr(N) if kind == "ручная камера" else cfr(N)
            frames = [render(lambda t: [(far, path(t), None)]+([body(t)] if person else []), float(t)) for t in pts]
            film, ledger = movie(root, frames, pts, end, [], f"c{k}{int(person)}")
            film = squeeze(film, ledger, crf) if crf else film
            doc, _ = run("camera", film, ledger, root)
            base = np.linalg.inv(np.vstack([path(0), [0, 0, 1]]))
            errors = []
            for i, t in enumerate(pts):
                r = doc["rows"][i]
                if r and r[4] >= .5:
                    s = track.similarity((np.vstack([path(float(t)), [0, 0, 1]])@base)[:2], (np.array(SIZE)-1)/2)
                    want = [s[0]/W, s[1]/H, *s[2:]]
                    errors.append(np.hypot(*(track.corners(r[:4], np.array(SIZE))-track.corners(want, np.array(SIZE)))[0].T).max())
            shot = doc["shots"][0]
            print(f"{kind} | {'да' if person else 'нет'} | {shot['kind']} | {shot['measured']}/{N} | "
                  f"{np.percentile(errors, 95):.2f} / {max(errors):.2f} | дрожание {shot.get('shake_px')}")


if __name__ == "__main__":
    main()
