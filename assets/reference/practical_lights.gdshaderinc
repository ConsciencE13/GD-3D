// Analytic light cards for the Godot Compatibility renderer.
// World-space directions (Y up) keep reflections stable across camera cuts.
float gd_bar(vec3 ray, vec3 axis, vec3 stretch, float radius, float softness) {
	vec3 nd = normalize(ray) - normalize(axis);
	float d = length(nd * stretch);
	return 1.0 - smoothstep(radius, radius + max(softness, .001), d);
}
vec3 gd_practicals(vec3 ray, float blur, vec3 warm, vec3 cool) {
	vec3 r=normalize(ray);
	float l=gd_bar(r,vec3(-.42,.73,.57),vec3(.27,1.,.6),.045,.034+blur);
	float c=gd_bar(r,vec3(.68,.34,-.61),vec3(.9,.30,.82),.083,.033+blur);
	float window=gd_bar(r,vec3(-.79,.15,-.65),vec3(.94,.36,.92),.094,.082+blur);
	float hood=gd_bar(r,vec3(-.35,.20,.9),vec3(.35,1.,.24),.016,.022+blur);
	float led=gd_bar(r,vec3(.35,.57,.74),vec3(1.,.42,.73),.015,.038+blur);
	return warm*(.77*l+.35*hood)+cool*(.86*c+.63*window+.4*led);
}
