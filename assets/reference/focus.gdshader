shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_never, depth_test_disabled, fog_disabled, shadows_disabled;
uniform sampler2D captured : hint_screen_texture, filter_linear_mipmap, repeat_disable;
uniform sampler2D depth : hint_depth_texture, filter_nearest, repeat_disable;
uniform float focus_m = 2.;
uniform float aperture : hint_range(0.,5.) = 2.4;
uniform float clear_m = .285;
void vertex() { POSITION=vec4(VERTEX.xy,1.,1.); }
void fragment(){
	float d=textureLod(depth,SCREEN_UV,0.).r;
	vec3 ndc=vec3(SCREEN_UV,d)*2.-1.;
	if (CLIP_SPACE_FAR==0.) { ndc.z=d; }
	vec4 view=INV_PROJECTION_MATRIX*vec4(ndc,1.);
	float z=-view.z/view.w;
	float defocus=max(abs(z-focus_m)-clear_m,0.)/max(.2,z);
	float lod=clamp(aperture*sqrt(defocus),.0,3.46);
	vec3 c=textureLod(captured,SCREEN_UV,lod).rgb;
	ALBEDO=c;
	ALPHA=smoothstep(.0,.68,lod)*.93;
}
