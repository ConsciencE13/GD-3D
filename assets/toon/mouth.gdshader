shader_type spatial;
render_mode cull_disabled;
// Полость: чем глубже, тем темнее. UV2.x = глубина 0..1.
uniform vec3 tint : source_color = vec3(0.45, 0.08, 0.10);
varying float deep;
void vertex() { deep = UV2.x; }
void fragment() {
    ALBEDO = tint*mix(0.75, 0.06, smoothstep(0.0, 0.7, deep));
    ROUGHNESS = 1.0;
    SPECULAR = 0.0;
}
void light() { DIFFUSE_LIGHT += LIGHT_COLOR*clamp(dot(NORMAL, LIGHT)*0.3+0.5, 0.0, 1.0)/PI; }
