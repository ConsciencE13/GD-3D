// Shared surface styles for actors (skin.gdshader under GD_LOOK) and for set objects (object.gdshader).
// Colours are sRGB uniforms on purpose: they are mixed in display space, like a painted texture.
uniform vec2 look_cells = vec2(0.0);      // texel size in atlas pixels: above the neck, below it
uniform float look_neck = -1000.0;        // rest height of the neck, metres
uniform float look_nearest = 0.0;         // 1 = square texels, 0 = blurred ones
uniform float look_facet : hint_range(0.0, 1.0) = 0.0;
uniform float look_painted : hint_range(0.0, 1.0) = 0.0; // share of light drawn by the style, not by lamps
uniform vec3 look_key_dir = vec3(-0.45, 0.70, 0.55);
uniform vec3 look_key = vec3(1.0, 0.97, 0.93);
uniform vec3 look_shade = vec3(0.80, 0.77, 0.78);
uniform float look_lamp = 1.0;            // how much real lamps add on top
uniform float look_wrap : hint_range(0.0, 1.0) = 0.0;
uniform float look_shine = 0.0;
uniform float look_shine_power = 18.0;
uniform vec3 look_rim = vec3(1.0);
uniform float look_rim_gain = 0.0;
uniform vec3 look_low = vec3(1.0);        // tint of surfaces facing down
uniform float look_low_gain = 0.0;
uniform float look_patch = 0.0;           // texel drawn on surfaces without a texture, metres
uniform float look_grime : hint_range(0.0, 1.0) = 0.0; // its contrast
uniform float look_seed = 0.0;

float look_hash(vec3 p) {
    p = fract((p + look_seed) * vec3(0.1031, 0.1130, 0.0973));
    p += dot(p, p.yzx + 33.33);
    return fract((p.x + p.y) * p.z);
}

// Square texels at three scales: small flakes inside broad worn patches. Place is in rest pose, metres.
float look_worn(vec3 place, vec3 facing) {
    if (look_patch <= 0.0 || look_grime <= 0.0) {
        return 1.0;
    }
    // Nudge along the face so that a surface lying on a cell border does not flicker.
    vec3 cell = floor(place / look_patch - facing * 0.5 + 0.013);
    return 1.0 + look_grime * (0.30 * look_hash(cell) + 0.34 * look_hash(floor(cell / 3.0) + 71.0) + 0.36 * look_hash(floor(cell / 9.0) + 137.0) - 0.5);
}

vec3 look_decode(vec3 c, bool srgb) {
    return srgb ? mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c)) : c;
}

// Mean of a 3x3 grid inside one coarse texel. Averaging in linear light keeps thin lines from flickering.
vec3 look_cell(sampler2D tex, vec2 corner, float cell, ivec2 end, bool srgb) {
    vec3 sum = vec3(0.0);
    for (int i = 0; i < 3; i++) {
        for (int j = 0; j < 3; j++) {
            ivec2 p = ivec2((corner + (vec2(float(i), float(j)) + 0.5) / 3.0) * cell);
            sum += look_decode(texelFetch(tex, clamp(p, ivec2(0), end), 0).rgb, srgb);
        }
    }
    return sum / 9.0;
}

vec3 look_texels(sampler2D tex, vec2 uv, float cell, bool srgb) {
    ivec2 end = textureSize(tex, 0) - ivec2(1);
    vec2 p = uv * vec2(end + ivec2(1)) / cell;
    if (look_nearest > 0.5) {
        return look_cell(tex, floor(p), cell, end, srgb);
    }
    p -= 0.5;
    vec2 a = floor(p);
    vec2 f = p - a;
    return mix(mix(look_cell(tex, a, cell, end, srgb), look_cell(tex, a + vec2(1.0, 0.0), cell, end, srgb), f.x),
               mix(look_cell(tex, a + vec2(0.0, 1.0), cell, end, srgb), look_cell(tex, a + vec2(1.0), cell, end, srgb), f.x), f.y);
}

vec3 look_facet_normal(vec3 n, vec3 vertex, vec3 view) {
    vec3 flat_n = normalize(cross(dFdx(vertex), dFdy(vertex)));
    flat_n *= dot(flat_n, view) < 0.0 ? -1.0 : 1.0;
    return normalize(mix(n, flat_n, look_facet));
}

// Light that belongs to the style itself. Returns display-space colour for EMISSION.
vec3 look_paint(vec3 srgb, vec3 n, vec3 view, mat4 to_world) {
    float d = dot(normalize(mat3(to_world) * n), normalize(look_key_dir)) * 0.5 + 0.5;
    vec3 own = srgb * mix(look_shade, look_key, smoothstep(0.15, 0.85, d)) * look_painted;
    float edge = pow(1.0 - clamp(dot(n, view), 0.0, 1.0), 3.0);
    float up = (mat3(to_world) * n).y * 0.5 + 0.5;
    return clamp(own + look_rim * (look_rim_gain * edge * up) * mix(vec3(1.0), srgb, 0.5), 0.0, 1.0);
}

vec3 look_matte(vec3 linear_color, vec3 n, mat4 to_world) {
    float down = 0.5 - 0.5 * (mat3(to_world) * n).y;
    return linear_color * mix(vec3(1.0), look_low, look_low_gain * down) * look_lamp;
}

float look_lambert(vec3 n, vec3 l) {
    // Divided twice, so that softer light does not add energy.
    return max(dot(n, l) + look_wrap, 0.0) / ((1.0 + look_wrap) * (1.0 + look_wrap));
}

float look_gloss(vec3 n, vec3 l, vec3 v) {
    return look_shine * pow(clamp(dot(n, normalize(l + v)), 0.0, 1.0), look_shine_power) * step(0.0, dot(n, l));
}
