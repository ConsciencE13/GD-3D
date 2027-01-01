"""Original motion studies for a Y-up, +Z-facing, palm-down RIG-32 bind pose.

Angles are local, in degrees. The animation sampler returns glTF xyzw rotations
and *absolute* local Hips translations. No source clip or template is required.
"""
from math import acos, atan2, cos, degrees, hypot, pi, radians, sin, sqrt

import numpy as np


SIDES = ((".R", -1), (".L", 1))
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
PARENT = {"Hips": None, "Spine": "Hips", "Spine2": "Spine", "Chest": "Spine2",
          "Neck": "Chest", "Head": "Neck"}
for side, _ in SIDES:
    for chain in (("Chest", "Clavicle", "Arm", "Forearm", "Hand"),
                  ("Hips", "Leg", "Shin", "Boot", "Toe")):
        for parent, child in zip(chain, chain[1:]):
            PARENT[child + side] = parent if parent in ("Chest", "Hips") else parent + side
        if chain[0] == "Chest":
            for finger in FINGERS:
                PARENT[finger + side] = "Hand" + side
BONES = tuple(PARENT)


def _q(order, *angles):
    """Compose intrinsic rotations in the listed order, outermost first."""
    x, y, z, w = 0., 0., 0., 1.
    for axis, angle in zip(order, angles):
        a = radians(angle) * .5
        c, s = cos(a), sin(a)
        if axis == "x":
            x, y, z, w = x*c + w*s, y*c + z*s, z*c - y*s, w*c - x*s
        elif axis == "y":
            x, y, z, w = x*c - z*s, y*c + w*s, z*c + x*s, w*c - y*s
        else:
            x, y, z, w = x*c + y*s, y*c - x*s, z*c + w*s, w*c - z*s
    return x, y, z, w


def _ease(t, start, end):
    u = min(1., max(0., (t - start) / (end - start)))
    return u * u * (3 - 2*u)


def _hold(t, a, b, c, d):
    return _ease(t, a, b) - _ease(t, c, d)


def sole_samples(positions, indices, weights):
    """Collect actual shoe heights, depths and toe weights in the bind pose."""
    samples = {}
    for side, _ in SIDES:
        boot, toe = (BONES.index(k + side) for k in ("Boot", "Toe"))
        toe_w = (weights * (indices == toe)).sum(axis=1)
        boot_w = (weights * (indices == boot)).sum(axis=1)
        sole = (toe_w + boot_w > .99999) & (positions[:, 1] < .09)
        if sole.any() and abs(positions[sole, 1].min()) < .005:
            samples[side] = positions[sole, 1], positions[sole, 2], toe_w[sole]
    return samples


