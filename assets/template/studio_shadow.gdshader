shader_type spatial;
render_mode unshaded, shadows_disabled, fog_disabled, depth_draw_never;

varying float opacity;

void vertex() {
    opacity = INSTANCE_CUSTOM.r;
}

void fragment() {
    vec2 p = UV * 2.0 - 1.0;
    ALBEDO = vec3(0.055, 0.065, 0.125);
    ALPHA = opacity * exp(-5.5 * dot(p, p));
}
