shader_type spatial;
// Волна одним листом: передний план, стена, гребень, тыл и море до берега.
// UV.x поперёк кадра -1..1, UV.y вдоль профиля 0..3. Всё от clock_s и ключей, состояния нет.
render_mode unshaded, cull_disabled, shadows_disabled, depth_draw_never;
const int MARKS = 16;
uniform float clock_s;
uniform float crest[5];          // высота гребня, м, в узлах x = -2s, -s, 0, s, 2s
uniform float curl[5];           // вынос губы вперёд, м
uniform float froth[5];          // пена на самой кромке, 0..1
uniform float knot_step = 0.75;
uniform vec4 body;               // z подошвы, y подошвы, z гребня, y моря за волной
uniform vec2 flow;               // пройденный водой путь вдоль x и вверх по стене, м
uniform vec3 ride;               // точка воды под доской
uniform vec3 fit;                // склон под доской: ширина по x, длина к камере, доля
uniform mat4 board_inv;
uniform vec4 mark_a[MARKS];      // начало пенного следа и радиус
uniform vec4 mark_b[MARKS];      // конец и сила
uniform int marks = 0;
uniform vec4 glint;              // x, y, радиус, сила солнечных искр
uniform sampler2D lace : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D feather : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D cloud : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D ripple : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D mirror : filter_linear, repeat_disable;
uniform float mirror_on = 0.0;
uniform vec3 deep = vec3(.078, .292, .302);
uniform vec3 mid = vec3(.062, .418, .396);
uniform vec3 top = vec3(.225, .525, .468);
uniform vec3 far_tint = vec3(.52, .575, .545);
varying vec3 w;
varying vec3 nw;
varying vec2 q;                  // метры вдоль волны и вдоль профиля
varying float v;                 // высота на волне 0..1

float knots(float a[5], float x) {
	float k = clamp(x / knot_step + 2.0, 0.0, 3.999);
	int i = int(k);
	float f = k - float(i);
	float p0 = a[max(i-1, 0)], p1 = a[i], p2 = a[i+1], p3 = a[min(i+2, 4)];
	return p1 + .5*f*(p2-p0 + f*(2.*p0-5.*p1+4.*p2-p3 + f*(3.*(p1-p2)+p3-p0)));
}

float swell(vec2 p) {
	p -= flow;
	return .030*sin(p.x*1.9 + p.y*1.1) + .022*sin(p.x*-1.3 + p.y*3.1 + 1.7) + .012*sin(p.x*4.3 + p.y*4.9 + .6) + .008*sin(p.x*9.1 - p.y*3.7 + 2.1);
}