class _Leg:
    def __init__(self, joints, side, sole=None):
        hip, knee, ankle, toe = [joints[k + side] for k in ("Leg", "Shin", "Boot", "Toe")]
        first, second = knee - hip, ankle - knee
        self.side = side
        self.a = atan2(first[2], -first[1])
        self.b = atan2(second[2], -second[1])
        self.thigh, self.calf = hypot(*first[1:]), hypot(*second[1:])
        self.dy, self.dz = (ankle - hip)[1:]
        self.heel = ankle[1]
        self.toe_drop = ankle[1] - toe[1]
        self.ball = toe[2] - ankle[2]
        self.sole = sole
        self.depth = ankle[2]
        self.hind = -.42 * self.ball
        if sole is not None:
            y, z, _ = sole
            self.hind = z[y <= y.min() + .0005].min() - self.depth

    def reach(self, target):
        y, z, _, _ = target
        length = (self.thigh + self.calf) * .99996
        return self.dy + y + sqrt(max(0., length**2 - (self.dz + z)**2))

    def solve(self, pose, lift, target):
        # Two-bone sagittal IK. Subtract bind angles to allow a pre-bent knee.
        y, z, pitch, toe = target
        y, z = self.dy + y - lift, self.dz + z
        l1, l2 = self.thigh, self.calf
        cosine = (y*y + z*z - l1*l1 - l2*l2) / max(1e-12, 2*l1*l2)
        flex = acos(min(1., max(-1., cosine)))
        upper = atan2(z, -y) + atan2(l2*sin(flex), l1 + l2*cos(flex))
        thigh = degrees(self.a - upper)
        shin = degrees(self.b - self.a + flex)
        pose["Leg" + self.side] = _q("x", thigh)
        pose["Shin" + self.side] = _q("x", shin)
        pose["Boot" + self.side] = _q("x", pitch - thigh - shin)
        pose["Toe" + self.side] = _q("x", toe)

    def step(self, phase, scale):
        # Heel strike at phase 0. The planted sole travels at constant speed.
        # During recovery a sinusoidal term matches that speed at both ends.
        stance = .60
        span = .46 * scale
        rise = 0.
        if phase < stance:
            travel = span * (.5 - phase / stance)
            pitch = -9 * (1 - _ease(phase, 0., .13)) + 23 * _ease(phase, .40, stance)
        else:
            u = (phase - stance) / (1 - stance)
            travel = span * (u - .5 - sin(2*pi*u)/(2*pi*stance))
            rise = .105 * scale * sin(pi*u)**2
            pitch = 23 + 7*_ease(u, 0., .25) - 39*_ease(u, .25, .91)
        pivot = self.ball if pitch > 0 else self.hind
        drop = self.toe_drop if pitch > 0 else self.heel
        a = radians(pitch)
        toe = -max(0., pitch) * (1 - _ease(phase, stance, .79))
        lift = rise + pivot * sin(a) + drop * (cos(a) - 1)
        if self.sole is not None:
            # Evaluate the vertical component of linear blend skinning at the
            # ankle and toe before applying the requested ground clearance.
            y, z, weight = self.sole
            z = z - self.depth
            b = radians(pitch + toe)
            boot_y = self.heel + (y - self.heel)*cos(a) - z*sin(a)
            toe_y = (self.heel - self.toe_drop*cos(a) - self.ball*sin(a)
                     + (y - self.heel + self.toe_drop)*cos(b) - (z - self.ball)*sin(b))
            lift = rise - np.min(boot_y + weight*(toe_y - boot_y))
        travel += pivot * (1 - cos(a)) + drop * sin(a)
        return lift, travel, pitch, toe


def _arm(pose, side, sign, swing, breath, sign_up, wave, grab, jump):
    # A downturned palm becomes an inward-facing palm as the shoulder lowers.
    # During the signal the elbow bends outwards and the wrist turns to camera.
    s, h = sign, sign_up
    pose["Clavicle"+side] = _q("zy", s*(breath + 5*h + 3*grab), -s*(2 + 6*grab))
    pose["Arm"+side] = _q("xzyx", swing*(1-h) + jump, -s*(80 - 48*h - 7*grab),
                           s*(7 - 26*h), 14*h)
    pose["Forearm"+side] = _q("yzx", -s*(15 + 24*grab)*(1-h), s*112*h, -59*h)
    pose["Hand"+side] = _q("zy", s*(4 - 8*grab), s*(4*h + wave))
    for i, finger in enumerate(FINGERS):
        curl = (9, 13, 16, 20, 25)[i] * (1-h) + (23 if i == 0 else 31)*grab
        fan = (19, 8, 1, -5, -12)[i] * h
        pose[finger+side] = _q("yz", -s*fan, -s*curl)


