#!/usr/bin/env python3
"""Запечь кисть rig-уровня hands: SDF assets/rig/gen_hand.py -> упрощённая сетка assets/rig/hand.npz.

Нужен только разработчику. Сборка персонажа читает готовый npz и обходится NumPy.
Дополнительно требуются scipy, scikit-image, fast-simplification.
Оси результата: T-поза правой кисти в метрах от запястья, пальцы -X, тыл +Y, большой палец +Z.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import sys

import numpy as np

HOME = Path(__file__).resolve().parents[1]
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
BONES = ("Forearm", "Hand", *(f+n for f in FINGERS for n in ("", "2", "3")))
TO_RIG = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)  # столбец (x,y,z) SDF -> риг


def source(step):
    spec = importlib.util.spec_from_file_location("gen_hand", HOME/"assets/rig/gen_hand.py")
    module = importlib.util.module_from_spec(spec)
    argv, sys.argv = sys.argv, ["gen_hand", str(step)]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = argv
    return module


def nails(gen, nu=7, nv=8):
    """Одинарные выпуклые пластины, жёстко на концевых фалангах."""
    points, tone, bones, faces = [], [], [], []
    for finger in range(5):
        n = gen.nail_dim(finger)
        u = np.sin(np.linspace(-1, 1, nu)*np.pi/2)*.999
        v = .5-.5*np.cos(np.linspace(.02, .995, nv)*np.pi)
        U, Q = np.meshgrid(u, v)
        edge = np.clip(np.minimum(1-np.abs(U), np.minimum(Q*2.2, (1-Q)*2.6))/.16, 0, 1)
        lift = np.sqrt(1-(1-edge)**2)
        grid = gen.nail_pt(n, U, Q)
        grid[..., 1] += n["s"]*(1.55*lift-.45+.8*(1-Q)**3)
        start = sum(map(len, points))
        points.append((grid@gen.F[finger]["B"][2].T+gen.F[finger]["J"][2]).reshape(-1, 3))
        tone.append((.90+.10*lift).ravel())
        bones.append(np.full(nu*nv, BONES.index(FINGERS[finger]+"3")))
        a = start+np.arange(nu*nv).reshape(nv, nu)
        q = np.stack([a[:-1, :-1], a[:-1, 1:], a[1:, 1:], a[1:, :-1]], -1).reshape(-1, 4)
        faces.append(np.concatenate([q[:, :3], q[:, [0, 2, 3]]]))
    return map(np.concatenate, (points, tone, bones, faces))


def bake(step, triangles, cuff):
    from fast_simplification import simplify
    from scipy.spatial import cKDTree
    gen = source(step)
    v, t = gen.mesh()
    ids, w = gen.weights(v, t)
    dense = np.zeros((len(v), 33))
    np.put_along_axis(dense, ids, w, 1)
    # Полукости исходника делят сгиб пополам. В риге их вес возвращается соседям.
    W = dense[:, :17].copy()
    for finger in range(5):
        for k in range(3):
            child = 2+3*finger+k
            parent = 1 if k == 0 else child-1
            half = dense[:, 17+3*finger+k]/2
            W[:, child] += half
            W[:, parent] += half
    W[:, 0] += dense[:, 32]/2
    W[:, 1] += dense[:, 32]/2
    g = gen.grad(v)
    tint = gen.colors(v, g/np.linalg.norm(g, axis=1, keepdims=True))*1.3
    t = t[(v[t][:, :, 2] < cuff).all(1)]
    keep, t = np.unique(t, return_inverse=True)
    v, W, tint, t = v[keep], W[keep], tint[keep], t.reshape(-1, 3)
    p, f = simplify(v.astype("f4"), t.astype("i4"), target_count=triangles, agg=7)
    _, near = cKDTree(v).query(p, k=4)
    W, tint = W[near].mean(1), tint[near].mean(1)
    np_, nt, nb, nf = nails(gen)
    first = len(p)
    p = np.concatenate([p, np_])
    f = np.concatenate([f, nf+first])
    W = np.concatenate([W, np.eye(17)[nb]])
    tint = np.concatenate([tint, np.repeat(nt[:, None], 3, 1)*[1.14, 1.09, 1.17]])
    # Не больше четырёх влияний, отсечь следы сглаживания.
    order = np.argsort(-W, axis=1, kind="stable")[:, :4]
    top = np.take_along_axis(W, order, 1)
    top[top < .012] = 0
    top /= top.sum(1, keepdims=True)
    p = p@TO_RIG.T/1000
    n = np.cross(p[f[:, 1]]-p[f[:, 0]], p[f[:, 2]]-p[f[:, 0]])
    centre = (p[f].mean(1)-p[:first].mean(0))
    if (n*centre).sum() < 0:
        f = f[:, ::-1]
    for span in np.split(np.arange(len(f)-len(nf), len(f)), 5):
        if n[span, 1].sum()*(1 if (n*centre).sum() >= 0 else -1) < 0:
            f[span] = f[span][:, ::-1]
    joints = np.array([F["J"] for F in gen.F])@TO_RIG.T/1000
    flex = np.array([[-(TO_RIG@B[:, 0]) for B in F["B"]] for F in gen.F])
    return dict(p=p.astype("<f4"), tint=tint.astype("<f4"), faces=f.astype("<i4"),
                bones=order.astype("u1"), weights=top.astype("<f4"), nails=np.int32(first),
                joints=joints.round(6), flex=flex.round(6))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--step", type=float, default=1.3, help="шаг SDF, мм")
    parser.add_argument("--triangles", type=int, default=4200)
    parser.add_argument("--cuff", type=float, default=26, help="запас предплечья за запястьем, мм")
    args = parser.parse_args()
    data = bake(args.step, args.triangles, args.cuff)
    with args.out.open("xb") as stream:
        np.savez_compressed(stream, **data)
    print(len(data["p"]), "вершин,", len(data["faces"]), "треугольников,", args.out)
