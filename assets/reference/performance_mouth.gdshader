shader_type spatial;
render_mode cull_disabled, diffuse_burley, specular_schlick_ggx;
uniform int part = 0;
uniform vec3 profile = vec3(20., .0178, 1.);
uniform vec3 top_color = vec3(.63,.32,.28);
uniform vec3 bottom_color = vec3(.77,.45,.38);
uniform vec4 expression = vec4(0.);
uniform float corners = 0.;
varying vec2 local;
varying vec3 skin_normal;

float sq(float x) { return x*x; }
vec3 sculpt(vec2 st) {
	float u=st.x, v=st.y;
	float a=expression.x, press=expression.z;
	float roundness=max(0.,-expression.y)*sqrt(a);
	float stretch=max(0.,expression.y)*sqrt(a);
	float width=profile.x*(1.+.12*stretch-.35*roundness-.066*press+.092*corners);
	float x=u*width;
	float s=max(.0,1.-u*u);
	float f=pow(s,.74);
	float bow=exp(-sq((abs(u)-.275)*5.6));
	float centre=exp(-sq(u*5.3));
	float arch=(5.2*corners-.69*press-.36+1.25*expression.w*u)*u*u;
	float cupid=.19*bow-.14*centre-.19*exp(-sq((abs(u)-.68)*6.));
	float seam=arch+cupid*f;
	float mature=smoothstep(21.,25.,profile.x);
	float show=1.-.48*mature;
	float opening=(10.1+2.6*roundness-1.25*stretch)*a*pow(s,1.70+.84*roundness);
	float upper=seam+.30*opening+.16*f;
	float lower=seam-.70*opening-.14*f;
	float spread=(1.-.24*press+.1*roundness-.13*stretch)*profile.z;
	float y=mix(lower-.41*f,upper+.39*f,v);
	float z=.72+.61*f;
	float lift=roundness*2.6;
	if (part==1) {
		float bite=clamp(0.46+.19*corners+.18*stretch-.31*roundness,.14,.72);
		float exposed=min(a*(10.1+2.6*roundness-1.25*stretch)*bite,3.9+.42*stretch);
		float notch=pow(abs(cos(3.14159265*x/7.1)),16.)*.25;
		float edge=min(upper+.26*f,max(lower+.20*f, .30*a*10.1-exposed+notch+u*u*(.94+corners*3.1)));
		y=mix(edge,upper+.32*f,v);
		z+=.67*f;
	} else if (part==2) {
		float tongue=min(.31*opening,2.85*f)*(1.-.36*roundness);
		y=lower-.3*f+tongue*v;
		z+=.34*f;
	} else if (part==3) {
		float outer=arch + (5.54+show*(.8*bow-.28*centre))*pow(s,.88)*spread+.235*opening;
		y=mix(upper,outer,v);
		z=mix(.34,2.21+lift,1.-v)+f*2.03*sin(3.14159265*v);
	} else if (part==4) {
		float outer=arch - (6.75-.7*mature)*pow(s,.90)*spread-.615*opening;
		y=mix(lower,outer,v);
		z=mix(.12,2.10+lift,1.-v)+f*2.36*sin(3.14159265*v);
	}
	// Fade the commissures into the cheeks without transparent sorting.
	z-=(part<3 ? 2.7 : 1.6)*smoothstep(.76,1.,abs(u));
	return vec3(x,y,z-profile.y*x*x-.003*y*y);
}

void vertex() {
	vec2 st=vec2(UV.x*2.-1.,UV.y);
	vec3 p=sculpt(st);
	vec3 dx=sculpt(st+vec2(.002,0.))-sculpt(st-vec2(.002,0.));
	vec3 dy=sculpt(st+vec2(0.,.006))-sculpt(st-vec2(0.,.006));
	vec3 n=cross(dx,dy);
	if(part==4) {n=-n;}
	NORMAL=normalize(n+vec3(0.,0.,.000001));
	VERTEX=p*.001;
	local=vec2(st.x,p.x);
	skin_normal=normalize(MODELVIEW_NORMAL_MATRIX*vec3(2.*profile.y*p.x,.006*p.y,1.));
}
void fragment() {
	float u=local.x, x=local.y, v=UV.y;
	float edge=1.-smoothstep(.50,.99,abs(u));
	float a=expression.x;
	vec3 tone=mix(vec3(.145,.050,.041),vec3(.34,.116,.10),edge*(1.-v)*a);
	ROUGHNESS=.84;
	SPECULAR=.05;
	if (part==1) {
		float line=pow(abs(cos(3.14159265*x/7.1)),16.);
		float light=mix(.18,.94,smoothstep(.025,.48,a))*pow(1.-smoothstep(.38,.82,abs(u)),.75);
		vec3 enamel=vec3(.89,.81,.74)*(1.-.095*line-.26*v);
		tone=mix(tone,enamel,light);
	} else if (part==2) {
		tone=mix(tone,vec3(.63,.27,.226),edge*(1.-.34*v)*smoothstep(.09,.49,a));
	} else if (part>=3) {
		float grooves=.009*sin(x*6.5+sin(v*2.33+x))+.011*cos(x*3.56+v*1.38);
		float damp=smoothstep(.10,.47,v);
		float roll=sin(v*3.14159265);
		vec3 outer=mix(top_color,bottom_color,.68)*vec3(1.045,1.20,1.14);
		tone=part==3 ? top_color : bottom_color;
		tone=mix(tone,outer,.62*smoothstep(.62,1.,v));
		tone*=1.+grooves*roll+.085*roll;
		tone*=.86+.14*smoothstep(.0,.31,v);
		tone*=.80+.2*edge;
		float moisture=exp(-sq((v-.42)*6.7))*(.69+.28*sin(2.53*x)+.11*cos(5.02*x));
		if (part==4) {
			tone+=vec3(.126,.102,.086)*(1.-.79*smoothstep(21.,25.,profile.x))*moisture*exp(-sq((u+.08)*2.35));
			tone*=1.-.105*smoothstep(.57,1.,v);
		} else {
			tone+=vec3(.033,.027,.019)*exp(-sq((v-.82)*7.))*edge;
		}
		NORMAL=normalize(mix(NORMAL,skin_normal,.58+.30*(1.-edge)));
		ROUGHNESS=mix(.45,.67,damp);
		SPECULAR=.105;
	} else {
		tone*=.93+.07*edge;
	}
#ifdef LIP_EDGE
	ALPHA=(1.-smoothstep(.50,1.,v))*(1.-smoothstep(.75,1.,abs(u)));
#endif
	ALBEDO=OUTPUT_IS_SRGB ? tone : pow(tone,vec3(2.2));
}