def _frame(name, t, length, base, legs):
    scale = base[1] / .94
    phase = t / length
    cycle = 2*pi*phase
    breath = .5 - .5*cos(cycle)
    lift, advance = -.0015 * scale * (1 - breath), 0.
    twist = look = nod = shrug = 0.
    signal = wave = swinging = 0.
    squat = tuck = flip = jump = 0.
    targets = [(0., 0., 0., 0.)] * 2
    walking = name == "Walk_In_Place"
    if walking:
        targets = [leg.step((phase + i*.5) % 1, scale) for i, leg in enumerate(legs)]
        lift = -scale * (.011 + .032 * (.5 + .5*cos(2*cycle - .59)))
        twist = -5.5 * cos(cycle)
        swinging = cos(cycle - .16)
        shrug = 1.1*sin(cycle)
    elif name == "Head_Turn":
        look = 53*_hold(t, .17, .89, 1.29, 2.15) - 30*_hold(t, 1.79, 2.53, 2.72, 3.44)
        nod = 5*_hold(t, .96, 1.22, 1.25, 1.55) - 3*_hold(t, 2., 2.4, 2.6, 3.3)
        twist = .30*look
    elif name == "Hand_Signal":
        signal = _hold(t, .22, .93, 2.17, 2.97)
        wave = 16 * sin(2*pi*1.85*(t - .88)) * _hold(t, .78, 1.04, 1.98, 2.38)
        twist = 6.5*signal
        look = -16*_hold(t, .08, .47, .81, 1.28)
        nod = 7*_hold(t, 1.09, 1.33, 1.39, 1.83)
    elif name == "Jump_Roll":
        # Standing forward somersault. Leave and regain floor support with
        # bent legs, following a parabolic hip trajectory while airborne.
        squat = _hold(t, .10, .48, .48, .69) + .86*_hold(t, 1.41, 1.59, 1.59, 2.22)
        tuck = _hold(t, .70, .94, 1.13, 1.405)
        jump = 38*squat - 117*_hold(t, .43, .70, .72, .97) - 29*tuck - 36*_hold(t, 1.16, 1.42, 1.46, 1.86)
        advance = -.104*scale*squat
        lift = -scale*(.0015 + .19*squat)
        if .69 <= t <= 1.41:
            u = (t - .69) / .72
            lift += 4*.635*scale*u*(1-u)
        flip = 360*_ease(t, .69, 1.41)
        targets = [(.42*scale*tuck, -.25*scale*tuck - advance, 43*tuck, 11*tuck)] * 2
    if not (.69 <= t <= 1.41 and name == "Jump_Roll"):
        lift = min(lift, *(leg.reach(target) for leg, target in zip(legs, targets)))
    # During the somersault the leg targets move with the centre of rotation.
    body = base + np.array((0., lift, advance))
    pose = {
        "Hips": _q("x", flip),
        "Spine": _q("xy", 11*squat + 17*tuck + 2*walking, .44*twist),
        "Spine2": _q("xy", 10*squat + 14*tuck - breath*.85, .34*twist),
        "Chest": _q("xyz", 5*squat + 10*tuck - .5*breath, .22*twist, shrug),
        "Neck": _q("xy", 9*tuck - 9*squat + .55*breath, .3*look - .5*twist),
        "Head": _q("xyz", 14*tuck - 11*squat + nod + .8*breath - 2*walking,
                   .7*look - .5*twist, -.055*look - 4*signal - shrug),
    }
    for i, (side, sign) in enumerate(SIDES):
        legs[i].solve(pose, min(0., lift), targets[i])
        _arm(pose, side, sign, -sign*20*swinging + .75*breath, breath*.65,
             signal if i == 0 else 0., wave if i == 0 else 0., tuck, jump)
    return body, pose


def clips(joints, fps=None, *, soles=None):
    """Yield (name, seconds, root positions, local rotation tracks) for export.

    Default to 60 Hz for foot contacts in fast clips and 30 Hz in the others.
    Pass a numeric fps for a uniform sampling rate across all five clips.
    """
    joints = {name: np.asarray(joints[name], dtype=float) for name in BONES}
    base = joints["Hips"]
    legs = [_Leg(joints, side, (soles or {}).get(side)) for side, _ in SIDES]
    for name, duration in (("Stand", 3.2), ("Walk_In_Place", 1.1),
                           ("Head_Turn", 3.6), ("Hand_Signal", 3.2), ("Jump_Roll", 2.4)):
        rate = (60 if name in ("Walk_In_Place", "Jump_Roll") else 30) if fps is None else fps
        times = np.linspace(0., duration, round(duration*rate) + 1)
        positions, poses = zip(*(_frame(name, t, duration, base, legs) for t in times))
        tracks = {bone: np.asarray([pose[bone] for pose in poses]) for bone in BONES}
        yield name, times, np.asarray(positions), tracks
