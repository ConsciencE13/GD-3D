shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled, shadows_disabled;

// All sky features share a world-space bearing with the reflection on the sea.
uniform vec2 sun = vec2(0.197, 0.065);
uniform float clock_s = 0.0;

float hash(vec2 p) {
    vec3 p3 = fract(p.xyx * vec3(0.1031,0.1030,0.0973));
    p3 += dot(p3,p3.yzx + 33.33);
    return fract((p3.x + p3.y)*p3.z);
}
float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f*f*(3.0-2.0*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1)),f.x),f.y);
}
float puff(vec2 p) {
    float n = 0.0;
    float a = 0.56;
    for (int i=0; i<5; i++) {
        n += noise(p)*a;
        a *= 0.5;
        p = p*2.12+vec2(3.2,1.75);
    }
    return n;
}
void fragment() {
    vec3 v = normalize((INV_VIEW_MATRIX*vec4(-VIEW,0.0)).xyz);
    vec2 p = v.xy/max(-v.z,0.2);
    vec2 delta = p-sun;
    float r = length(delta);
    float x = p.x;
    float h = p.y;
    float hot = exp(-5.0*r);
    // Hue bands continue under the horizon. A few grains limit visible banding.
    vec3 col = mix(vec3(1.0,0.69,0.47),vec3(0.94,0.36,0.51),smoothstep(-0.03,0.124,h));
    col = mix(col,vec3(0.355,0.27,0.58),smoothstep(0.06,0.23,h));
    col = mix(col,vec3(0.046,0.12,0.30),smoothstep(0.17,0.33,h));
    col = mix(col,vec3(1.0,0.84,0.49),0.85*hot);
    vec2 wind = vec2(clock_s*0.002,0);
    vec2 bank = (p+wind)*vec2(6.0,15.0)+vec2(8.13,4.65);
    bank.y += 0.17*sin(x*8.0);
    float shape = puff(bank);
    float clouds = shape + 0.155*noise(p*vec2(13.0,150.0)) - 0.135*exp(-27.0*r);
    float mass = smoothstep(0.622,0.633,clouds);
    float edge = smoothstep(0.582,0.594,clouds);
    float altitude = smoothstep(0.025,0.27,h);
    vec3 low = mix(vec3(1.0,0.54,0.41),vec3(0.89,0.26,0.49),altitude);
    vec3 high = mix(vec3(0.83,0.36,0.54),vec3(0.215,0.17,0.41),altitude);
    vec3 base = mix(low,high,smoothstep(0.61,0.755,clouds));
    col = mix(col,mix(low,vec3(1.0,0.82,0.49),hot),edge*0.8);
    col = mix(col,base,mass*0.95);
    float wisp = puff((p-wind)*vec2(8,115)+vec2(1,9));
    col = mix(col,low,0.47*smoothstep(0.65,0.68,wisp));
    vec2 stargrid = p*63.0;
    float star = hash(floor(stargrid));
    float sparkle = (1.0-smoothstep(0.008,0.068,length(fract(stargrid)-0.5)));
    col += 0.8*smoothstep(0.16,0.29,h)*step(0.92,star)*sparkle*(1.0-mass);
    col += vec3(0.55,0.25,0.063)*exp(-11.0*r);
    col += vec3(0.3,0.26,0.10)*exp(-55.0*abs(r-0.042));
    float disc = 1.0-smoothstep(0.0414,0.0422,r);
    col = mix(col,vec3(1.0,0.995,0.81),disc);
    float veil = noise(p*vec2(27.0,312.0)+65.0);
    col = mix(col,vec3(1.0,0.62,0.34),0.6*disc*smoothstep(0.61,0.66,veil)*(1.0-smoothstep(0.029,0.064,h)));
    col += (hash(floor(FRAGCOORD.xy))-0.5)*0.011;
    ALBEDO = OUTPUT_IS_SRGB ? col : pow(max(vec3(0.0),col),vec3(2.2));
}
