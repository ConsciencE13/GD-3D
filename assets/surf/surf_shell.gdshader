shader_type spatial;
// Полотно пены по сетке 3 x 5: гребень (v=0), середина, рваный край (v=1); u вдоль гребня.
// Струи текут поперёк гребня (или вдоль при along). Форма из ключей, рисунок от clock_s.
render_mode unshaded, cull_disabled, shadows_disabled, depth_draw_never;
uniform float clock_s;
uniform vec3 net[15];            // ряды по 5 точек: гребень, середина, край
uniform vec3 cover;              // сколько пены у гребня, в середине, у края, 0..1
uniform float power = 1.0;
uniform float body = 0.0;        // непрозрачность воды под пеной
uniform vec3 tone = vec3(1.);    // яркость пены у гребня, в середине, у края
uniform vec2 span = vec2(1.5, .6);	// размер полотна для рисунка, м
uniform vec2 speed = vec2(0., .8);	// ход рисунка вдоль и поперёк, м/с
uniform vec2 ends = vec2(.12, .12);	// мягкость у u=0 и u=1
uniform float torn = .22;        // рваность края
uniform float along = 0.0;
uniform float lift = .02;        // сдвиг к камере, м: картинка та же, слой выше воды
uniform float silk = 0.0;        // 0 хлопья и сетка, 1 длинные гладкие струи
uniform float salt = 0.0;
uniform float soft = 0.0;        // 0 резкая пена, 1 смазанная, как на видео с движением
uniform float rim = 1.3;         // высота гребня волны: выше неё не вода, а взвесь в воздухе
uniform vec3 deep = vec3(.060, .300, .300);
uniform vec3 light = vec3(.290, .570, .530);
uniform sampler2D lace : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D feather : filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D cloud : filter_linear_mipmap_anisotropic, repeat_enable;

varying float tall;

vec3 row(int r, float u) {
	float k = clamp(u*4., 0., 3.999);
	int i = int(k);
	float f = k-float(i);
	vec3 b = net[r*5+i], c = net[r*5+i+1];
	vec3 a = i > 0 ? net[r*5+i-1] : 2.*b-c, d = i < 3 ? net[r*5+i+2] : 2.*c-b;
	return b+.5*f*(c-a+f*(2.*a-5.*b+4.*c-d+f*(3.*(b-c)+d-a)));
}

void vertex() {
	float u = UV.x, v = UV.y;
	vec3 a = row(0, u), m = row(1, u), b = row(2, u);
	// Три ряда через параболу, проходящую по всем трём.
	vec3 p = a*(1.-v)*(1.-2.*v)+m*4.*v*(1.-v)+b*v*(2.*v-1.);
	p += normalize(CAMERA_POSITION_WORLD-p)*lift;
	tall = p.y;
	VERTEX = (inverse(MODEL_MATRIX)*vec4(p, 1.)).xyz;
}

float three(vec3 a, float v) {
	return v < .5 ? mix(a.x, a.y, smoothstep(0., .5, v)) : mix(a.y, a.z, smoothstep(.5, 1., v));
}

// Высота пены: длинные струи, хлопья и мелкое зерно. Около 0 в среднем, разброс около 1.
float fluff(vec2 g, float blur, out float fine) {
	float wob = texture(cloud, g*vec2(.55, .35)+salt).r-.45;
	float s1 = texture(feather, vec2(g.x*.95+wob*.30, g.y*.20)+salt, blur).r-.54;
	float s2 = texture(feather, vec2(g.x*2.3+wob*.55, g.y*.62)+salt*1.7, blur).r-.54;
	float k1 = texture(lace, g*vec2(.95, .62)+wob*.22+salt, blur).r-.69;
	float k2 = texture(lace, g*vec2(2.9, 2.0)+wob*.30, blur).r-.69;
	fine = texture(lace, g*vec2(7.3, 5.3)+.3, blur).r-.69;
	float s3 = texture(feather, vec2(g.x*4.6+wob*.5, g.y*.36)+salt*.6, blur).r-.54;
	return mix(s1*2.6+s2*2.4+k1*1.5+k2*2.2+fine*1.6, s1*3.0+s2*1.4+s3*3.6+k2*1.0+fine*.8, silk)/.66;
}

