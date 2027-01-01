"""Studio proportions in the metre bind space of the native sheet models."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pair_rig import rest_pose


@dataclass(frozen=True)
class Female:
    cm: int
    # The six named multipliers are read by the fitted sheet builder.
    fit: tuple[float, float, float, float, float, float]
    shoulder: float  # added metres each side of the yoke
    ribcage: float  # change in depth behind the armhole
    thigh: float  # local lateral fullness above the knee


@dataclass(frozen=True)
class Male:
    cm: int
    # The standard sheet builder estimates the neutral torso and limbs.
    # These shape factors are independent of the texture projection.
    shoulder: float
    chest: float
    waist: float
    pelvis: float
    depth: float
    arm: float
    thigh: float
    calf: float
    neck: float


FIT_KEYS = ("chest", "waist", "hips", "arms", "legs", "depth")
FIGURES = {
    "woman": Female(169, (1.01, 1.00, 1.00, .97, .99, .99), .004, .013, .010),
    "woman_slim": Female(172, (.91, .91, .92, .88, .90, .93), -.008, -.026, -.031),
    "woman_athletic": Female(174, (1.06, 1.05, .99, 1.08, 1.05, 1.02), .014, .047, .037),
    "woman_full": Female(168, (1.15, 1.19, 1.14, 1.12, 1.12, 1.13), .009, .039, .042),
    "man": Male(181, .004, 1.00, 1.00, .96, 1.00, .94, .91, .84, 1.01),
    "man_muscular": Male(184, .022, 1.14, 1.03, 1.00, 1.11, 1.08, 1.05, .97, 1.10),
    "man_broad": Male(188, .028, 1.08, 1.09, 1.03, 1.07, .99, 1.00, .91, 1.07),
    "man_full": Male(179, .012, 1.13, 1.23, 1.11, 1.16, 1.01, 1.09, .94, 1.07),
}

REST = rest_pose()


def prepare(spec, figure):
    """Apply a studio preset to calibrated marks before sheet_geometry."""
    body = spec["body"]
    preset = FIGURES[figure]
    spec["cm"] = preset.cm
    body["build"] = 1.
    if isinstance(preset, Female):
        body["cut"] = "dress"
        body["fit"] = dict(zip(FIT_KEYS, preset.fit, strict=True))
    else:
        body["cut"] = "standard"
        body.pop("fit", None)
        body["long_hair"] = False
        body["pendant"] = False


def _smooth(value, lo, hi):
    t = np.clip((value-lo)/(hi-lo), 0., 1.)
    return t*t*(3.-2.*t)


def _bell(value, center, width):
    return np.exp(-((value-center)/width)**2)


def shape(trunk, figure):
    """Refine body positions in place after the native portrait finish."""
    preset = FIGURES[figure]
    if isinstance(preset, Female):
        _shape_fitted(trunk, preset)
    else:
        _shape_standard(trunk, preset)


def _shape_fitted(trunk, preset):
    # The fitted builder duplicates both ends of each strip at UV seams.
    # Apply a single coordinate field across the yoke, neck and leg parts.
    for part in trunk:
        p = part["positions"]
        x, y, z = p.T
        if y.max() > 1.61 or y.max() < .23:
            continue  # hair and shoe roll
        if len(p) == 84:
            lateral = _smooth(abs(x), .045, .16)
            taper = 1.-_smooth(y, 1.474, 1.537)
            yoke = _bell(y, 1.406, .055)*lateral*taper
            x += preset.shoulder*yoke*np.sign(x)
            y += .12*preset.shoulder*yoke
            z *= 1.+preset.ribcage*_bell(y, 1.35, .12)*taper
        elif y.min() > 1.25 and abs(x).max() > .29:
            # Move the deltoid sleeve root with the yoke. Leave the elbow
            # and wrist pivots seated in their original joint positions.
            upper = 1.-_smooth(abs(x), .172, .31)
            x += .82*preset.shoulder*upper*np.sign(x)
            y += .12*preset.shoulder*upper
        elif y.max() < .90:
            center = np.sign(np.mean(x))*(REST["Leg.L"][0]-.012)
            x[:] = center+(x-center)*(1.+preset.thigh*_bell(y, .675, .133))


def _shape_standard(trunk, preset):
    # The two standard lofts are the shirt and exposed throat. Build the
    # yoke above the arm socket and the trunk between the material seams.
    for part in trunk[:2]:
        x, y, z = part["positions"].T
        neutral_neck = 1.-_smooth(y, 1.477, 1.55)
        hip = 1.-_smooth(y, 1.015, 1.13)
        waist = _bell(y, 1.10, .103)
        rib = _bell(y, 1.29, .14)
        side = _smooth(abs(x), .049, .171)
        yoke = _bell(y, 1.409, .070)*side*neutral_neck
        throat = _smooth(y, 1.420, 1.488)*(1.-side)*neutral_neck
        torso = (preset.pelvis-1.)*hip+(preset.waist-1.)*waist+(preset.chest-1.)*rib
        x *= 1.+torso*neutral_neck+(preset.neck-1.)*throat
        x += preset.shoulder*yoke*np.sign(x)
        y -= .006*yoke
        z *= 1.+(preset.depth-1.)*neutral_neck
        z += .012*(preset.waist-1.)/.23*waist*_smooth(z, -.018, .093)*neutral_neck

    # Seat the flared base of the exposed throat under the open shirt.
    _, y, z = trunk[1]["positions"].T
    z -= .034*(1.-_smooth(y, 1.419, 1.468))*_smooth(z, .024, .082)

    # The trousers overlap the shirt and retain the centre crotch seam.
    # Below it, shape knee and calf around the fixed leg joints, never
    # lifting a sole or moving the ankle out of the shoe opening.
    for part in trunk[2:]:
        x, y, z = part["positions"].T
        if y.max() > 1.25:
            _standard_arm(x, y, z, preset)
        elif y.max() > .50:
            _standard_leg(x, y, z, preset)


def _standard_arm(x, y, z, preset):
    distance = abs(x)
    shoulder = 1.-_smooth(distance, .177, .334)
    forearm = 1.-_smooth(distance, .52, .69)
    upper_arm = _bell(distance, .287, .152)
    # The standard sleeve volume includes cloth ease. Scale its envelope
    # without swinging the joint centres through the forearm and hand.
    gain = 1.+(preset.arm-1.)*forearm-.075*upper_arm
    arm_y, arm_z = REST["Arm.L"][1:]
    x += .79*preset.shoulder*shoulder*np.sign(x)
    y[:] = arm_y+(y-arm_y)*gain-.006*shoulder
    z[:] = arm_z+(z-arm_z)*gain


def _standard_leg(x, y, z, preset):
    pelvis = _smooth(y, .75, .91)
    calf = _bell(y, .348, .145)*_smooth(y, .16, .24)
    thigh = _bell(y, .686, .175)
    center = np.sign(np.mean(x))*REST["Leg.L"][0]
    width = 1.+(preset.thigh-1.)*thigh+(preset.calf-1.)*calf
    radial = center+(x-center)*width
    x[:] = radial*(1.-pelvis)+x*preset.pelvis*pelvis
    z *= 1.+(preset.depth-1.)*pelvis+.66*(width-1.)*(1.-pelvis)
