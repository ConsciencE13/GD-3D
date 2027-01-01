"""Convert the authenticated Relay mesh to an editable native actor and detachable pieces."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np

import atelier
import cast
import native
import relay_parts
from timeline import need


def geometry():
    # This is an explicit migration of Relay. No other character mesh is used.
    _, _, digest, atlas, arrays = atelier.inputs("relay")
    need(digest == relay_parts.SOURCE_SHA256, "Unrecognized Relay revision")
    p, n, uv, rgb, ids, weights, tri = arrays
    ids_by_part = relay_parts.groups(arrays)
    head = ids[:,0] == 5
    face = np.unique(tri[ids_by_part["face"]])
    # Place the rest of the head after the facial surface. This keeps all
    # twelve shapes confined to the same regions as the native sheet builder.
    need(head[face].all(), "Face must follow Head")
    extra = head.copy()
    extra[face] = False
    order = np.r_[np.flatnonzero(~head), face, np.flatnonzero(extra)]
    inverse = np.empty(len(p),dtype="<i4")
    inverse[order] = np.arange(len(p))
    groups, blocks, start = [], [], 0
    for section, keys in relay_parts.sections.items():
        for key in keys:
            rows = ids_by_part[key]
            groups.append(dict(key=key,title=relay_parts.titles[key],section=section,
                               start=start,count=int(3*len(rows))))
            blocks.append(rows)
            start += int(3*len(rows))
    sequence = np.concatenate(blocks)
    need(np.array_equal(np.sort(sequence),np.arange(len(tri))),"Incomplete wardrobe")
    packed = [a[order] for a in (p,n,uv,rgb,ids,weights)] + [inverse[tri[sequence]]]
    need(np.array_equal(order[packed[-1]],tri[sequence]), "Triangle permutation")
    # 1.800 m is the measured height. Local rest offsets and Hips translations
    # already correspond to rig.npz at 1.0, not a second 180/176.9 scaling.
    info = dict(head_start=int((~head).sum()),face_count=len(face),hair_ranges=[],
                pendant=False,portrait="relay",landmarks_mm=[1602.,1564.,1478.4],parts=groups)
    return packed, atlas, info


class Relay:
    def build(self, source, alias, spec):
        arrays,atlas,info=geometry()
        recipe = dict(format="gd-3d-relay/1",cm=180.,body={"cut":"polo"},head={"speech":"relay-bite/1"},
                      source_sha256=relay_parts.SOURCE_SHA256,parts=info["parts"])
        return recipe,native.pack_geometry(source/"base.gdseed",arrays,atlas,1.,1.,
                                          [1532.,135.5,33.,9.5],info)


def create(project, alias="relay"):
    return native.create(project.resolve(),alias,None,references=Relay())


if __name__=="__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project",type=Path)
    cli.add_argument("--id",default="relay")
    args=cli.parse_args()
    print(json.dumps(create(args.project,args.id),ensure_ascii=False))
