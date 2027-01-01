"""Additional conservative layout detection for grey turnaround sheets."""
import numpy as np
from PIL import Image


def _runs(mask, minimum):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2) if b-a >= minimum]


def _head(mask, bands, cols):
    y, end = bands[0]
    h = end-y
    if len(cols) != 6 or len(bands) < 2 or not .24 < h/len(mask) < .42:
        return
    # A second row of the same height, with matching column centres.
    t, b = bands[1]
    if not .85*h < b-t < 1.15*h:
        return
    if any(mask[t:b, (3*l+r)//4:(l+3*r)//4].mean() < .15 for l, r in cols):
        return

    def span(i, start, stop):
        l, r = cols[i]
        strip = mask[y+round(h*start):y+round(h*stop), l:r]
        xs = np.flatnonzero(strip.mean(0) > .1)
        if len(xs):
            return int(l+xs[0]), int(l+xs[-1]+1)
        return l, l

    # Shoulder flare is normal on these busts. Look for a round crown
    # narrower than the temples and a nose below (not a visor above) them.
    l, r = span(0, .26, .33)
    a, b = span(0, .06, .17)
    if not .39*h < r-l < .66*h or not .48 < (b-a)/(r-l) < .94:
        return
    chins = []
    for i in (2, 3):
        a, b = cols[i]
        side = mask[y:end, a:b]
        if i == 3:
            side = side[:, ::-1]
        edge = side.argmax(1)
        nose = edge[round(.35*h):round(.46*h)].min()
        if nose+.015*h >= np.median(edge[round(.21*h):round(.30*h)]):
            return
        # Locate the indentation between jaw and throat in each profile.
        s, e = round(.54*h), round(.70*h)
        k = max(1, round(.018*h))
        delta = edge[s+k:e+k]-edge[s-k:e-k]
        if delta.max() < .032*h:
            return
        chins.append(s+int(np.argmax(delta))+k)
    if abs(chins[0]-chins[1]) > .055*h:
        return
    chin = y+round(np.mean(chins))+1  # exclusive bottom
    dh = chin-y
    out = dict(gear='none', front=[l,y,r,chin])
    for i, key in ((2,'left'), (3,'right'), (5,'back')):
        a, b = span(i, .24, .33 if i == 5 else .414)
        if not .66*dh < b-a < 1.28*dh:
            return
        out[key] = [a,y,b,chin]
    a, _, b, _ = out['left']
    out.update(eye_y=y+round(.545*dh), nose_y=y+round(.68*dh),
               mouth_y=y+round(.8*dh), ear=[(a+b)//2,y+round(.6*dh)])
    return out


def _body(mask, rgb, bands, cols):
    y, end = bands[0]
    dh = end-y
    if len(cols) != 5 or dh < .47*len(mask):
        return
    # T, standing front, left profile, back and oblique. The T is larger
    # and its feet can extend well below the other four views.
    widths = [b-a for a,b in cols]
    if not (.77*dh < widths[0] < 1.4*dh and widths[2] < .83*min(widths[1],widths[3])
            and .8 < widths[1]/widths[3] < 1.25):
        return
    boxes = []
    for a, b in cols:
        margin = (b-a)//3 if not boxes else 0
        runs = _runs(mask[y:, a+margin:b-margin].sum(1) > .033*(b-a), .65*dh)
        if not runs or runs[0][0] > .06*dh:
            return
        t, z = runs[0]
        pad = round(.005*dh) if boxes else 0
        boxes.append([max(0,a-pad),y+t,min(mask.shape[1],b+pad),min(len(mask),y+z+pad)])
    l, y, r, end = boxes[0]
    h = end-y
    if not all(.68*h < z-t < .96*h for _,t,_,z in boxes[1:]):
        return
    # Recover fingertips lost in the vertical projection.
    start = y+round(.15*h)
    arms = mask[start:y+round(.28*h), :(r+cols[1][0])//2]
    spans = _runs(arms.sum(0) >= max(1, .003*h), .72*h)
    if len(spans) != 1:
        return
    l, r = spans[0]
    x = (l+r)//2
    arm_y = np.flatnonzero(arms[:,x-round(.24*h)])
    if not len(arm_y) or len(arm_y) > .08*h:
        return
    shoulder = start+round(np.median(arm_y))
    # Take a well-lit sample inside the arm, away from edges and hands.
    sx = x-round(.24*h)
    sy = start+int(arm_y[len(arm_y)//3])
    out = dict(gear='none', pose='T', front=[l,y,r,end], side=boxes[2],
               back=boxes[3], pants='long', sleeves='short', cargo=False, build=1.)
    def row(t):
        return y+round(t*h)

    def width(t):
        k = round(.16*h)
        return np.median(mask[row(t-.008):row(t+.008),x-k:x+k].sum(1))

    # A short flared skirt widens below the waist, bridges both thighs,
    # then drops abruptly to two separated bare legs.
    k = max(1, round(.006*h))
    skin = rgb[sy,sx]
    def matches_skin(cx, cy):
        patch = rgb[cy-k:cy+k+1,cx-k:cx+k+1]
        return np.max(abs(np.median(patch,axis=(0,1))-skin)) < 58

    bare = matches_skin(x+round(.17*h), shoulder)
    if bare:
        out['skin'] = [sx,sy]
    legs = matches_skin(x+round(.055*h), row(.66))
    if legs and bare:
        out['pants'] = 'short'
        bridge = mask[row(.51):row(.56),x-k:x+k].mean()
        split = mask[row(.62):row(.68),x-k:x+k].mean()
        if (bridge > .8 and split < .45 and width(.56) > 1.35*width(.39)
                and width(.56) > 1.2*width(.635)):
            out['cut'] = 'dress'
            # Right-hand lock obscuring the panel. Preserve symmetric fabric
            # when both sides have similar colouring.
            strip = rgb[row(.25):row(.335)]
            inner, outer = round(.087*h), round(.098*h)
            right = strip[:,x+inner:x+outer].mean((0,1))
            left = strip[:,x-outer:x-inner].mean((0,1))
            if right.mean()-left.mean() > 20 and right[0]-right[2] > 50:
                out['mirror_bodice'] = True
            rows = dict(axis=x, shoulder=shoulder, neck=row(.16), hem=row(.385),
                        crotch=row(.52), knee=row(.715), ankle=row(.91),
                        cuff=x+round(.14*h), wrist=x+round(.345*h))
            a, b, c, d = boxes[3]
            # A continuous band from crown to lower back indicates long hair.
            xmid=(a+c)//2
            rr=max(1,round((d-b)*.024))
            sample=rgb[b+round(.06*(d-b)):b+round(.34*(d-b)),xmid-rr:xmid+rr]
            if len(sample)>12:
                med=np.median(sample,axis=1)
                if np.percentile(np.max(abs(med-med[0]),axis=1),90)<48 and out.get('mirror_bodice'):
                    out['long_hair']=True
            back = dict(axis=(a+c)//2)
            for key, frac in zip(('neck','shoulder','hem','crotch','knee','ankle'),
                                 (.17,.22,.43,.53,.72,.91)):
                back[key] = b+round(frac*(d-b))
            out['rows'] = dict(front=rows,back=back)
    return out


def detect_multiview(im, kind):
    """Return source-pixel marks, or None to defer to the original detector."""
    if kind not in ('body','head') or im.mode != 'RGB' or not 1.65 < im.width/im.height < 3.5:
        return
    small = im.copy()
    small.thumbnail((2048, 2048), Image.Resampling.BILINEAR)
    rgb = np.asarray(small, dtype='i2')
    h, w = rgb.shape[:2]
    bg = np.median(rgb[0],axis=0).astype('i2')
    if h < 130 or np.ptp(bg) >= 16 or not 60 < bg.mean() < 215:
        return
    mask = (np.max(abs(rgb-bg),2)>29) & ((np.ptp(rgb,2)>20) | (rgb.mean(2)<bg.mean()-25))
    bands = _runs(mask.sum(1)>.03*w, .12*h)
    if not bands:
        return
    y, z = bands[0]
    cols = _runs(mask[y:z].sum(0)>.019*(z-y), .028*w)
    out = _head(mask,bands,cols) if kind == 'head' else _body(mask,rgb,bands,cols)
    if not out:
        return
    scale = [im.width/w, im.height/h]
    for key, values in out.items():
        if isinstance(values,list):
            values[:] = [round(v*scale[i%2]) for i,v in enumerate(values)]
            if len(values)==4 and min(values[2]-values[0], values[3]-values[1]) < 24:
                return
        elif key.endswith('_y'):
            out[key] = round(values*scale[1])
    for rows in out.get('rows',{}).values():
        for key, value in rows.items():
            rows[key] = round(value*scale[0 if key in ('axis','cuff','wrist') else 1])
    return out
