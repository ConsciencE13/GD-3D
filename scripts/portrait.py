"""Two portrait sculpts on the RIG-32 section grid. Coordinates below are mm."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageColor
from pair_head import ANGLES, _bilinear, _smooth as smooth, _project, _part, _grid

TILES = Path(__file__).resolve().parents[1] / "assets/portraits"


def tile(name):
    with Image.open(TILES / (name + "_tex.png")) as im:
        return np.asarray(im, dtype=np.float32)


def paint(grid, face, palette, female):
    skin, hair, iris = (np.asarray(ImageColor.getrgb(palette[k]), float)
                        for k in ("skin", "hair", "eyes"))
    x,y,z = (_project(grid, ANGLES, np.linspace(0,1,len(grid)),1024,512)*1000).transpose(2,0,1)
    x, y = x / face["width"], 1747-y
    a = abs(x)
    shade = .76+.25*smooth(-5,112,z)-.06*x/90-.17*smooth(227,254,y)
    canvas = shade[...,None]*skin
    def spot(px,py,rx,ry):
        return np.exp(-((a-px)/rx)**2-((y-py)/ry)**2)
    def blend(mask,color):
        canvas[:] += mask[...,None]*(color-canvas)
    # Apply the pigment islands on the front hemisphere only.
    front = smooth(34,82,z)
    blend(front*spot(48,162,20,19)*.30,skin*[1.13,.69,.75])
    blend(front*spot(34,133,35,20)*.24,skin*.32)
    blend(front*spot(0,234,23,12)*.42,skin*1.10)
    blend(front*spot(0,105,31,27)*.44,skin*1.16)
    # Sample one contiguous patch around the eyes, a second at the mouth.
    # Remap relative to the local orbit and the curvature of the lip seam.
    sy,sx = np.s_[:,300:724]
    q = a[sy,sx]
    v = y[sy,sx]
    sign = np.sign(x[sy,sx])
    eye = (q-32*face["spacing"])/face["eyes"]
    gaze = (v-139)/face["eyes"]
    brow = (1-smooth(125,136,v))*eye*face["brow"]*.31
    near = smooth(2,19,q)*smooth(104,125,v)*(1-smooth(144,163,v))
    u = q+near*(32+eye-q)
    h = v+near*(139+gaze-v)+brow
    seam = 205 - 7*face["smile"]*np.minimum((q/28)**2,1.3)
    def apply(m, source, tone, strength=1):
        color = source * (skin/np.asarray(tone))
        mask = (m*strength*front[sy,sx])[...,None]
        panel = canvas[sy,sx]
        panel[:] += mask*(color-panel)
    if female:
        # Keep the natural sclera highlight, then tint the iris independently.
        ex = 113.5 + sign*u*1.17
        ey = np.interp(h,[80,116,139,175,189],[82,116,141,178,194])
        raw = _bilinear(tile("kate"),ex,ey)
        edge = smooth(42,55,u)
        apply((1-edge)*smooth(101,112,h)*(1-smooth(176,191,v)),raw,[246,173,129])
        lips = _bilinear(tile("mira"),53+sign*q*.63,118+(v-seam)*.71)
        apply((1-smooth(.80,1.03,np.hypot(q/38,(v-seam)/19)))*smooth(177,191,v)*(1-smooth(219,229,v)), lips,[209,138,99])
    else:
        # Broaden the orbital arch, soften the central frown and register jaw.
        rv = h+smooth(169,187,h)*(205-seam)*(1-smooth(209,230,v))
        base = np.interp(rv,[92,110,123,132,139,177,205,227,254],[20,25,77,112,139,312,421,520,620])
        base += (1-smooth(123,137,h))*np.clip(32-q,-24,24)*.74
        base += smooth(182,199,v)*np.minimum((q/27)**2,1)*21*(1-smooth(209,224,v))
        raw = _bilinear(tile("vibeman"),263+sign*u*3.29,base)
        # Feather the lower boundary above the baked underside of the chin.
        # At the bridge the socket pigment should die out independently.
        mask = (1-smooth(46,64,u))*smooth(124,139,h)*(1-smooth(204,232,v+.013*q*q))
        mask *= .89+.11*np.exp(-((v-183)/28)**2)
        mask *= 1-.98*(1-smooth(3,22,u))*(1-smooth(137,156,h))
        mask *= 1-.52*np.exp(-((u-43)/12)**2-((v-191)/25)**2)
        mask = np.maximum(mask, .98*np.exp(-((v-206)/13)**4-(u/28)**6))
        apply(mask,raw,[218,139,93])
        # Compress the eyebrow vertically without repeating the eye above it.
        arch = 121 - .20*(u-32) + 4*smooth(42,55,u)
        source_y = 71 - 1.57*(u-32) + (h-arch)*7.7
        brow_patch = _bilinear(tile("vibeman"),263+sign*u*3.29,source_y)
        fade = smooth(4,13,u)*(1-smooth(44,56,u))
        fade *= smooth(12,36,source_y)*(1-smooth(93,125,source_y))
        mix = (1-smooth(123,136,h))*smooth(104,112,h)
        area = canvas[sy,sx]
        base_color = skin*(1.02-.16*smooth(106,127,v)*smooth(2,24,q))[...,None]
        area[:] += (mix*(1-smooth(42,70,u)))[...,None]*(base_color-area)
        apply(fade*mix*.89,brow_patch,[218,139,93])
        blend(front*spot(0,137,6,17)*.36,skin*1.08)
        blend(front*spot(0,220,16,4)*.32,skin*.45)
        blend(front*spot(37,191,13,24)*.18,skin*.49)
    # Preserve the luminance model of the original iris and catchlight.
    r = np.hypot(eye,gaze+(.4 if female else .1))
    mask = (1-smooth(5.5,7.5,r))*smooth(1.9,4,r)*smooth(-6,-3,gaze)
    luma = raw.mean(axis=-1)
    tint = iris*(.35+luma[...,None]/124)
    panel = canvas[sy,sx]
    panel[:] += (mask*(1-smooth(101,171,luma))*.88)[...,None]*(tint-panel)
    if face["freckles"]:
        for i,(u,v) in enumerate([(33,158),(42,154),(49,159),(41,163),(35,166),
                                 (24,161),(19,157),(28,153),(13,163),(51,166),(28,167)]):
            blend(front*spot(u+np.sign(x)*(i%5-2),v+np.sign(x)*(i%7-3),1.1,1.1)*.60, skin*.38)
    if face["beard"]:
        line = 218-.64*a+15*np.exp(-((a-19)/14)**2)
        band = 1-smooth(2,6,abs(y-191-.014*a*a))
        patch = np.maximum(smooth(line-4,line+5,y),band*(1-smooth(22,32,a)))
        grain = .84+.09*np.sin(x*2.8+y*.32)*np.cos(y*.9+x*.66)+.07*np.sin(x*.76+y*.25)
        blend(patch*smooth(-4,42,z)*.86,hair*grain[...,None])
    return Image.fromarray(np.clip(canvas,0,255).astype("uint8"))


def carve(grid, face, female):
    x,y,z = grid.transpose(2,0,1)
    a = abs(x)*1000/face["width"]
    v = 1747-y*1000
    def spot(px,py,rx,ry):
        return np.exp(-((a-px)/rx)**2-((v-py)/ry)**2)
    lower = smooth(164,231,v)
    # Preserve room around the mouth but draw the mandibular angle inward.
    if female:
        width = np.interp(v,[0,153,168,182,197,209,218,226,232,240,249,254],
                          [1,1,.99,.959,.90,.847,.78,.709,.634,.56,.54,.54])
        x *= width*(1+(face["jaw"]-1)*lower)
    else:
        x *= 1+.012*lower+(face["jaw"]-1)*lower
        if face["hair"]=="bald":
            y -= .010*(1-smooth(0,110,v))
    x *= 1+(.028 if female else .042)*spot(71,157,24,15)
    if not female:
        x *= 1-.07*spot(68,222,29,18)
    ear = np.hypot((z-.008)/.019,(v-158)/29)
    x -= np.sign(x)*(.008*np.exp(-((ear-.62)/.47)**2)+.004*np.exp(-(ear/.87)**4))*(abs(np.sin(ANGLES))>.82)
    z -= .009*smooth(.04,.09,z)*(1-smooth(69,114,v))
    if female and face["hair"]!="bald":
        # Keep the hidden scalp inside the roots on both sides of the part.
        z -= .007*smooth(.045,.093,z)*(1-smooth(53,83,v))
    ridge = 0.
    if female:
        ridge += -4*spot(0,166,14,21)+2*spot(0,201,20,6)+2*spot(0,211,18,5)
        ridge -= 3*spot(0,230,32,13)
    else:
        ridge += 6*spot(31,119,28,10)+4*spot(0,235,31,15)+5*spot(12,171,9,8)
        ridge -= 3*spot(46,185,18,15)
    ridge += 4*spot(32*face["spacing"],139,14*face["eyes"],6)
    # Set a distinct sagittal profile. Keep the rest of each cross section
    # continuous where the bridge descends into the eye socket.
    height = [113,124,132,139,145,152,160,166,171,174,178,181,185,191,
              196,201,205,209,214,220,226,232,238,245,251]
    woman = [120,120,118,117,119,123,128,133,136,136,132,126,124,125,
             128,130,127,129,127,122,120,122,121,115,103]
    man = [125,126,123,121,125,130,136,140,143,143,139,132,126,126,
           128,129,127,128,126,123,125,128,126,119,105]
    depth = np.interp(v, height, woman if female else man)
    mid = (z*1000+ridge)[:,len(ANGLES)//2,None]
    radius = np.interp(v,[120,139,176,196,226],[33,13,13,22,28])
    ridge += (depth-mid)*np.exp(-(a/radius)**2)*smooth(100,113,v)*(1-smooth(245,253,v))
    ridge += (face["nose"]-1)*26*spot(0,171,14,23)
    z += smooth(.038,.09,z)*ridge*.001
    return float(z[np.argmin(abs(y[:,0]-1.542)), len(ANGLES)//2])


def build(head, female):
    def wrap(grid, rect, hat):
        head.mouth_z = carve(grid,head.face,female)
        u = (ANGLES/(2*np.pi)+.5)*1023+.5
        v = np.linspace(.5,511.5,len(grid))
        uv = np.stack(np.meshgrid(u/1024,v/576),axis=-1)
        head.parts.append(_part(grid,uv,_grid(*grid.shape[:2])))
        head.atlas = Image.new("RGB",(1024,576),head.palette["hair"])
        head.atlas.paste(paint(grid,head.face,head.palette,female))
    head.wrap = wrap
    head.surface()
    del head.wrap
    from portrait_hair import haircut
    haircut(head,tile("beach_girl"),female)
    return head.parts,head.atlas,dict(controls=head.face, profile="woman" if female else "man",
        mouth_mm=[1542.,round(1000*head.mouth_z,3),round(27*head.ratio,3),7.*head.face["smile"]])
