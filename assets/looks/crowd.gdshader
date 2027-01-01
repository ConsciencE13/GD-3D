shader_type spatial;
render_mode cull_disabled, fog_disabled, shadows_disabled; // casts shadows, takes none: its own would band on flat faces
// Joints are folded here, so a thousand people cost one draw call per silhouette.
// UV = (palette part, joint), UV2.x = side. Motion is a function of `now` only.
#include "res://looks/surface.gdshaderinc"
uniform float now = 0.0;
uniform int motion = 0;      // 0 idle, 1 walk, 2 cheer
uniform float route = 24.0;  // walking distance before the person starts over, metres
uniform vec3 skins[8];
uniform vec3 hairs[8];
uniform vec3 pants[8];
uniform vec3 air_color = vec3(0.72, 0.80, 0.88);
uniform float air_density = 0.0;
uniform float air_from = 0.0;
varying flat vec3 paint;
varying vec3 shape;

void fold(inout vec3 v, inout vec3 n, vec3 joint, float a) {
    float c = cos(a);
    float s = sin(a);
    v -= joint;
    v.yz = vec2(c * v.y - s * v.z, s * v.y + c * v.z);
    n.yz = vec2(c * n.y - s * n.z, s * n.y + c * n.z);
    v += joint;
}

void vertex() {
    int part = int(UV.x + 0.5);
    int joint = int(UV.y + 0.5);   // 1 thigh, 2 shin, 3 upper arm, 4 forearm
    float side = UV2.x;
    int pick = int(INSTANCE_CUSTOM.z + 0.5);
    paint = part == 0 ? skins[pick % 8] : part == 1 ? COLOR.rgb : part == 2 ? pants[pick / 64] : part == 3 ? hairs[(pick / 8) % 8] : vec3(0.13, 0.12, 0.13);
    float beat = INSTANCE_CUSTOM.x;
    float pace = INSTANCE_CUSTOM.y;
    float size = length(MODEL_MATRIX[1].xyz);
    float leg = 0.0;
    float knee = 0.0;
    float arm = 0.0;
    float elbow = 0.15;
    float lift = 0.0;
    float travel = 0.0;
    vec3 v = VERTEX;
    vec3 n = NORMAL;
    if (motion == 1) {
        float stride = 1.35;
        float gone = pace * now + beat * route;
        travel = mod(gone, route) - 0.5 * route;
        float w = TAU * gone / stride + (side > 0.0 ? 3.14159 : 0.0);
        float reach = 0.48;
        leg = -reach * sin(w);
        knee = 0.75 * max(0.0, cos(w));
        arm = reach * 0.8 * sin(w);
        elbow = 0.35;
        lift = 0.02 * cos(2.0 * w);
    } else {
        float w = TAU * (now * pace + beat);
        lift = 0.006 * sin(w * 0.5);
        arm = 0.05 * sin(w * 0.5 + side);
        if (motion == 2) {
            float up = 0.75 + 0.25 * sin(w * 0.37 + beat * 9.0);
            arm = -2.75 * up + 0.28 * sin(w * 2.0 + side * 0.8);
            elbow = 0.35 + 0.25 * sin(w * 2.0);
            lift = 0.07 * max(0.0, sin(w * 2.0));
        }
    }
    vec3 hip = vec3(side * 0.095, 0.90, 0.0);
    vec3 shoulder = vec3(side * 0.215, 1.40, 0.0);
    if (joint == 2) { fold(v, n, vec3(hip.x, 0.48, 0.0), knee); }
    if (joint == 4) { fold(v, n, vec3(shoulder.x, 1.12, 0.0), -elbow); }
    if (joint == 1 || joint == 2) { fold(v, n, hip, leg); }
    if (joint >= 3) { fold(v, n, shoulder, arm); }
    v.y += lift;
    v.z += travel / size;
    VERTEX = v;
    NORMAL = n;
    shape = VERTEX;
}

void fragment() {
    vec3 n = normalize(NORMAL);
    vec3 base = clamp(paint, 0.0, 1.0);
    float air = 1.0 - exp(-max(0.0, length(VERTEX) - air_from) * air_density);
    EMISSION = mix(look_paint(base, n, VIEW, INV_VIEW_MATRIX), air_color, air);
    ALBEDO = look_matte(base, n, INV_VIEW_MATRIX) * (1.0 - air);
    AO = 1.0 - look_painted;
}

void light() {
    DIFFUSE_LIGHT += look_lambert(NORMAL, LIGHT) * ATTENUATION * LIGHT_COLOR / PI;
}
