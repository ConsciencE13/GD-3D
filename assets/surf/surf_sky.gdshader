shader_type spatial;
// Закатное небо. Вектор взгляда вместо UV: размер щита на картинку не влияет.
render_mode unshaded, shadows_disabled, cull_disabled;
uniform float clock_s;
uniform sampler2D cloud : filter_linear_mipmap, repeat_enable;
uniform vec3 high = vec3(.868, .762, .695);
uniform vec3 low = vec3(.975, .835, .640);
uniform vec3 sun = vec3(.985, .895, .720);
uniform vec2 sun_at = vec2(.30, .10);
varying vec3 w;
void vertex() { w = (MODEL_MATRIX*vec4(VERTEX, 1.)).xyz; }
void fragment() {
	vec3 d = normalize(w-CAMERA_POSITION_WORLD);
	vec2 p = vec2(d.x/-d.z, d.y/-d.z);
	vec3 c = mix(low, high, smoothstep(.02, .30, p.y-.25*p.x));
	c = mix(c, sun, exp(-length((p-sun_at)*vec2(1., 1.5))*4.2));
	vec2 u = p*vec2(1.5, 4.2)+vec2(clock_s*.002, 0.);
	u += .10*texture(cloud, u*.6).r;
	float k = texture(cloud, u*.55).r*.65+texture(cloud, u*1.7+.3).r*.35;
	float puff = smoothstep(.46, .74, k)*smoothstep(.06, .17, p.y);
	c = mix(c, vec3(.985, .865, .760), puff*.55);
	c = mix(c, c*vec3(.93, .90, .92), smoothstep(.50, .28, k)*.5*smoothstep(.06, .2, p.y));
	ALBEDO = c;
}
