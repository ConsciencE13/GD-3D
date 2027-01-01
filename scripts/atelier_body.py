"""Sculpt the clothed bind surface of a catalogue actor without retargeting it.

All layers (skin, fabric, equipment and stitches) see the same spatial field.
Coordinates are metres. Bone indices refer to the verified RIG-32 joint order.
"""
from typing import NamedTuple

import numpy as np

if __package__:
    from .rig_schema import NAMES
else:
    from rig_schema import NAMES


class _Fit(NamedTuple):
    hip: float
    waist: float
    ribs: float
    chest: float
    shoulder: float
    seat: float
    abdomen: float
    bust: float
    thigh: float
    calf: float
    deltoid: float
    biceps: float
    forearm: float


# Ratios relative to a fitted adult figure. The second table compensates for
# the garment already worn by each source, notably the loose T-shirt and
# trousers on vibeman. Final multipliers are target divided by source.
_FIGURE = {
    #                   hip  waist ribs chest yoke   seat belly bust   thigh calf    delt arm forearm
    'woman':          _Fit(1.03,1.11,1.06,1.05,1.01, 1.05,1.12,1.04, 1.07,1.02, 1.04,1.05,1.00),
    'woman_slim':     _Fit(.89, .94, .91, .93, .94,  .88, .91, .91,  .89, .85,  .91, .87, .88),
    'woman_athletic': _Fit(.95,1.20,1.18,1.17,1.16, 1.04,1.10,1.03, 1.09,1.13, 1.34,1.38,1.21),
    'woman_full':     _Fit(1.20,1.53,1.34,1.25,1.09, 1.25,1.57,1.28, 1.32,1.22, 1.39,1.50,1.25),
    'man':            _Fit(1.01,1.02,1.01,1.02,1.00, 1.01,1.04,1.01, 1.00,.98,  .98, .98,1.02),
    'man_broad':      _Fit(1.07,1.08,1.16,1.21,1.18, 1.05,1.08,1.13, 1.09,1.08, 1.23,1.18,1.22),
    'man_muscular':   _Fit(1.04,.94, 1.12,1.22,1.19, 1.08,.94, 1.19, 1.17,1.16, 1.37,1.32,1.32),
    'man_full':       _Fit(1.27,1.64,1.48,1.29,1.15, 1.32,1.84,1.34, 1.25,1.17, 1.29,1.33,1.39),
}
_ONE = _Fit(*(1.,)*13)
_SOURCE = {
    'mira': _ONE,
    'beach_girl': _Fit(.99,1.10,1.06,1.01,1.04, .88,.96,.89, .99,.98, 1.19,1.16,1.04),
    'kate': _ONE,
    'relay': _ONE,
    'patrol': _Fit(1.05,1.09,1.10,1.10,1.05, 1.,1.,1.04, 1.04,1., 1.03,1.04,1.),
    'vibeman': _Fit(1.13,1.18,1.11,1.08,1.06, 1.14,1.10,1.09, 1.12,1.12, 1.19,1.17,1.05),
}
# Horizontal arm centre, leg centre, wrist and neck plane in the source T-pose.
_BIND = {
    'mira':       (1.391, .093, .701, 1.477),
    'beach_girl': (1.405, .095, .716, 1.509),
    'relay':      (1.404, .094, .708, 1.492),
    'vibeman':    (1.404, .094, .708, 1.492),
    'patrol':     (1.406, .095, .716, 1.509),
    'kate':       (1.348, .091, .623, 1.434),
}


def _smooth(x, lo, hi):
    t = np.clip((x-lo)/(hi-lo), 0., 1.)
    return t*t*(3.-2.*t)


