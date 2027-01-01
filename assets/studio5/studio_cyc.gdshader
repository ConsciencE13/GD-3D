shader_type spatial;
render_mode unshaded, shadows_disabled, fog_disabled;

uniform float floor_radius;
varying vec3 stage;
void vertex(){
    stage = VERTEX;
}
void fragment(){
    // A neutral sweep and floor. No sampling of the foreground image.
    float r = length(stage.xz);
    float sweep = smoothstep(floor_radius - 2.0, floor_radius + 2.4, r);
    float high = smoothstep(0.06, 3.05, stage.y);
    vec3 floor_lit = vec3(0.806, 0.834, 0.847);
    vec3 paper = mix(floor_lit, vec3(0.926,0.928,0.915),sweep);
    paper -= vec3(0.135,0.115,0.09) * high;
    paper += vec3(0.040,0.035,0.030) * exp(-0.14*stage.x*stage.x);
    paper -= vec3(0.010,0.009,0.008) * stage.x / floor_radius;
    // Thin floor marks indicate the zero point of each turntable.
    vec2 local = vec2(mod(stage.x+0.57,1.14)-0.57,stage.z);
    float radial = length(local);
    float edge = max(fwidth(radial),0.0008);
    float arc = (1.0-smoothstep(0.0,edge*1.28,abs(radial-0.451))) * smoothstep(0.02,0.22,abs(local.y));
    float mask = (1.0-step(2.85,abs(stage.x))) * (1.0-step(0.2,stage.y));
    paper -= vec3(0.102,0.088,0.078)*arc*mask;
    ALBEDO = OUTPUT_IS_SRGB ? paper : pow(paper,vec3(2.2));
}
