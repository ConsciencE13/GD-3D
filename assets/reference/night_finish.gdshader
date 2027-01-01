shader_type canvas_item;
render_mode unshaded;
uniform sampler2D frame_tex : hint_screen_texture, filter_linear_mipmap;
uniform float film_frame = 0.;
uniform float amount : hint_range(0.,1.) = 1.;

float grain(vec2 p) {
	vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
	q+=dot(q,q.yzx+33.33);
	return fract((q.x+q.y)*q.z);
}
void fragment(){
	vec2 uv=SCREEN_UV;
	vec3 src=textureLod(frame_tex,uv,0.).rgb;
	vec2 v=(uv-.5)*vec2(.93,1.);
	float border=smoothstep(.055,.54,dot(v,v));
	vec3 c=mix(src,textureLod(frame_tex,uv,1.25).rgb,.09+.42*border);
	vec3 diffuse=textureLod(frame_tex,uv,3.45).rgb;
	vec3 wide=textureLod(frame_tex,uv,5.65).rgb;
	float y=dot(c,vec3(.24,.68,.08));
	vec3 glow=max(diffuse-.54,vec3(0.))*.12+max(wide-.43,vec3(0.))*.122;
	c+=glow*vec3(1.,.84,.78);
	c=mix(c,wide,.026);
	c=mix(vec3(y),c,.785);
	// Cooler low values, honey-coloured light, gradual highlight roll-off.
	c=(c-.31)*1.079+.31;
	c+=vec3(.013,.025,.050)*(1.-smoothstep(.02,.46,y));
	c+=vec3(.007,.002,-.004)*smoothstep(.30,.82,y);
	c*=1.-.33*border;
	c-=.43*max(c-.785,vec3(.0));
	float g=grain(floor(FRAGCOORD.xy)+vec2(film_frame,film_frame*13.))-.5;
	c+=g*.023*(.52+.67*y);
	COLOR=vec4(mix(src,clamp(c,.0,1.),amount),1.);
}
