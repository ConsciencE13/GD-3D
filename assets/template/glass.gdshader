shader_type spatial;
render_mode unshaded, cull_disabled;
uniform float clock_s;
varying vec3 pos;
float hash(float x){return fract(sin(x * 145.347) * 8743.056);}
void vertex(){pos=(MODEL_MATRIX*vec4(VERTEX,1.)).xyz;}
void fragment(){
    vec3 ray = normalize(pos-CAMERA_POSITION_WORLD);
    float x = (pos.x+ray.x*5.)*0.6;
    float ridge = .27+.065*floor(5.*hash(floor(x*2.2)));
    float y = (pos.y-1.27)/.84;
    float strip = fract((pos.x + clock_s*8.9 - pos.y*.37)*.82);
    vec3 col = mix(vec3(.8,.35,.215),vec3(1.,.815,.475),y);
    if(y<ridge) col=mix(col,vec3(.415,.27,.346),.51);
    if(strip < .134 || (strip>.164 && strip<.198)) col+=vec3(.096,.062,.089);
    col += vec3(.4,.32,.16)*exp(-abs(.29-ray.x)*9.);
    ALBEDO=col;
}
