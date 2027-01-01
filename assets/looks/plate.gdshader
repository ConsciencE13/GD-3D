shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_never, shadows_disabled, fog_disabled;
uniform sampler2D tex : filter_linear_mipmap, repeat_disable;
uniform sampler2D tex_near : filter_nearest, repeat_disable;
uniform bool nearest = false;
uniform float opacity = 1.0;
uniform float haze = 0.0;
uniform vec3 haze_color = vec3(0.7, 0.8, 0.9);
uniform vec3 tint = vec3(1.0);
uniform float blur = 0.0;    // mip level, 0..6

vec3 exact(vec3 srgb) {
    // Compatibility turns albedo into linear light with a cubic fit and back with a power law.
    // Solve for the input that comes out as the painted value, as skin.gdshader does.
    vec3 target = pow((srgb + 0.055) / 1.055, vec3(2.4));
    vec3 v = max(srgb, vec3(0.04));
    for (int i = 0; i < 3; i++) {
        v += (target - v * (v * (0.305306011 * v + 0.682171111) + 0.012522878)) / (v * (0.915918033 * v + 1.364342222) + 0.012522878);
    }
    return v;
}

void fragment() {
    vec4 c;
    if (nearest) {
        c = texture(tex_near, UV);
    } else if (blur > 0.0) {
        vec2 s = exp2(blur) * 0.5 / vec2(textureSize(tex, 0));
        c = vec4(0.0);
        for (int i = 0; i < 8; i++) {
            float a = float(i) * 2.39996;
            vec4 q = textureLod(tex, UV + vec2(cos(a), sin(a)) * s * sqrt((float(i) + 0.5) / 8.0) * 1.6, blur);
            c += vec4(q.rgb * q.a, q.a);
        }
        c = vec4(c.rgb / max(c.a, 0.0001), c.a / 8.0);
    } else {
        c = texture(tex, UV);
    }
    vec3 rgb = mix(c.rgb * tint, haze_color, haze);
    ALBEDO = OUTPUT_IS_SRGB ? exact(clamp(rgb, 0.0, 1.0)) : pow(rgb, vec3(2.2));
    ALPHA = c.a * opacity;
}
