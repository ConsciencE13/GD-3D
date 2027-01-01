shader_type spatial;
// Единичный шар: взгляд рисуется направлением, сам шар не вращается и форма глаза не плывёт.
uniform vec2 gaze = vec2(0.0);        // рыскание, тангаж в радианах
uniform vec4 lids = vec4(1.2, 0.0, -1.2, 0.0);   // край верхнего, наклон, край нижнего, наклон
uniform float iris_size = 0.55;
uniform float pupil_size = 0.5;
uniform vec3 iris : source_color = vec3(0.2, 0.45, 0.5);
uniform vec3 iris_low : source_color = vec3(0.5, 0.8, 0.7);
uniform vec3 white : source_color = vec3(0.97, 0.95, 0.91);
uniform float clay = 0.0;
varying vec3 d;

void vertex() { d = VERTEX; }

void fragment() {
    vec3 p = normalize(d);
    vec3 g = vec3(sin(gaze.x)*cos(gaze.y), sin(gaze.y), cos(gaze.x)*cos(gaze.y));
    float a = acos(clamp(dot(p, g), -1.0, 1.0))/iris_size;
    float e = fwidth(a)*1.2+0.012;
    vec3 side = normalize(cross(vec3(0.0, 1.0, 0.0), g));
    vec3 up = cross(g, side);
    vec2 q = vec2(dot(p, side), dot(p, up))/sin(iris_size);
    vec3 c = white*mix(vec3(0.93, 0.80, 0.78), vec3(1.0), smoothstep(-0.1, 0.75, p.z));
    float ray = 0.5+0.5*sin(atan(q.y, q.x)*22.0+sin(atan(q.y, q.x)*7.0)*1.5);
    vec3 ring = mix(iris_low, iris, smoothstep(-0.75, 0.55, q.y));
    ring *= mix(1.0, 0.82+0.25*ray, (1.0-clay)*smoothstep(0.4, 0.8, a));
    ring *= mix(1.0, 0.34, smoothstep(0.76, 0.96, a));
    c = mix(ring, c, smoothstep(1.0-e, 1.0+e, a));
    c = mix(vec3(0.012, 0.010, 0.016), c, smoothstep(pupil_size-e, pupil_size+e, a));
    // Тень века на шаре.
    float high = atan(p.y, p.z);
    float top = lids.x+lids.y*p.x;
    float low = lids.z+lids.w*p.x;
    float shade = smoothstep(0.0, 0.42, top-high)*smoothstep(-0.05, 0.22, high-low);
    c *= mix(vec3(0.38, 0.27, 0.30), vec3(1.0), shade);
    ALBEDO = c;
    ROUGHNESS = 1.0;
    SPECULAR = 0.0;
    // Два блика чуть отстают от взгляда, как отражение лампы.
    vec3 h1 = normalize(vec3(-0.25, 0.30, 0.92)+g*0.85*vec3(1.0, 1.0, 0.0));
    vec3 h2 = normalize(vec3(0.20, -0.24, 0.95)+g*0.85*vec3(1.0, 1.0, 0.0));
    float s1 = acos(clamp(dot(p, h1), -1.0, 1.0)), s2 = acos(clamp(dot(p, h2), -1.0, 1.0));
    float r1 = iris_size*0.30, r2 = iris_size*0.15;
    float lit = (1.0-smoothstep(r1*0.86, r1, s1))+(1.0-smoothstep(r2*0.8, r2, s2))*0.75;
    EMISSION = vec3(clamp(lit, 0.0, 1.0))*shade*0.95;
}

void light() {
    float nl = dot(NORMAL, LIGHT);
    DIFFUSE_LIGHT += LIGHT_COLOR*mix(1.0, ATTENUATION, 0.75*smoothstep(0.0, 0.3, nl))*clamp(nl*0.6+0.4, 0.0, 1.0)/PI;
}
