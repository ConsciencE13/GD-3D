shader_type spatial;
render_mode unshaded, shadows_disabled, fog_disabled;

uniform float floor_radius;
varying vec3 stage;

void vertex() {
    stage = VERTEX;
}

void fragment() {
    // Broad overlapping light pools keep the curve free of a horizon line.
    float r = length(stage.xz);
    float curve = smoothstep(floor_radius - 1.7, floor_radius + 2.4, r);
    float sky = smoothstep(0.35, 5.2, stage.y);
    vec3 paper = mix(vec3(0.30,0.30,0.34), vec3(0.12,0.12,0.16), smoothstep(0.0,2.4,stage.y));
    paper += vec3(.054,.046,.043) * exp(-0.22 * r * r);
    paper += .025 * cos(stage.x*1.5) * (1.0 - sky);
    // Static, sub-code-value grain suppresses banding on 8-bit viewports.
    float grain = fract(52.982 * fract(dot(FRAGCOORD.xy, vec2(0.06711, 0.00584))));
    paper += (grain - 0.5) / 255.0;
    ALBEDO = OUTPUT_IS_SRGB ? paper : pow(paper, vec3(2.2));
}
