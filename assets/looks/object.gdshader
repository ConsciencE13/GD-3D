shader_type spatial;
render_mode fog_disabled;
// Set objects in the same style as the actors. Replaces opaque StandardMaterial3D, keeps its colour and texture.
#include "res://looks/surface.gdshaderinc"
uniform sampler2D tex : filter_nearest, repeat_enable;
uniform bool has_tex = false;
uniform bool vertex_tint = false;
uniform vec4 tint : source_color = vec4(1.0);
uniform vec3 glow : source_color = vec3(0.0);
uniform vec2 uv_scale = vec2(1.0);
uniform vec2 uv_offset = vec2(0.0);
varying vec3 place;
varying vec3 facing;

void vertex() {
    vec3 size = vec3(length(MODEL_MATRIX[0].xyz), length(MODEL_MATRIX[1].xyz), length(MODEL_MATRIX[2].xyz));
    place = VERTEX * size;
    facing = NORMAL;
}

void fragment() {
    vec3 base = tint.rgb;
    if (vertex_tint) {
        base *= COLOR.rgb;
    }
    if (has_tex) {
        vec2 uv = fract(UV * uv_scale + uv_offset);
        // The engine treats albedo as sRGB in Compatibility. Go back to sRGB after averaging in linear light.
        vec3 c = look_texels(tex, uv, max(look_cells.y, 1.0), true);
        base *= OUTPUT_IS_SRGB ? mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c)) : c;
    } else {
        base *= look_worn(place, facing);
    }
    vec3 n = look_facet_normal(normalize(NORMAL), VERTEX, VIEW);
    vec3 shown = clamp(base, 0.0, 1.0);
    EMISSION = glow + look_paint(shown, n, VIEW, INV_VIEW_MATRIX);
    ALBEDO = look_matte(shown, n, INV_VIEW_MATRIX);
    NORMAL = n;
    AO = 1.0 - look_painted;
}

void light() {
    DIFFUSE_LIGHT += look_lambert(NORMAL, LIGHT) * ATTENUATION * LIGHT_COLOR / PI;
    SPECULAR_LIGHT += look_gloss(NORMAL, LIGHT, VIEW) * ATTENUATION * LIGHT_COLOR;
}
