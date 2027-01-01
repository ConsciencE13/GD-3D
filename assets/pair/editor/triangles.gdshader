shader_type spatial;
render_mode unshaded, cull_disabled;
uniform sampler2D atlas : source_color, filter_nearest, repeat_disable;
varying vec3 bary;
void vertex() {
	int corner = VERTEX_ID % 3;
	bary = (corner == 0) ? vec3(1.,0.,0.) : ((corner == 1) ? vec3(0.,1.,0.) : vec3(0.,0.,1.));
}
void fragment() {
	vec3 texel = texture(atlas, UV).rgb * COLOR.rgb;
	vec3 gradient = max(fwidth(bary), vec3(0.00001));
	vec3 pixel = bary / gradient;
	float edge = 1. - smoothstep(0.05, 0.65, min(min(pixel.x,pixel.y),pixel.z));
	// Preserve the texture where several edges fall inside a single pixel.
	float spacing = 1. / max(max(gradient.x, gradient.y), gradient.z);
	float contrast = mix(0.14, 0.82, smoothstep(0.45, 4.1, spacing));
	ALBEDO = mix(texel * 0.85, vec3(0.74, 0.99, 1.), edge * contrast);
}
