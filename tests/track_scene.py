"""Синтетическое видео с известным движением для test_track.py и bench_track.py."""
from fractions import Fraction as F
import json
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import reel
import reel_export


def texture(rng, side, cv2, contrast=1.):
    """Многомасштабный рисунок: пятна, плашки, мелкое зерно. Не повторяется."""
    a = np.zeros((side, side, 3), np.float32)
    for step, amp in ((64, 50), (20, 40), (7, 26), (3, 10)):
        a += cv2.resize(rng.normal(0, amp, (side//step+2, side//step+2, 3)).astype(np.float32), (side, side),
                        interpolation=cv2.INTER_CUBIC)
    for _ in range(side*side//5000):
        x, y = rng.integers(0, side, 2)
        w, h = rng.integers(8, 50, 2)
        a[y:y+h, x:x+w] += rng.normal(0, 30, 3)
    return np.clip(128+a*.7*contrast, 0, 255).astype(np.uint8)


def motion(x, y, scale=1., degrees=0., pivot=(0, 0)):
    """Аффинная матрица: pivot рисунка встаёт в точку (x, y) кадра."""
    c, s = scale*math.cos(math.radians(degrees)), scale*math.sin(math.radians(degrees))
    m = np.array([[c, -s, 0], [s, c, 0]])
    m[:, 2] = np.array([x, y])-m[:, :2]@pivot
    return m


def put(m, p):
    """Точка рисунка в долях кадра без деления на размер: от края, не от центра пикселя."""
    return m[:, :2]@p+m[:, 2]+.5


def compose(cv2, size, layers):
    """Слои (рисунок, матрица, область или None) от дальнего к ближнему."""
    image = np.zeros((size[1], size[0], 3), np.uint8)
    for tex, m, box in layers:
        m = m.astype(np.float64)
        if box is None:
            image = cv2.warpAffine(tex, m, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
            continue
        x0, y0, x1, y1 = box
        mask = np.zeros(tex.shape[:2], np.float32)
        mask[y0:y1, x0:x1] = 1
        part = cv2.warpAffine(tex, m, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT).astype(np.float32)
        alpha = cv2.warpAffine(mask, m, size, flags=cv2.INTER_LINEAR)[..., None]
        image = np.round(image*(1-alpha)+part*alpha).clip(0, 255).astype(np.uint8)
    return image


def movie(root, frames, pts, end, cuts, name="clip"):
    """MP4 с точными PTS и разметка LEDGER через собственный экспортёр проекта."""
    h, w = frames[0].shape[:2]
    meta = dict(count=len(frames), start=0, pts=list(map(str, pts)), duration=str(end), size=[w, h], rotation=0,
                video_origin="0", cuts=cuts, cut_source="manual", sha256="draft")
    raw, film, ledger = root/f"{name}.rgb", root/f"{name}.mp4", root/f"{name}_ledger"
    raw.write_bytes(b"".join(f.tobytes() for f in frames))
    reel_export.encode(meta, raw, film)
    raw.unlink()
    m = reel.inspect(film)
    ledger.mkdir()
    (ledger/"timing.json").write_text(json.dumps(dict(m, cuts=cuts, cut_source="manual")), "utf8")
    return film, ledger


def vfr(n):
    """Нерегулярная экспозиция 1/30, 1/15, 1/24 с."""
    steps = [(F(1, 30), F(1, 30), F(1, 15), F(1, 24))[i % 4] for i in range(n)]
    pts = [sum(steps[:i], F(0)) for i in range(n)]
    return pts, sum(steps, F(0))
