shader_type sky;
uniform vec3 sun_dir = vec3(-0.037,0.118,-0.992);
float hash(vec2 p) { return fract(sin(dot(p,vec2(13.13,45.27)))*1557.33); }
float noise2(vec2 p){
    vec2 a=floor(p), b=fract(p);
    b=b*b*(3.0-2.0*b);
    return mix(mix(hash(a),hash(a+vec2(1.0,0.0)),b.x),
               mix(hash(a+vec2(0.0,1.0)),hash(a+vec2(1.0)),b.x),b.y);
}
void sky() {
    vec3 e = EYEDIR;
    float h=max(0.0,e.y);
    float d=distance(e,normalize(sun_dir));
    vec3 color = mix(vec3(1.0,0.59,0.30), vec3(.981,.452,.445), smoothstep(0.0, .145, h));
    color=mix(color, vec3(.354,.328,.685),smoothstep(.11,.365,h));
    color=mix(color, vec3(.078,.083,.30),smoothstep(.32,.76,h));
    color+=vec3(.11,.267,.095)*exp(-4.5*d)+vec3(.08,.11,.18)*exp(-19.0*h);
    vec2 p=vec2(atan(e.x,-e.z)*3.9,h*17.8);
    float field=noise2(p)+.42*noise2(p*2.8)+.13*noise2(p*9.0)-.30;
    float w=field-.21*sin(p.y*2.0);
    if(w>.73){
        vec3 shade=mix(vec3(.985,.673,.498),vec3(.447,.273,.518),smoothstep(.075,.25,h));
        if(w<.79) shade = mix(vec3(1.0,.825,.529),vec3(.975,.519,.514),smoothstep(.075,.31,h));
        color=mix(color,shade,.79*smoothstep(.035,.10,h));
    }
    color += vec3(.53,.28,.064)*exp(-10.0*d);
    color += vec3(.33,.285,.172)*exp(-25.0*d);
    vec3 sun = mix(vec3(1.0,.873,.47),vec3(1.0,.998,.861),smoothstep(.049,.16,h));
    float disc = 1.0-smoothstep(.071,.072,d);
    if(h<.09 && fract((h+.004)*68.0)<.15) disc*=.28;
    color=mix(color,sun,disc);
    COLOR=color;
}
