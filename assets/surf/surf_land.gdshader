shader_type spatial;
// Берег и горы: цвет вершины уже освещён, здесь дымка, зерно и ветер. UV.x гибкость, UV.y дымка.
render_mode unshaded, shadows_disabled, cull_disabled;
uniform float clock_s;
uniform vec3 haze = vec3(.750, .632, .545);
uniform vec3 glow = vec3(.940, .775, .580);
uniform float grain = 0.0;
uniform sampler2D cloud : filter_linear_mipmap_anisotropic, repeat_enable;
varying vec3 w;
varying float fog;
void vertex() {
	vec3 p = (MODEL_MATRIX*vec4(VERTEX, 1.)).xyz;
	float a = clock_s*1.7+p.x*.35;
	p.x += UV.x*(.10*sin(a)+.05*sin(a*2.3+p.y));
	p.y += UV.x*.04*sin(a*1.9+p.x*3.);
	w = p; fog = UV.y;
	VERTEX = (inverse(MODEL_MATRIX)*vec4(p, 1.)).xyz;
}
void fragment() {
	vec3 d = normalize(w-CAMERA_POSITION_WORLD);
	float right = smoothstep(-.18, .26, d.x/-d.z);
	vec3 c = COLOR.rgb;
	if (grain > 0.) {
		float g = texture(cloud, w.xy*vec2(.045, .03)).r*.6+texture(cloud, w.xy*.17).r*.4;
		c *= 1.+grain*(g-.5);
	}
	ALBEDO = mix(c, mix(haze, glow, right), clamp(fog+.22*right*fog, 0., 1.));
}
