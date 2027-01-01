shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled, shadows_disabled;
uniform vec2 sun = vec2(0.197,0.065);
uniform float clock_s = 0.0;
varying vec3 world;
void vertex() {
    world = (MODEL_MATRIX * vec4(VERTEX,1.0)).xyz;
}
float hash(vec2 p) {
    vec3 a = fract(p.xyx*vec3(0.1031,0.1030,0.0973));
    a += dot(a,a.yzx + 33.33);
    return fract((a.x+a.y)*a.z);
}
float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f*f*(3.0-2.0*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1)),f.x),f.y);
}
void fragment() {
    vec3 ray = world-CAMERA_POSITION_WORLD;
    vec2 p = ray.xy/max(0.01,-ray.z);
    float d = max(0.0,-p.y);
    float t = clock_s;
    vec2 uv = world.xz;
    vec2 far_uv = vec2(p.x*19.0,d*238.0);
    vec2 close_uv = uv*vec2(1.5,2.85);
    vec2 a = vec2(0.46*t,0.88*t);
    float chop = noise(far_uv*0.78+a)*0.64 + noise(1.86*far_uv-a)*0.36;
    float waves = noise(close_uv*0.52+a)*0.56 + noise(close_uv*1.35-a)*0.30 + noise(close_uv*3.2+a)*0.14;
    float level = mix(chop,waves,smoothstep(0.05,0.21,d));
    float ripples = floor(level*7.0)*0.1667;
    vec3 sea = mix(vec3(0.36,0.27,0.51),vec3(0.085,0.27,0.46),smoothstep(0.0,0.15,d));
    sea = mix(sea,vec3(0.022,0.18,0.27),smoothstep(0.1,0.25,d));
    sea += vec3(0.06,0.18,0.17)*(ripples-0.53);
    sea += vec3(0.035,0.19,0.17)*step(0.652,level);
    float edge = abs(p.x-sun.x);
    float tint = exp(-7.7*edge)*exp(-7.0*d);
    sea = mix(sea,vec3(0.99,0.48,0.52),tint*(0.64+0.67*ripples));
    float glint = noise(far_uv*vec2(2.45,1.55)-a*0.28);
    float lw = mix(0.005,0.054,smoothstep(0.0,0.245,d));
    float trail = edge/(lw+0.08*glint);
    float crest = (level + glint*0.55 - 0.365*trail);
    sea = mix(sea,vec3(1.0,0.50,0.37),smoothstep(0.54,0.586,crest)*0.7);
    sea = mix(sea,vec3(1.0,0.78,0.46),smoothstep(0.735,0.785,crest));
    sea = mix(sea,vec3(1.0,0.978,0.72),smoothstep(0.93,0.981,crest));
    // A broken, dark reflection under the cape and a streak of lamp light.
    float headland = smoothstep(0.22,0.37,p.x+(waves-0.5)*0.115)*(1.0-smoothstep(0.08,0.2,d+0.07*(chop-0.4)));
    sea = mix(sea,vec3(0.13,0.12,0.26),headland*0.82);
    float streak = abs(p.x-0.334+(chop-0.5)*0.03);
    sea = mix(sea,vec3(1.0,0.643,0.308),(1.0-smoothstep(0.0,0.02,streak))*step(0.57,waves)*headland);
    sea += vec3(0.15,0.11,0.16)*step(0.782,level);
    ALBEDO = OUTPUT_IS_SRGB ? sea : pow(max(vec3(0.0),sea),vec3(2.2));
}