void fragment() {
	float u = UV.x, v = UV.y;
	vec2 p = vec2(u, v)*span-speed*.62*(1.-.35*soft)*clock_s;
	vec2 g = along > .5 ? p.yx : p;
	float fine, other;
	// Смаз: мелкий рисунок за кадр проходит больше своего размера, без смягчения он мигает.
	float h = fluff(g, 1.35+soft, fine);
	float haze = fluff(g+.004, 3.1+soft, other);
	float slope = haze-fluff(g+(along > .5 ? vec2(.035, -.02) : vec2(-.02, .035)), 2.3, other);
	float ragged = texture(cloud, p*vec2(1.7, .9)+salt).r*.55+texture(lace, p*vec2(2.3, 1.1)+salt).r*.45-.56;
	float tip = v+ragged*torn*3.2*smoothstep(.15, .9, v);
	float top_ = v-max(ragged, -.05)*.20;
	float side = smoothstep(0., ends.x, u+ragged*ends.x*1.4)*smoothstep(0., ends.y, 1.-u+ragged*ends.y*1.4);
	float c = three(cover, clamp(tip, 0., 1.))*power;
	// Плотность спадает за рваным краем: сначала сетка, потом отдельные капли.
	c *= mix(1., .0, smoothstep(.70, .98, tip));
	c *= side*smoothstep(-.01, .05, top_);
	// Смазанная пена: грань между нитью и водой шире.
	float foam = smoothstep(1.25-4.4*c-.5*soft, 3.25-4.4*c+.5*soft, h*.62+haze*.38+.25+fine*.9*(1.-soft));
	// Вокруг нитей мягкая пелена, в плотной пене просветов нет: её рисуют свет и тень.
	foam = max(foam, .72*smoothstep(1.3-4.4*c, 3.9-4.4*c, haze));
	foam = mix(foam, 1., smoothstep(.62, .95, c)*.80);
	foam *= smoothstep(0., .10, c);
	// За краем полотна отдельные капли: тёмные середины ячеек дают точки.
	float spot = smoothstep(.44, .33, texture(lace, g*vec2(3.1, 2.3)+salt).r)*smoothstep(.36, .56, texture(cloud, p*vec2(.9, .7)+salt*2.).r);
	spot += .8*smoothstep(.40, .30, texture(lace, g*vec2(6.7, 5.1)+salt*.3).r);
	foam = max(foam, min(spot, 1.)*smoothstep(.55, .80, tip)*(1.-smoothstep(.90, 1.20, tip))*side*min(power*1.5, 1.)*smoothstep(.08, .4, cover.z));
	float lit = mix(clamp(.50+.20*slope+.13*haze+.06*h+.35*fine, 0., 1.), .58, .5*soft);
	vec3 white = mix(vec3(.62, .59, .555), vec3(.940, .860, .805), lit)*three(tone, v);
	float sky = smoothstep(rim-.03, rim+.10, tall);
	float wet = (1.-sky)*body*side*smoothstep(0., .05, top_)*(1.-smoothstep(.55, .98, tip))*min(power*1.5, 1.);
	vec3 water = mix(light, deep, smoothstep(.0, .75, v))*(.92+.30*(texture(cloud, g*vec2(1.3, .25)+salt).r-.45)+.035*h);
	// Между струями вода светлее: в ней взвесь пузырьков.
	float milk = smoothstep(.10, .6, c)*.62*side;
	water = mix(water, mix(vec3(.47, .60, .57), vec3(.80, .735, .675), sky), mix(milk, 1., sky));
	wet = max(wet, milk*.8*(1.-smoothstep(.8, 1.05, tip)));
	float a = foam+(1.-foam)*wet;
	ALBEDO = mix(water*wet, white, foam)/max(mix(wet, 1., foam), 1e-3);
	ALPHA = clamp(a, 0., 1.);
}
