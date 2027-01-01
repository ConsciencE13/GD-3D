shader_type spatial;
#ifdef GDPSX_SOURCE
render_mode cull_disabled, unshaded, fog_disabled;
#else
render_mode cull_disabled, diffuse_lambert, specular_disabled;
#endif

uniform sampler2D atlas : source_color, filter_linear, repeat_disable;
uniform sampler2D colors : filter_nearest, repeat_disable;
uniform bool use_float_colors = false;
uniform float roughness = 1.0;
uniform float speech = 0.0;
uniform float lip_shape = 0.0;
uniform mat3 head_basis;
uniform vec4 mouth;
uniform float native_scale = 0.0;
uniform float chin_y = 1.515;
uniform mat4 hair_head;
uniform bool follow_head = false;
varying vec4 region;

varying vec3 vertex_color;
varying vec3 lip;

void vertex() {
    vertex_color = COLOR.rgb;
    lip = vec3(0.0);
    region = vec4(0.0);
    if (use_float_colors) {
        ivec2 size = textureSize(colors, 0);
        ivec2 index = ivec2(VERTEX_ID % size.x, VERTEX_ID / size.x);
        vertex_color = texelFetch(colors, index, 0).rgb;
        ivec2 rest_index = index + ivec2(0, size.y / 2);
        if (native_scale>0.) {
            region = vec4(texelFetch(colors,rest_index,0).xyz/native_scale,texelFetch(colors,index,0).a);
            if (follow_head && abs(region.w-.5)<.01) {
                // Let the locks frame the cheeks in a turn. Follow the neck
                // lower down and keep the authored deformation at the ends.
                float follow = smoothstep(1.398,1.575,region.y)*(1.-smoothstep(1.585,1.621,region.y));
                vec3 target = (hair_head*vec4(region.xyz*native_scale,1.)).xyz;
                VERTEX=mix(VERTEX,target,follow);
            } else if (follow_head && region.w < .1 && region.y>1.44 && region.y<1.56) {
                // Distribute part of the head turn over the upper neck.
                // Weight data, rest poses and the stationary collar stay intact.
                float bend = .27*smoothstep(1.442,1.51,region.y)*(1.-smoothstep(1.51,1.56,region.y));
                vec3 pivot = vec3(0.,region.y,.003);
                vec3 offset = region.xyz-pivot;
                VERTEX += (mat3(hair_head)*offset-offset)*bend*native_scale;
            }
        }
#ifndef GDPSX_SOURCE
        // Compensate only the estimated baked arm lighting before adding
        // direct and indirect lighting. Same exposure in all channels.
        vertex_color *= texelFetch(colors, rest_index, 0).w;
#endif
        if (speech > 0.0) {
            vec3 bind = texelFetch(colors, rest_index, 0).xyz;
            vec3 d = bind * 1000.0 - vec3(0.0, mouth.xy);
            float x = d.x / mouth.z;
            float y = d.y - mouth.w * min(x * x, 1.0);
            float jaw = smoothstep(-54.0, -31.0, d.z) * (1.0 - smoothstep(0.55, 2.1, abs(x)));
            jaw *= smoothstep(-65.0, -44.0, y) * (1.0 - smoothstep(6.0, 18.0, y));
            float lower = 1.0 - smoothstep(-6.0, 3.0, y);
            vec3 shift = vec3(-0.06 * d.x, 1.1 - 13.0 * lower, -2.1 * lower);
            float corners = 1.0 - smoothstep(2.0, 19.0, abs(y));
            shift += corners * vec3(0.21 * d.x * lip_shape, 2.0 * abs(x) * max(0.0, lip_shape), 3.8 * max(0.0, -lip_shape));
            VERTEX += head_basis * shift * jaw * speech * 0.001;
            lip = vec3(x / (1.0 + 0.26 * lip_shape), y, jaw);
        }
    }
}

vec3 to_linear(vec3 c) {
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), c));
}

