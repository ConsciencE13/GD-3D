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
    vec3 paper = mix(vec3(0.762, 0.811, 0.852), vec3(0.54, 0.638, 0.731), sky);
    paper += vec3(0.086, 0.071, 0.06) * curve * (1.0 - sky);
    paper -= vec3(0.043, 0.037, 0.026) * stage.x / (floor_radius + 2.4);
    paper += vec3(0.077, 0.068, 0.054) * exp(-0.44 * r * r);
    // Static, sub-code-value grain suppresses banding on 8-bit viewports.
    float grain = fract(52.982 * fract(dot(FRAGCOORD.xy, vec2(0.06711, 0.00584))));
    paper += (grain - 0.5) / 255.0;
    ALBEDO = OUTPUT_IS_SRGB ? paper : pow(paper, vec3(2.2));
}
