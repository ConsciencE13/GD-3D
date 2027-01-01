shader_type spatial;
// Брызги без частиц: место капли это баллистика от её рождения, рождение от номера и clock_s.
// mode 0 капли, 1 клубы, 2 полотно (UV.x вдоль кромки, UV.y возраст 0..1).
render_mode unshaded, cull_disabled, shadows_disabled, depth_draw_never;
uniform float clock_s;
uniform int mode = 0;
uniform vec3 from_a;             // кромка рождения в мире
uniform vec3 from_b;
uniform vec3 speed_a;            // скорость у концов кромки, м/с
uniform vec3 speed_b;
uniform vec3 jitter = vec3(.4);
uniform float gravity = -6.0;
uniform float life = .6;
uniform float amount = 1.0;
uniform vec2 size = vec2(.006, .016);
uniform float salt = 0.0;
uniform vec2 grain = vec2(1.6, 1.0);
uniform float root = 0.0;        // 1: рваное начало, 0: полотно приросло к доске
uniform float solid = 0.0;       // 0 кружево, 1 плотная пелена
uniform sampler2D lace : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D feather : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D cloud : filter_linear_mipmap_anisotropic, repeat_enable;
varying float age;
varying float seed;
varying float gain;
varying vec2 at;
varying vec3 w;

vec4 rnd(float n) {
	return fract(sin(vec4(n, n+17.3, n+41.9, n+73.7)*vec4(12.9898, 78.233, 37.719, 9.131))*vec4(43758.55, 24634.63, 19642.35, 35487.27));
}

vec3 path(vec3 p, vec3 v0, float t) {
	return p+v0*t*(1.-.22*t)+vec3(0., .5*gravity*t*t, 0.);
}

void vertex() {
	if (mode == 2) {
		float u = UV.x;
		float t = UV.y*life*clamp(.15+amount*1.15, 0., 1.);		// слабая струя ещё не долетела
		// Складки полотна едут вместе с водой: номер складки это момент рождения.
		float born = clock_s-t;
		float k1 = textureLod(cloud, vec2(u*.45+salt, born*.55), 4.).r*2.-1.;
		float k2 = textureLod(cloud, vec2(u*.8+salt+.5, born*.8), 3.5).r*2.-1.;
		vec3 v0 = mix(speed_a, speed_b, u)+jitter*vec3(k1, k2, -k1)*1.3;
		vec3 p = path(mix(from_a, from_b, u), v0, t);
		age = UV.y; seed = salt; at = vec2(u*length(from_b-from_a)+salt*3.1, born); gain = amount; w = p;
		VERTEX = (inverse(MODEL_MATRIX)*vec4(p, 1.)).xyz;
	} else {
		vec4 r = INSTANCE_CUSTOM;
		float turn = clock_s/life+r.x;
		float lap = floor(turn);
		age = fract(turn);
		vec4 h = rnd(mod(lap, 97.)*3.17+r.y*311.+salt), g = rnd(mod(lap, 89.)*5.71+r.z*173.+salt+9.);
		float t = age*life;
		vec3 v0 = mix(speed_a, speed_b, h.x)*(.55+.75*h.y)+jitter*(g.xyz*2.-1.)*vec3(1., 1., 1.);
		vec3 p = path(mix(from_a, from_b, h.x), v0, t), ahead = path(mix(from_a, from_b, h.x), v0, t+.02);
		float big = mix(size.x, size.y, pow(h.z, 3.));
		if (mode == 1) big *= .45+1.1*age;
		else big *= 1.-.35*age;
		gain = step(h.w, amount);
		vec3 eye = normalize(CAMERA_POSITION_WORLD-p);
		vec3 dir = ahead-p; dir -= eye*dot(dir, eye);
		float len = length(dir);
		vec3 up = mode == 0 && len > 1e-5 ? dir/len : normalize(cross(eye, vec3(1., 0., 0.)));
		vec3 rt = cross(up, eye);
		float a = mode == 1 ? r.w*6.28+age : 0.;
		vec2 c = mat2(vec2(cos(a), sin(a)), vec2(-sin(a), cos(a)))*(UV-.5);
		float pull = mode == 0 ? 1.+min(len/.02*.30, 1.8) : 1.;
		p += (rt*c.x+up*c.y*pull)*big*gain;
		seed = r.w; at = UV; w = p;
		VERTEX = (inverse(MODEL_MATRIX)*vec4(p, 1.)).xyz;
	}
}

void fragment() {
	float a; float lit = .7;
	if (mode == 2) {
		vec2 u = vec2(at.x*grain.x, at.y*grain.y);
		float l1 = texture(feather, u*vec2(.8, .42)).r, l2 = texture(feather, u*vec2(2.3, 1.5)+.37).r, l3 = texture(cloud, u*vec2(1.3, .5)+.2).r;
		float crumb = texture(lace, u*vec2(1.9, 1.3)+.13).r*.55+texture(lace, u*vec2(5.1, 3.7)+.71).r*.45;
		float net = mix(l1*.40+l2*.30+l3*.30, crumb*.74+l3*.26, .62+.36*age);
		float worn = (texture(cloud, u*vec2(.55, .6)+.5).r-.5);
		float side = min(UV.x, 1.-UV.x)+worn*.34*age;
		float edge = smoothstep(-.02, .30, side);
		float want = max(gain, .72*smoothstep(.05, .4, gain))*edge*mix(1.0, .26, pow(clamp(age+worn*.5, 0., 1.), .8))*mix(.92, 1.25, solid);
		a = smoothstep(.93-want, 1.27-want, net)*(1.-smoothstep(.62, 1., age+worn*.45));
		a *= mix(smoothstep(0., .03, age)*.3+.7, smoothstep(-.02, .09, age+worn*.25), root);
		float e = texture(feather, u*vec2(.8, .42)+vec2(.010, .010)).r*.5+texture(feather, u*vec2(2.3, 1.5)+.37+vec2(.02, .02)).r*.5;
		lit = clamp(.66+1.7*((l1+l2)*.5-e), 0., 1.);
		a *= mix(.90, .66, age);
		// Зерно: полотно рассыпается на капли.
		float dust = texture(lace, u*vec2(11.3, 8.1)+.27).r*.6+texture(cloud, u*vec2(9.1, 7.7)).r*.4;
		a *= mix(1., smoothstep(.34, .62, dust), .30+.55*age);
	} else if (mode == 1) {
		vec2 d = at-.5;
		float n = texture(cloud, at*.45+seed*7.).r*.6+texture(feather, at*.5+seed*3.).r*.4;
		a = smoothstep(.5, .12, length(d)+(.5-n)*.42)*(1.-age)*smoothstep(0., .12, age)*.44*gain;
		lit = clamp(.35+.9*n-d.y*.5, 0., 1.);
	} else {
		a = smoothstep(.5, .24, length(at-.5))*(1.-smoothstep(.7, 1., age))*.95*gain;
		lit = .55+.45*seed;
	}
	ALBEDO = mix(vec3(.69, .70, .68), vec3(.965, .915, .865), lit);
	ALPHA = clamp(a, 0., 1.);
}
