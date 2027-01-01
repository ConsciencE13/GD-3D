"""Isolate one subject per file and fit depth from the standing side view."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from timeline import need


@dataclass
class Views:
    front: Image.Image
    face: Image.Image
    face_bg: list
    marks: dict
    inputs: dict
    sections: dict
    back: Image.Image | None = None


def _border(pixels):
    return np.concatenate((pixels[0], pixels[-1], pixels[1:-1, 0], pixels[1:-1, -1]))


def _silhouette(image, role):
    small = image.copy()
    small.thumbnail((1536, 1536), Image.Resampling.BILINEAR)
    rgb = np.asarray(small.convert('RGB'), dtype=np.int16)
    alpha = np.asarray(small.getchannel('A')) if small.mode == 'RGBA' else None
    if alpha is not None and np.mean(_border(alpha) < 16) >= .95:
        mask = alpha >= 96
        bg = [245, 245, 245]
        background = 'alpha'
    else:
        bg = np.median(_border(rgb), axis=0).astype(np.int16).tolist()
        mask = np.max(abs(rgb-np.array(bg, dtype=np.int16)), axis=2) > 26
        need(_border(mask).mean() < .05, f'{role}: use a plain background and leave a margin')
        background = 'solid'
    if alpha is not None:
        canvas = Image.new('RGB', image.size, tuple(bg))
        canvas.paste(image, mask=image.getchannel('A'))
        image = canvas

    # Remove isolated compression noise before looking for the outer contour.
    mask = np.asarray(Image.fromarray(mask.astype('uint8')).filter(ImageFilter.MedianFilter(3))) > 0
    rows = np.flatnonzero(mask.sum(1) >= 3)
    cols = np.flatnonzero(mask.sum(0) >= 3)
    need(len(rows) and len(cols), f'{role}: empty image or insufficient background contrast')
    y, b = int(rows[0]), int(rows[-1])+1
    x, r = int(cols[0]), int(cols[-1])+1
    h, w = b-y, r-x
    need(y > 0 and x > 0 and b < small.height and r < small.width,
         f'{role}: silhouette touches the image edge, leave a margin')
    mask = mask[y:b, x:r]
    need(len(rows) >= .96*h and len(cols) >= .95*w and .065 < mask.mean() < .98,
         f'{role}: expected one continuous silhouette')
    sx, sy = image.width/small.width, image.height/small.height
    box = [round(x*sx), round(y*sy), round(r*sx), round(b*sy)]
    width, height = box[2]-box[0], box[3]-box[1]
    min_height, min_ratio, max_ratio = {
        'front': (128, .17, 1.4), 'side': (128, .07, .40), 'face': (48, .48, 1.30),
        'back': (128, .17, 1.4)
    }[role]
    need(height >= min_height and width >= 24 and min_ratio <= width/height <= max_ratio,
         f'{role}: check the view and framing (minimum subject height {min_height} px)')
    if role != 'face':
        crown = mask[round(.04*h):round(.10*h)]
        chest = mask[round(.25*h):round(.34*h)]
        head_w = np.median(crown.sum(1))/h
        chest_w = np.median(chest.sum(1))/h
        need(.035 < head_w < .22 and .055 < chest_w < .51 and head_w < 1.16*chest_w,
             f'{role}: expected an upright full-body view')
        if role in ('front','back'):
            need(mask[round(.28*h):round(.49*h), w//2].mean() > .78,
                 f'{role}: centre the body and include just one person')
    info = dict(px=list(image.size), box=box, background=background,
                coverage=round(float(mask.mean()), 4))
    return image, bg, info, mask


def _sections(mask, box):
    # Height from crown and local diameter in the 1.769 m bind mesh. Use
    # the median over a thin band so a stray edge does not resize a limb.
    regions = [('chest', .275, .268), ('waist', .38, .230), ('hips', .50, .260),
               ('thigh', .615, .214), ('calf', .82, .180)]
    out = {}
    h = len(mask)
    for name, at, base in regions:
        band = mask[round((at-.015)*h):round((at+.015)*h)]
        width = band.shape[1]-np.argmax(band, axis=1)-np.argmax(band[:, ::-1], axis=1)
        # Ignore empty rows, disconnected limbs and narrow specks.
        valid = (band.sum(1) >= .70*width) & (width > .025*h) & (width < .34*h)
        need(valid.mean() >= .65, f'side: cannot measure {name}, check the standing profile')
        ratio = float(np.median(width[valid]))/h
        measured = 1.769*ratio
        # Clothing and a hanging arm may thicken the contour. A smooth
        # bound retains small differences even on bulky costumes.
        scale = 1 + .32*np.tanh((measured/base-1)/.52)
        out[name] = dict(at=at, row_px=round(box[1]+at*(box[3]-box[1])),
                         measured_fraction=round(ratio, 6), scale=round(float(scale), 6),
                         samples=int(valid.sum()))
    return out


def prepare(front, side, face, load_image, *, back=None, cm=175, sleeves='long', pants='long', cargo=False):
    inputs, seen, textures = {}, set(), {}
    sources = [('front', front), ('side', side), ('face', face)]
    if back is not None:
        sources.append(('back',back))
    for role, path in sources:
        try:
            # Decode the bytes we hash. Replacing a source during the build
            # cannot silently put another image's digest into its receipt.
            raw = Path(path).read_bytes()
            image = load_image(io.BytesIO(raw), keep_alpha=True)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise ValueError(f'{role}: {path}: {error}') from error
        image, bg, info, mask = _silhouette(image, role)
        key = image.size, hashlib.sha256(image.tobytes()).digest()
        need(key not in seen, f'{role}: use different images')
        seen.add(key)
        inputs[role] = dict(info, sha256=hashlib.sha256(raw).hexdigest())
        if role == 'side':
            sections = _sections(mask, info['box'])
        else:
            textures[role] = image, bg
    box = inputs['front']['box']
    pose = 'T' if box[2]-box[0] > .72*(box[3]-box[1]) else 'A'
    marks = dict(cm=cm, body=dict(front=box, pose=pose, gear='none', sleeves=sleeves, pants=pants, cargo=cargo),
                 head=dict(front=inputs['face']['box'], gear='none'),
                 side_view=dict(box=inputs['side']['box'], sections=sections))
    portrait, face_bg = textures['face']
    if back is not None:
        marks['body']['back'] = inputs['back']['box']
        marks['back_view'] = dict(box=inputs['back']['box'])
    return Views(textures['front'][0], portrait, face_bg, marks, inputs, sections,
                 textures['back'][0] if back is not None else None)
