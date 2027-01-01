shader_type canvas_item;
render_mode unshaded;
// One finish for all styles. Every uniform at its default leaves the picture as it is.
uniform sampler2D frame_tex : hint_screen_texture, repeat_disable, filter_linear;
uniform float soft = 0.0;        // radius, px at a width of 720
uniform float saturation = 1.0;
uniform float contrast = 1.0;
uniform float black = 0.0;       // lifted black
uniform vec3 shadow_tint = vec3(0.0);  // added to the dark end
uniform vec3 light_tint = vec3(1.0);   // multiplies the bright end
uniform float halo = 0.0;
uniform float halo_from = 0.70;
uniform float grain = 0.0;       // standard deviation-like amount in 1/255
uniform float vignette = 0.0;
uniform float frame_id = 0.0;    // from absolute time, fixes the grain pattern
uniform float fade = 0.0;        // 1 = fade_color
uniform vec3 fade_color = vec3(0.0);
uniform float flash = 0.0;
uniform vec3 flash_color = vec3(1.0);

vec3 tap(vec2 uv) { return textureLod(frame_tex, uv, 0.0).rgb; }

float noise(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973) + frame_id * vec3(0.137, 0.211, 0.317));
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}

void fragment() {
    vec2 px = SCREEN_PIXEL_SIZE;
    float k = 1.0 / (px.x * 720.0);
    vec2 uv = SCREEN_UV;
    vec3 c = tap(uv);
    if (soft > 0.0) {
        vec2 s = px * soft * k;
        c = c * 0.4 + 0.15 * (tap(uv + vec2(s.x, 0.0)) + tap(uv - vec2(s.x, 0.0)) + tap(uv + vec2(0.0, s.y)) + tap(uv - vec2(0.0, s.y)));
    }
    if (halo > 0.0) {
        // A wide ring around lamps and windows. Explicit taps, because screen mip levels are not available everywhere.
        vec3 sum = vec3(0.0);
        for (int i = 0; i < 24; i++) {
            float a = float(i) * 2.39996;
            vec2 o = vec2(cos(a), sin(a)) * sqrt((float(i) + 0.5) / 24.0) * px * 26.0 * k;
            vec3 q = tap(uv + o);
            sum += q * smoothstep(halo_from, 1.0, max(q.r, max(q.g, q.b)));
        }
        c += (1.0 - c) * sum / 24.0 * halo;
    }
    float y = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(y), c, saturation);
    c = (c - 0.5) * contrast + 0.5;
    c *= mix(vec3(1.0), light_tint, smoothstep(0.15, 0.85, y));
    c += shadow_tint * pow(1.0 - clamp(y, 0.0, 1.0), 3.0);
    c = c * (1.0 - black) + black;
    if (vignette > 0.0) {
        vec2 v = SCREEN_UV - 0.5;
        c *= 1.0 - vignette * smoothstep(0.10, 0.50, dot(v, v));
    }
    if (grain > 0.0) {
        c += (noise(FRAGCOORD.xy) + noise(FRAGCOORD.xy + 61.7) - 1.0) * grain * 2.45 / 255.0;
    }
    c = mix(c, flash_color, flash);
    c = mix(c, fade_color, fade);
    COLOR = vec4(clamp(c, 0.0, 1.0), 1.0);
}