vec3 to_srgb(vec3 c) {
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

vec3 compatibility_output(vec3 encoded) {
    // Cancel Godot 4.6.3 Compatibility's cubic input and power-law output
    // transforms at neutral exposure. Otherwise levels 1..7 clip to black.
    vec3 target = pow((encoded + 0.055) / 1.055, vec3(2.4));
    vec3 v = max(encoded, vec3(0.04));
    for (int i = 0; i < 3; i++) {
        vec3 value = v * (v * (0.305306011 * v + 0.682171111) + 0.012522878);
        vec3 slope = v * (0.915918033 * v + 1.364342222) + 0.012522878;
        v += (target - value) / slope;
    }
    return v;
}

vec3 sample_linear(vec2 uv) {
    // Godot Compatibility samples and outputs sRGB. Interpolate in linear
    // light, clamping each texel to the atlas edge (glTF LINEAR + CLAMP).
    if (OUTPUT_IS_SRGB) {
        ivec2 end = textureSize(atlas, 0) - ivec2(1);
        vec2 p = clamp(uv * vec2(end + ivec2(1)) - 0.5, vec2(0.0), vec2(end));
        ivec2 a = ivec2(floor(p));
        ivec2 b = min(a + ivec2(1), end);
        vec2 f = fract(p);
        vec3 top = mix(to_linear(texelFetch(atlas, a, 0).rgb),
                       to_linear(texelFetch(atlas, ivec2(b.x, a.y), 0).rgb), f.x);
        vec3 bottom = mix(to_linear(texelFetch(atlas, ivec2(a.x, b.y), 0).rgb),
                          to_linear(texelFetch(atlas, b, 0).rgb), f.x);
        return mix(top, bottom, f.y);
    }
    return texture(atlas, uv).rgb;
}

void fragment() {
    vec3 base = sample_linear(UV) * vertex_color;
    if (native_scale>0.) {
        vec3 p = region.xyz;
        vec3 n = normalize(NORMAL);
        if (region.w > .9) {
            float under = (1.-smoothstep(chin_y+.007,chin_y+.04,p.y))*(1.-smoothstep(.065,.112,p.z));
            base *= 1.0-.13*under;
        } else if (region.w > .65) {
            float glint = pow(abs(dot(n,normalize(vec3(-.34,.4,.86)))),6.);
            base = mix(vec3(.28,.30,.36),vec3(1.,.98,.94),glint);
        } else if (region.w > .25) {
            float u = UV.x*2630.+p.y*6.+sin(p.y*7.+p.x*15.);
            float fibre = (.066*sin(u)+.049*cos(u*1.7)+.03*sin(u*3.2))*(1.-smoothstep(1.,3.,fwidth(u)));
            float shine = exp(-pow(abs(p.y-1.687+p.x*.25)*20.,2.));
            float shadow = (1.-smoothstep(.018,.092,p.z))*(1.-smoothstep(.060,.128,abs(p.x)))*smoothstep(-.09,-.018,p.z);
            base *= (1.03+fibre+.32*shine-.57*shadow)*mix(.68,1.13,abs(n.z));
        } else {
            float wrap = .71+.27*abs(n.z)+.19*n.y-.115*n.x;
            float neck = (1.-smoothstep(.028,.083,abs(p.x)))*smoothstep(1.396,1.456,p.y)*(1.-smoothstep(1.46,1.515,p.y));
            base *= mix(1.,wrap,smoothstep(1.386,1.432,p.y)+1.-smoothstep(.68,.76,p.y));
            base *= mix(vec3(1.),vec3(1.08,.98,.92),neck);
            float shift = follow_head ? hair_head[2].x : 0.;
            float throat = (1.-smoothstep(.046,.078,abs(p.x)))*smoothstep(1.412,1.47,p.y);
            float shadow = smoothstep(1.453,1.54,p.y+.34*p.x*shift);
            float hollow = exp(-pow(abs(p.x*44.),2.)-pow(abs((p.y-1.446)*76.),2.));
            base *= 1.-.38*shadow*throat-.19*hollow;
        }
    }
    if (speech > 0.0 && lip.z > 0.1 && abs(lip.x) < 1.1) {
        // The baked lip line moves with the jaw. Shade only its opening.
        float x2 = lip.x * lip.x;
        float h = (1.0 - x2) * 3.0 * speech;
        float y = lip.y + speech * 1.65;
        float aa = clamp(fwidth(y) * 0.5, 0.16, 1.1);
        float gap = (1.0 - smoothstep(h - aa, h + aa, abs(y))) * smoothstep(0.0, 0.12, speech);
        gap *= 1.0 - smoothstep(0.82, 1.0, abs(lip.x));
        float tongue = smoothstep(0.3, 2.2, -y) * (1.0 - x2);
        vec3 inside = mix(vec3(0.015, 0.003, 0.003), vec3(0.095, 0.012, 0.012), tongue);
        base = mix(base, inside, gap);
    }
    ALBEDO = OUTPUT_IS_SRGB ? compatibility_output(to_srgb(max(base, vec3(0.0)))) : base;
#ifndef GDPSX_SOURCE
    ROUGHNESS = roughness;
    SPECULAR = 0.0;
    if (dot(NORMAL, VIEW) < 0.0) {
        NORMAL = -NORMAL;
    }
#endif
}
