shader_type canvas_item;
render_mode unshaded;

uniform sampler2D frame_tex : hint_screen_texture, repeat_disable, filter_nearest;
uniform float intensity = 0.65;
uniform float dither = 0.4;
uniform float pixel = 1.0;

float bayer2(vec2 p) {
    vec2 q = mod(floor(p), 2.0);
    return 2.0 * q.x + 3.0 * q.y - 4.0 * q.x * q.y;
}
void fragment() {
    vec2 xy = floor(FRAGCOORD.xy / pixel);
    vec2 uv = (floor(SCREEN_UV / (SCREEN_PIXEL_SIZE * pixel)) + 0.5) * SCREEN_PIXEL_SIZE * pixel;
    vec3 c = textureLod(frame_tex, uv, 0.0).rgb;
    float luma = dot(c, vec3(0.2126,0.7152,0.0722));
    vec3 shadows = vec3(0.054, 0.054, 0.125);
    vec3 film = (c-.43)*1.095+.43 + shadows * pow(max(1.0-luma,0.0),3.0);
    film = mix(vec3(luma),film,1.055);
    vec2 p = SCREEN_UV - vec2(.5,.51);
    film *= 1.0 - smoothstep(0.09,0.48,dot(p,p))*0.28;
    c = mix(c,film,intensity);
    float b = (4.0*bayer2(xy) + bayer2(xy * 0.5) + 0.5)/16.0;
    vec3 quantized = floor(clamp(c,0.0,1.0)*31.0+b)/31.0;
    COLOR = vec4(mix(c,quantized,dither),1.0);
}
