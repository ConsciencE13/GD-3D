shader_type spatial;
render_mode unshaded, cull_disabled, shadows_disabled, fog_disabled;
void fragment() {
	vec2 q = SCREEN_UV - vec2(0.5, 0.43);
	float brightness = exp(-3.3 * dot(q,q));
	vec3 c = mix(vec3(.111,.135,.17),vec3(.318,.364,.403),brightness);
	c += 0.018 * vec3(-q.x*3.,0.,q.x*3.);
	c += (fract(sin(dot(FRAGCOORD.xy,vec2(12.989,78.233)))*43758.)-.5)/255.;
	ALBEDO = OUTPUT_IS_SRGB ? c : pow(c,vec3(2.2));
}
