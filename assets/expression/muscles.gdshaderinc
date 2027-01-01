// Face atlas coordinates in texels. State is local to a single actor instance.
uniform vec4 ex_eyes;
uniform vec4 ex_shape;
uniform vec3 ex_iris;
uniform vec4 ex_look;
uniform vec4 ex_brows;
uniform vec4 ex_cheeks;
uniform mat3 ex_head;
float ex_bell(vec2 p) { return exp(-dot(p,p)); }
vec3 expression_offset(vec2 uv) {
    vec2 px=uv*vec2(textureSize(atlas,0))-ex_eyes.xy;
    float s=sign(px.x);
    float d=ex_eyes.z;
    float h=ex_shape.z;
    vec2 p=vec2(abs(px.x)/d,px.y/h);
    if (p.x>2.4 || p.y < -2.2 || p.y>2.95) {return vec3(0.);}
    // Raise cheek pad and inner canthus. Keep deformers above the corner seam.
    float cheek=ex_bell((p-vec2(1.07,.96))/vec2(.65,.67))*ex_cheeks.x;
    float brow=ex_bell((p-vec2(1.,-.98))/vec2(.71,.54))*(ex_brows.x+s*ex_brows.z);
    float nose=ex_bell((p-vec2(.40,1.54))/vec2(.29,.44))*ex_cheeks.y;
    float lower=ex_bell((p-vec2(1.,.39))/vec2(.55,.31))*ex_brows.w;
    float corner=ex_bell((p-vec2(.80,2.36))/vec2(.43,.46))*ex_cheeks.z;
    float mask=(1.-smoothstep(2.44,2.92,p.y))*smoothstep(-2.20,-1.62,p.y)*(1.-smoothstep(1.91,2.38,p.x));
    vec3 movement=vec3(s*(.45*cheek+.68*nose+.84*corner),1.80*cheek+1.38*brow+.93*nose+.83*lower+1.36*corner,
                       1.6*cheek+.54*nose+.38*brow+.51*lower-.55*corner);
    return ex_head * movement * (.001*mask);
}