vec3 sheet(vec2 uv, out float along, out float high) {
	float s = uv.y, z, y, x;
	float back = s > 2. ? pow(s-2., 3.)*66. : 0.;
	float f = clamp(s-1., 0., 1.);
	float rough_z = s < 1. ? mix(3.6, body.x, s) : mix(body.x, body.z, f) - back;
	x = uv.x*(1.9 + .62*(4.2-rough_z));
	float c = knots(crest, x), lip = knots(curl, x);
	float a = f*1.36;
	z = s < 1. ? rough_z : body.x + (body.z-body.x)*sin(a)/sin(1.36);
	y = body.y + (c-body.y)*(1.-cos(a))/(1.-cos(1.36));
	z += lip*pow(f, 3.5)*exp(-back*1.2);
	y -= .22*lip*pow(f, 9.)*exp(-back*3.);
	z -= back;
	y = mix(y, body.w, smoothstep(0., 3.2, back));
	along = s < 1. ? body.x-rough_z : f*2.3 + back;
	y += swell(vec2(x, along))*(1.-.55*f)*(1. - .8*smoothstep(.5, 6., back));
	// Кромка живая: пологие горбы едут вместе с водой.
	float hump = x-flow.x;
	y += f*f*(.032*sin(hump*2.1+.4)+.020*sin(hump*4.7+1.9)+.009*sin(hump*10.3))*exp(-back*.5);
	// Вода поднимается туда, где идёт доска: широкий склон и узкий прогиб под днищем.
	vec3 r = ride;
	float fz = clamp((z-body.x)/(body.z-body.x), 0., 1.);
	float ra = asin(clamp((r.z-body.x)/(body.z-body.x), 0., 1.)*sin(1.36));
	float rest = body.y + (knots(crest, r.x)-body.y)*(1.-cos(ra))/(1.-cos(1.36));
	float dz = z-r.z;
	// За доской склон не падает, а переходит в стену: иначе бугор закрывает подошву волны.
	float wide = exp(-pow((x-r.x)/fit.x, 2.) - (dz > 0. ? pow(dz/fit.y, 2.) : 0.))*(1.-smoothstep(.0, .85, f));
	y += (r.y-rest)*wide*fit.z;
	vec3 p = vec3(x, y, z);
	vec3 l = (board_inv*vec4(p, 1.)).xyz;
	float near = exp(-pow(l.x/.42, 2.)-pow((l.z+.28)/.55, 2.))*fit.z;
	float over = exp(-pow(l.x/.55, 2.)-pow((l.z-.05)/1.05, 2.))*fit.z;
	float shift = -(l.y+.052)/max(board_inv[1][1], .3);
	p.y += shift < 0. ? shift*min(over*1.25, 1.) : shift*near;
	high = clamp((p.y-body.y)/(c-body.y), 0., 1.);
	if (s > 2.) high = 1.;
	return p;
}

void vertex() {
	float a, h, t;
	vec3 p = sheet(UV, a, h);
	vec2 e = vec2(.006, .012);
	vec3 px = sheet(UV+vec2(e.x, 0.), t, t), mx = sheet(UV-vec2(e.x, 0.), t, t);
	float s1 = UV.y > 1.99 && UV.y < 2.01 ? 0. : e.y;
	vec3 py = sheet(UV+vec2(0., s1), t, t), my = sheet(UV-vec2(0., e.y), t, t);
	nw = normalize(cross(px-mx, py-my));
	w = p; q = vec2(p.x, a); v = h;
	VERTEX = (inverse(MODEL_MATRIX)*vec4(p, 1.)).xyz;
	NORMAL = nw;
}

float line(vec3 p, vec3 a, vec3 b, float r) {
	vec3 d = b-a;
	float k = clamp(dot(p-a, d)/max(dot(d, d), 1e-5), 0., 1.);
	return 1.-smoothstep(.12, 1.08, length(p-a-d*k)/r);
}

