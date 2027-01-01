shader_type spatial;
render_mode unshaded,cull_disabled;
uniform float clock_s;
varying vec3 point;
float rnd(vec2 p){ return fract(sin(dot(p,vec2(6.76,2.33)))*894.5); }
void vertex(){ point=(MODEL_MATRIX*vec4(VERTEX,1.0)).xyz; }
void fragment(){
    vec3 ray=normalize(point-CAMERA_POSITION_WORLD);
    float haze=1.0-smoothstep(.013,.22,-ray.y);
    vec3 c=mix(vec3(.097,.215,.316),vec3(.775,.425,.444),haze);
    vec2 q=vec2(point.x*.58,point.z*2.3);
    q.x+=.31*sin(clock_s+q.y*.82);
    q.y+=sin(q.x*1.33+clock_s*.73)*.13;
    vec2 k=floor(q);
    float n = rnd(k);
    float dist = abs(ray.x+.037);
    float a=exp(-dist*8.8);
    float s = sin(clock_s*2.8+21.0*n)*.185+n;
    float lit = step(dist*.85+.52,s)*step(.57,fract(q.y));
    c+=vec3(.47,.158,.037)*a+ .035*floor(s*3.);
    c+=lit*mix(vec3(.21,.145,.11),vec3(.57,.4,.205),a);
    if(dist<.069+(n-.5)*.091 && s>.45) c=mix(c,vec3(1.,.866,.495),.89);
    ALBEDO=c;
}
