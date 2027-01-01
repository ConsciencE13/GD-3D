shader_type spatial;
render_mode blend_add, unshaded, cull_disabled, depth_draw_never, fog_disabled, shadows_disabled;
uniform vec4 tint : source_color = vec4(1.0,0.46,0.12,1.0);
uniform float rays = 0.0;
void fragment() {
    vec2 p = UV-0.5;
    float h = length(p)*2.0;
    float star = exp(-abs(p.x)*110.0-abs(p.y)*16.0) + exp(-abs(p.y)*200.0-abs(p.x)*8.0);
    float f = 0.52*exp(-h*3.8)+0.96*exp(-h*7.3)+rays*star;
    ALBEDO = tint.rgb;
    ALPHA = tint.a*f*(1.0-smoothstep(0.7,1.0,h));
}