void fragment() {
	vec3 n = normalize(FRONT_FACING ? nw : nw);
	vec3 eye = normalize(CAMERA_POSITION_WORLD-w);
	if (dot(n, eye) < 0.) n = -n;
	float dist = length(CAMERA_POSITION_WORLD-w);
	float flat_ = smoothstep(.35, 1.02, n.y);
	vec2 m = q + vec2(-flow.x, -flow.y);
	// Рябь: два слоя, вытянуты поперёк. На стене мельче и слабее.
	vec2 r1 = texture(ripple, m*vec2(.17, .50)+vec2(clock_s*.03, 0.)).rg*2.-1.;
	vec2 r2 = texture(ripple, m*vec2(.44, 1.15)+vec2(.37, clock_s*.07)).rg*2.-1.;
	float calm = mix(.24, .62, flat_);
	vec2 r = (r1*1.15+r2*.5)*calm;
	float away_near = smoothstep(5., 9., dist);
	vec3 side = normalize(cross(vec3(0., 1., 0.), n)+vec3(1e-4, 0., 0.));
	vec3 upn = cross(n, side);
	vec3 nn = normalize(n + side*r.x*.35 + upn*r.y*.75);
	float soft = texture(cloud, m*vec2(.16, .22)).r, soft2 = texture(cloud, m*vec2(.55, .35)+.4).r;
	vec3 c = mix(deep, mid, smoothstep(.12, .50, v+(soft-.5)*.16));
	c = mix(c, top, smoothstep(.40, .88, v+(soft-.5)*.34)*.95);
	c *= .84+.32*soft2;
	c += vec3(.03, .075, .06)*smoothstep(.70, .97, v)*smoothstep(.35, .75, soft);
	// Струи вверх по стене: вода тянется к гребню.
	float pull = texture(feather, vec2(m.x*.55+.35*m.y, m.y*.16-.10*m.x)).r*.6+texture(feather, vec2(m.x*1.1+.6*m.y, m.y*.31)+.4).r*.4;
	c += vec3(.030, .046, .042)*(pull-.48)*(1.-flat_)*smoothstep(.1, .5, v);
	// Внутри трубы струи гнутся дугой вокруг её оси и светлеют к губе.
	float barrel = smoothstep(.1, .7, curl[3]);
	if (barrel > 0.) {
		vec2 o = w.xy-vec2(.05, .25);
		float ro = length(o*vec2(.80, 1.)), an = atan(o.x, o.y);
		float arcs = texture(feather, vec2(ro*1.15+.12*sin(an*2.), an*.30-clock_s*.22)).r*.6+texture(feather, vec2(ro*2.7, an*.55-clock_s*.35)+.3).r*.4-.54;
		float near_lip = smoothstep(.45, 1.15, ro)*smoothstep(-.9, .5, an)*(1.-flat_*.7);
		c += vec3(.28, .32, .29)*max(arcs, -.10)*near_lip*barrel;
		c += vec3(.060, .085, .075)*smoothstep(.75, 1.2, ro)*smoothstep(-.7, .7, an)*barrel*(1.-flat_);
	}
	// Светлые и тёмные штрихи ряби.
	float streak = r.y;
	c += vec3(.10, .105, .095)*smoothstep(.06, .50, streak)*mix(.30, .80, flat_);
	c *= 1.-.20*smoothstep(.05, .5, -streak)*mix(.5, 1., flat_);
	// Крупные косые отблески неба на спокойной воде, сильнее к солнцу справа.
	vec2 slant = vec2(m.x*.50+m.y*.16, m.y*1.25-m.x*.42);
	float shine = texture(cloud, slant*vec2(.30, .66)+.15).r*.62+texture(cloud, slant*vec2(.85, 2.1)+.6).r*.38;
	c = mix(c, vec3(.47, .45, .39), smoothstep(.50, .74, shine)*flat_*mix(.16, .62, smoothstep(-.3, .9, w.x))*(1.-away_near));
	float fr = pow(1.-max(dot(nn, eye), 0.), 4.);
	c = mix(c, vec3(.60, .62, .58), clamp(fr*.55, 0., .5));
	c = mix(c, vec3(.60, .585, .50)*(.9+.3*soft), smoothstep(2.05, 2.6, q.y/1.15)*.35);
	float away = 1.-exp(-max(dist-8., 0.)/16.);
	c = mix(c, far_tint*(.93+.20*soft2), away);
	// Тень доски: луч к солнцу за волной пересекает плоскость доски.
	vec3 up_l = (board_inv*vec4(w, 1.)).xyz, ray = mat3(board_inv)*normalize(vec3(.22, .62, -.75));
	float hop = -up_l.y/max(ray.y, .12);
	vec3 hit = up_l+ray*hop;
	float blur = .10+.35*max(hop, 0.);
	float dark = (1.-smoothstep(1.-blur, 1.+blur, length(vec2(hit.x/.27, (hit.z-.1)/.88)+r*.10)))*step(0., hop)*(1.-smoothstep(1.2, 2.2, hop));
	c *= 1.-vec3(.36, .28, .30)*dark;
	// Отражение героини и доски: зеркальная камера, рябь ломает столб по вертикали.
	if (mirror_on > .5) {
		vec2 at = vec2(SCREEN_UV.x, 1.-SCREEN_UV.y);
		// Чем дальше от доски, тем сильнее столб размыт: под водой видна муть, а не второй человек.
		float deep_k = smoothstep(.15, 1.1, length(w.xz-ride.xz));
		vec2 d = vec2(r.x*mix(.030, .075, deep_k), r.y*mix(.020, .05, deep_k));
		vec4 sum = vec4(0.);
		for (int i = 0; i < 14; i++) {
			float k = float(i)/13.-.5;
			float side_k = fract(float(i)*.618)-.5;
			vec2 u = at+d*(1.+.8*k)+vec2(side_k*mix(.006, .040, deep_k), k*mix(.02, .11, deep_k));
			sum += texture(mirror, clamp(u, vec2(.002), vec2(.998)))*step(0., u.y)*step(u.y, 1.);
		}
		sum /= 14.;
		float seen = sum.a*(1.-smoothstep(.72, .95, v))*(1.-away);
		c = mix(c, c*vec3(.52, .64, .60)+.06*sum.rgb, min(seen*1.35, 1.)*(.95-.35*smoothstep(.1, .6, streak)));
	}
	// Пена: плотность из следов, рисунок из сетки ячеек.
	float dens = 0.;
	vec3 torn = 1.0*vec3(texture(cloud, m*.31+.1).r-.5, texture(cloud, m*.31+.6).r-.5, 0.)+.45*vec3(texture(cloud, m*.9+.3).r-.5, texture(cloud, m*.9+.8).r-.5, 0.);
	for (int i = 0; i < marks; i++)
		dens = max(dens, line(w+torn*mark_a[i].w, mark_a[i].xyz, mark_b[i].xyz, mark_a[i].w)*mark_b[i].w);
	float edge = knots(froth, w.x);
	dens = max(dens, edge*smoothstep(.90-.22*edge, 1., v)*(1.-smoothstep(2.6, 4.6, q.y)));
	vec3 l = (board_inv*vec4(w, 1.)).xyz;
	float rim = length(vec2(l.x/.27, (l.z-.1)/.86));
	dens = max(dens, .62*(1.-smoothstep(.98, 1.16, rim))*smoothstep(.45, -.5, l.z)*smoothstep(-.35, -.1, -abs(l.y)));
	vec2 fu = m*vec2(.62, .50);
	float l1 = texture(lace, fu).r, l2 = texture(lace, fu*2.7+.31).r, l3 = texture(cloud, fu*1.3).r;
	float l4 = texture(feather, vec2(fu.x*1.5+fu.y*.5, fu.y*.75)).r, l5 = texture(lace, fu*6.1+.77).r;
	float net = l1*.26+l2*.22+l5*.14+l3*.14+l4*.24;
	float foam = smoothstep(.94-dens, 1.36-dens, net+.10*(soft-.5)*2.);
	foam = max(foam, smoothstep(.80, 1.05, dens)*(.55+.50*net));
	float e1 = texture(lace, fu+vec2(.012, .016)).r*.5+texture(lace, fu*2.7+.31+vec2(.02, .03)).r*.5;
	float lit = clamp(.62+1.5*((l1+l2)*.5-e1)+.25*(n.y-.3), 0., 1.);
	vec3 white = mix(vec3(.66, .68, .67), vec3(.94, .895, .85), lit);
	c = mix(c, c*.60+vec3(.15, .27, .25), smoothstep(.10, .85, dens)*.60);
	c = mix(c, white, foam*.94*(1.-away*.5));
	// Солнечные искры на стене.
	float s1 = texture(cloud, m*vec2(5.9, 4.1)).r*texture(cloud, m*vec2(8.3, 9.7)+.2).r;
	float gl = glint.w*(1.-smoothstep(.1, 1., length((w.xy-glint.xy)/(glint.z*vec2(.55, 1.)))));
	gl *= 1.-smoothstep(.55, .9, n.y);
	c += vec3(1., .86, .62)*smoothstep(.40, .49, s1*(.72+.5*gl))*gl;
	ALBEDO = clamp(c, 0., 1.);
	ALPHA = 1.;		// слой без записи глубины, порядок рядов задаёт surf.gd
}