def sculpt(base, figure, pos, joints, weights, controls=None):
    """Return an independent floating-point array. Keep rest and weights intact."""
    if base not in _SOURCE or figure not in _FIGURE:
        raise ValueError('Unknown catalogue base or figure')
    if (pos.ndim != 2 or pos.shape[1] != 3 or pos.dtype.kind != 'f'
            or joints.shape != (len(pos),4) or weights.shape != joints.shape
            or joints.dtype.kind not in 'iu' or np.any(joints<0) or np.any(joints>=len(NAMES))):
        raise ValueError('Expected N by 3 positions and four RIG-32 influences per vertex')
    f = _Fit(*(a/b for a,b in zip(_FIGURE[figure],_SOURCE[base])))
    f = f._replace(**{k:getattr(f,k)*v for k,v in (controls or {}).items()})
    arm_y, leg_x, wrist, neck = _BIND[base]
    x,y,z = pos.astype(float).T
    side = np.abs(x)
    height = y*1.492/neck
    def influence(names):
        mask = np.array([n.partition('.')[0] in names for n in NAMES])
        return (mask[joints]*weights).sum(1).astype(float)

    # Blend through the entire axilla instead of clipping a sleeve out of
    # the body. A smooth distance mask keeps nearby accessory layers together.
    arm = influence(('Arm','Forearm','Hand','Clavicle'))
    shoulder = _smooth(side,.115,.238)
    arm = np.maximum(shoulder*.88, arm*.76+shoulder*.24)*_smooth(height,1.24,1.34)
    arm = np.clip(arm,0.,1.)
    # Lift the centre of the belly forward while holding the lumbar hollow.
    rings = [.75,.85,.95,1.025,1.103,1.183,1.275,1.331,1.40,1.475]
    width = np.interp(height,rings,[f.hip,f.hip,.78*f.hip+.22*f.waist,
        .42*f.hip+.58*f.waist,f.waist,f.ribs,f.chest,f.chest,f.shoulder,1.])
    front = np.interp(height,rings,[f.seat,f.seat,.64*f.seat+.36*f.abdomen,
        .15*f.seat+.85*f.abdomen,f.abdomen,.64*f.abdomen+.36*f.bust,
        f.bust,f.bust,.62*f.bust+.38,1.])
    back = np.interp(height,rings,[f.seat,f.seat,.82*f.seat+.18*f.waist,
        .5*f.waist+.5,.46*f.waist+.54,.68*f.ribs+.32,
        .8*f.chest+.2,.8*f.chest+.2,.6*f.shoulder+.4,1.])
    dx = x*(width-1.)
    dz = z*((1.-_smooth(z,-.055,.055))*back+_smooth(z,-.055,.055)*front-1.)
    # A wider hip also offsets the axis of each thigh. The inner seam
    # approaches the midline continuously without crossing it.
    radius = np.interp(height,[.19,.33,.47,.55,.68,.795],
                       [1.,f.calf,.48*f.calf+.52,.64*f.thigh+.36,f.thigh,f.thigh])
    leg = 1.-_smooth(height,.59,.834)
    centre = leg_x*np.tanh(x/.04)
    spread = np.maximum(0.,radius-1.)*centre*.79*_smooth(height,.44,.71)
    dx += leg*((x-centre)*(radius-1.)+spread-dx)
    dz += leg*(z*(radius-1.)-dz)

    # Apply changes about local arm axes. The clavicle carries part of
    # the added shoulder span; the wrist and fingers remain registered.
    along = side*.708/wrist
    girth = np.interp(along,[.10,.16,.225,.28,.349,.394,.468,.526,.56,.647,.705],
                      [1.,1.+.58*(f.deltoid-1.),f.deltoid,f.deltoid*.96+.04,
                       f.biceps,f.biceps*.89+.11,1.+.45*(f.forearm-1.),
                       f.forearm,.93*f.forearm+.07,.35*f.forearm+.65,1.])
    bias = (f.shoulder-1.)*.113*_smooth(along,.12,.28)*(1.-_smooth(along,.35,.696))
    dx *= 1.-arm
    if figure == 'man_muscular' and base == 'relay':
        # Move the rolled cuff and the underlying skin as one. Distinguish
        # the short sleeve from the exposed upper arm by their cross-section,
        # without any dependence on vertex numbering or triangle order.
        radial = np.hypot(y-arm_y,z-.0045)
        biceps = _smooth(along,.325,.370)*(1.-_smooth(along,.415,.463))
        girth += .37*biceps*(1.-_smooth(radial,.053,.064))
        lift = _smooth(along,.215,.372)*(1.-_smooth(along,.385,.471))
        dx -= np.sign(x)*arm*lift*.046
    dy = arm*((y-arm_y)*(girth-1.)+bias)
    dz += arm*((z-.0045)*(girth-1.)-dz)
    # The collar must feather out below the jaw. Hair, head, fingers,
    # footwear and all ground support points are protected.
    protect = influence(('Head','Hand','Thumb','Index','Middle','Ring','Little','Boot','Toe'))
    envelope = (1.-_smooth(protect,0.,.8))*_smooth(height,.176,.26)
    # Taper at the nape, but keep the top arc of each deltoid rounded.
    envelope *= 1.-_smooth(height,1.44,1.492)*(1.-_smooth(side,.088,.177)*arm)
    if figure == 'woman_slim' and base == 'beach_girl':
        dy -= arm*.009*_smooth(along,.115,.185)*(1.-_smooth(along,.233,.318))
    envelope *= 1.-_smooth(side,wrist-.065,wrist-.016)
    out = pos.copy()
    moved = envelope>0
    shift = np.column_stack([dx,dy,dz])*envelope[:,None]
    out[moved] = pos[moved]+shift[moved]
    return out
