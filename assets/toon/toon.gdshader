shader_type spatial;
render_mode cull_disabled;
// Один материал на глину и мягкий пластик. CUSTOM0 = точка в позе сборки, CUSTOM1 = её нормаль.
// COLOR записан в sRGB. В gl_compatibility сюда он приходит уже линейным (плашка 220,161,132),
// второй перевод делает кожу тёмно-красной. В Forward+ не проверялось. COLOR.a = затенение щелей.
uniform sampler2D atlas : source_color, filter_nearest, repeat_disable;
uniform sampler2D detail : filter_linear_mipmap_anisotropic, repeat_enable;
uniform bool swatch = false;      // тело: цвет из клетки атласа, COLOR.r = затенение
uniform float clay = 0.0;
uniform float grain = 1.0;
uniform float grain_scale = 3.2;
uniform float wrap = 0.42;
uniform float gloss = 0.25;
uniform float gloss_power = 26.0;
uniform vec3 scatter : source_color = vec3(1.0, 0.32, 0.2);
uniform float scatter_amount = 0.3;
uniform float rim = 0.12;
uniform vec3 stripe : source_color = vec3(1.0);
uniform vec2 stripe_rate = vec2(0.0, 0.5);
uniform float jaw = 0.0;
uniform float smile = 0.0;
uniform mat4 lag_near = mat4(1.0);
uniform mat4 lag_far = mat4(1.0);
uniform bool hair = false;
uniform float lag = 0.85;   // доля отставания: пряди 0.85, шары 0.30, иначе рывок их размазывает
uniform bool head = false;
uniform int hole_count = 0;
uniform vec2 hole[48];
uniform vec4 hole_box = vec4(0.0);
varying vec3 rest;
varying vec3 rest_n;
varying vec3 tone;
varying float open_air;
varying vec3 local;

void vertex() {
    rest = CUSTOM0.xyz;
    rest_n = CUSTOM1.xyz;
    tone = swatch ? vec3(1.0) : COLOR.rgb;
    open_air = swatch ? COLOR.r : COLOR.a;
    if (swatch && UV.y > 0.7) VERTEX = vec3(0.0, 0.3, 0.0);   // запасная голова GLB
    if (head) {
        VERTEX += UV2.x*jaw*vec3(0.0, -1.0, -0.25) + UV2.y*smile*vec3(sign(VERTEX.x)*0.35, 1.0, 0.55);
    }
    if (hair) {
        // UV2.x = доля длины. Корень стоит, середина помнит одну позу головы, кончик другую.
        float u = UV2.x;
        vec3 a = (lag_near*vec4(VERTEX, 1.0)).xyz;
        vec3 b = (lag_far*vec4(VERTEX, 1.0)).xyz;
        VERTEX = mix(VERTEX, mix(a, b, smoothstep(0.35, 1.0, u)), smoothstep(0.05, 0.9, u)*lag);
    }
    local = VERTEX;
}

bool in_mouth(vec2 p) {
    bool inside = false;
    for (int i = 0; i < hole_count; i++) {
        vec2 a = hole[i];
        vec2 b = hole[(i+1) % hole_count];
        if ((a.y > p.y) != (b.y > p.y) && p.x < (b.x-a.x)*(p.y-a.y)/(b.y-a.y)+a.x) inside = !inside;
    }
    return inside;
}

void fragment() {
    if (head && local.z > 0.0 && local.x > hole_box.x && local.y > hole_box.y
             && local.x < hole_box.z && local.y < hole_box.w && in_mouth(local.xy)) discard;
    vec3 c = tone;
    if (swatch) {
        c = texture(atlas, UV).rgb;
        float cell = floor(UV.x*16.0);
        float s = cell == 1.0 ? rest.y : (cell == 2.0 ? abs(rest.x) : -1.0);
        if (s > 0.0 && stripe_rate.x > 0.0) {
            float f = abs(fract(s*stripe_rate.x)-0.5)*2.0;
            float e = fwidth(s)*stripe_rate.x*2.0+0.02;
            c = mix(c, stripe, smoothstep(stripe_rate.y-e, stripe_rate.y+e, f));
        }
    }
    vec3 n = normalize(NORMAL);
    float high = 0.0;
    if (clay > 0.0) {
        vec3 w = pow(abs(normalize(rest_n)), vec3(6.0));
        w /= w.x+w.y+w.z;
        vec3 q = rest*grain_scale;
        vec3 x = texture(detail, q.zy).rgb*2.0-1.0;
        vec3 y = texture(detail, q.xz+0.37).rgb*2.0-1.0;
        vec3 z = texture(detail, q.xy+0.71).rgb*2.0-1.0;
        vec3 g = vec3(0.0, x.y, x.x)*w.x + vec3(y.x, 0.0, y.y)*w.y + vec3(z.x, z.y, 0.0)*w.z;
        high = x.z*w.x + y.z*w.y + z.z*w.z;
        // Наклон высоты переносится на экран, поэтому карта держится и на согнутой руке.
        vec3 px = dFdx(VERTEX), py = dFdy(VERTEX);
        vec2 dh = vec2(dot(g, dFdx(rest)), dot(g, dFdy(rest)))*grain;
        vec3 r1 = cross(py, n), r2 = cross(n, px);
        float det = dot(px, r1);
        n = normalize(abs(det)*n - sign(det)*(dh.x*r1 + dh.y*r2));
        c *= 1.0+high*0.16;
    }
    float ao = mix(0.45, 1.0, open_air);
    // Щель не чернеет, а уходит в собственный тёплый тон.
    c *= mix(c*0.55+vec3(0.10, 0.03, 0.02), vec3(1.0), ao);
    NORMAL = n;
    float f = pow(1.0-clamp(dot(n, VIEW), 0.0, 1.0), 3.0);
    EMISSION = (c*0.7+0.3)*rim*f*ao*(0.35+0.65*clamp((INV_VIEW_MATRIX*vec4(n, 0.0)).y*0.6+0.5, 0.0, 1.0));
    ALBEDO = c;
    ROUGHNESS = 1.0;
    SPECULAR = 0.0;
}

void light() {
    float nl = dot(NORMAL, LIGHT);
    float shade = mix(1.0, ATTENUATION, smoothstep(-0.05, 0.25, nl));
    float d = clamp((nl+wrap)/(1.0+wrap), 0.0, 1.0);
    d *= mix(d, 1.0, 0.45);
    // Просвет: тёплая кромка сразу за границей света.
    float edge = smoothstep(-0.55, 0.05, nl)*(1.0-smoothstep(0.05, 0.75, nl));
    DIFFUSE_LIGHT += LIGHT_COLOR*shade*(vec3(d)+scatter*scatter_amount*edge)/PI;
    vec3 h = normalize(VIEW+LIGHT);
    float s = pow(max(dot(NORMAL, h), 0.0), gloss_power)*gloss*smoothstep(0.0, 0.2, nl);
    SPECULAR_LIGHT += LIGHT_COLOR*shade*s/PI;
}
