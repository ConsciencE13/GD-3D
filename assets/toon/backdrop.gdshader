shader_type spatial;
render_mode unshaded, cull_disabled, shadows_disabled;
// Фон без шва: пол и стена красятся одним градиентом экрана, огни размыты.
uniform vec3 top : source_color = vec3(0.5);
uniform vec3 low : source_color = vec3(0.3);
uniform vec3 glow : source_color = vec3(1.0);
uniform float lamps = 0.0;
float spot(vec2 p, vec2 c, float r) { return 1.0-smoothstep(r*0.72, r, length(p-c)); }
void fragment() {
    vec2 p = SCREEN_UV;
    p.y = 1.0-p.y;
    float ratio = VIEWPORT_SIZE.x/VIEWPORT_SIZE.y;
    vec2 q = vec2((p.x-0.5)*ratio, p.y-0.42);
    vec3 c = mix(top, low, smoothstep(0.05, 0.95, p.y));
    c = mix(c, glow, 0.55*exp(-dot(q, q)*9.0));
    float l = 0.0;
    for (int i = 0; i < 9; i++) {
        float f = float(i);
        vec2 at = vec2((fract(f*0.618)-0.5)*ratio*1.15, fract(f*0.377+0.13)*0.62-0.40);
        l += spot(q, at, 0.020+0.030*fract(f*0.731))*(0.25+0.5*fract(f*0.29));
    }
    c += glow*l*lamps*smoothstep(0.03, 0.12, dot(q, q));
    ALBEDO = c*(1.0-0.30*smoothstep(0.25, 0.75, length(q)));
}
