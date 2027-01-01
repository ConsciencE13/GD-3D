"""Bounded least-squares fit of existing path keys to measured support phases."""
from bisect import bisect_right
from copy import deepcopy
import math

import numpy as np

from timeline import keys, need, number


def _weights(path, t, smooth):
    # Match film.gd's _pair, including the hold after the last key.
    j = bisect_right(path, t, key=lambda row: row[0]) - 1
    k = min(j + 1, len(path) - 1)
    u = (t - path[j][0]) / max(1e-6, path[k][0] - path[j][0]) if j != k else 0
    if smooth:
        u = u * u * (3 - 2 * u)
    return (j, k), (1 - u, u)


def _solve(size, indices, weights, drift, limit):
    # Each row is W(frame) - W(first). The anchor itself moves with the path.
    # Four entries suffice per row even if several refer to the same key.
    idx, w, d = np.asarray(indices), np.asarray(weights), np.asarray(drift)
    x = np.zeros((size, 2))
    damping = .001
    # ||W||_1 * ||W||_inf bounds the gradient step denominator.
    bound = np.bincount(idx.ravel(), weights=np.abs(w).ravel()).max() * 2 + damping
    for _ in range(180):
        residual = d + (x[idx] * w[:, :, None]).sum(axis=1)
        grad = damping * x
        np.add.at(grad, idx, residual[:, None, :] * w[:, :, None])
        # Preserve start/end blocking and project each key into its allowed disk.
        grad[[0, -1]] = 0
        candidate = x - grad / bound
        candidate /= np.maximum(1, np.linalg.norm(candidate, axis=1, keepdims=True) / limit)
        if np.max(np.abs(candidate - x)) < 1e-8:
            break
        x = candidate
    return x


def fit(take, poses, report, limit):
    """Adjust X/Z only. Keep endpoints, key times, Y, yaw, shots and GLBs intact."""
    need(number(limit) and limit > 0, "Expected positive finite --max-shift-m")
    draft, changes = deepcopy(take), []
    for actor in draft["actors"]:
        name = actor["id"]
        phases = [c for c in report["contacts"]
                  if c["metric"] == "drift_xz" and c["actor"] == name]
        if not any(c["intervals"] for c in phases):
            continue
        path = actor["path"]
        keys(path, 5, name + ".path")
        need(path[0][0] == 0, f"{name}: path must begin at zero")
        smooth = actor.get("ease") == "smooth"
        indices, weights, drift = [], [], []
        for c in phases:
            first, last = c["first"], c["last"]
            anchor = c["anchor_m"]
            a, b = _weights(path, first / take["fps"], smooth)
            for i in range(first + 1, last + 1):
                p = poses["frames"][i]["actors"][name][c["joint"]]
                j, w = _weights(path, i / take["fps"], smooth)
                indices.append(j + a)
                weights.append((*w, -b[0], -b[1]))
                drift.append([p[0] - anchor[0], p[2] - anchor[2]])
        shifts = _solve(len(path), indices, weights, drift, limit)
        for row, (dx, dz) in zip(path, shifts.tolist()):
            if math.hypot(dx, dz) > 1e-8:
                row[1] += dx
                row[3] += dz
                changes.append(dict(actor=name, at=row[0], delta_xz_m=[dx, dz]))
    return draft, changes
