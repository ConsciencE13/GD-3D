shader_type spatial;
render_mode unshaded,cull_disabled,depth_draw_never,shadows_disabled;
uniform float strength=0.55;
void fragment(){
    float d=length(UV*2.0-1.0);
    ALBEDO=vec3(0.045,0.035,0.10);
    ALPHA=(1.0-smoothstep(0.06,1.0,d))*strength;
}
