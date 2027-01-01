#!/usr/bin/env python3
"""Build one RIG-32 actor from three independent images of the same person."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from pair import create


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', metavar='PROJECT', type=Path)
    parser.add_argument('actor_id', metavar='ID')
    parser.add_argument('--front', required=True, type=Path, help='Full-body front view')
    parser.add_argument('--side', required=True, type=Path, help='Full-body standing profile')
    parser.add_argument('--face', required=True, type=Path, help='Frontal close-up, crown to chin')
    parser.add_argument('--back', type=Path, help='Optional full-body rear view')
    parser.add_argument('--cm', type=float, default=175, help='Rig scale, 120..230 cm')
    parser.add_argument('--sleeves', choices=('short','long'), default='long')
    parser.add_argument('--pants', choices=('short','long'), default='long')
    parser.add_argument('--cargo', action='store_true', help='Add thigh pockets')
    parser.add_argument('--add', action='store_true', help='Add a new ID without replacing the take')
    args = parser.parse_args(argv)
    options = {key: getattr(args, key) for key in ('back','cm','sleeves','pants','cargo')}
    return create(args.project, args.actor_id, args.front, args.face, None, add=args.add,
                  side=args.side, view_options=options)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        raise SystemExit(f'three_views: {error}') from None
