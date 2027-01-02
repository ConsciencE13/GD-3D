// Composed in linear light on the native skinned surface, beneath scene grading.
vec3 expression_eyes(vec3 base_color,vec2 uv) {
    vec2 atlas_px=vec2(textureSize(atlas,0));
    vec2 f=uv*atlas_px-ex_eyes.xy;
    // Separate lashes of studio_makeup.py (LASH_SPOT): this layer paints the closing lid, the lashes stay open.
    vec2 spot=abs(f-vec2(-469.5,432.));
    if(spot.x<6. && spot.y<2. && (f.x<-469.5 ? ex_look.z : ex_look.w)>.3) {discard;}
    float side=sign(f.x);
    float x=(abs(f.x)-ex_eyes.z)/ex_eyes.w;
    float h=ex_shape.x;
    float y=(f.y+ex_shape.y*x)/h;
    if(abs(x)>2.0 || f.y < -ex_shape.z*1.85 || f.y>ex_shape.z*2.40) {return base_color;}
    float side_brow=ex_brows.x+side*ex_brows.z+x*ex_brows.y;
    float brow=ex_bell(vec2(x*.73,(f.y+ex_shape.z)/(.58*ex_shape.z)));
    float brow_shift=side_brow*brow*ex_shape.z*.30;
    float cheek=ex_bell(vec2(x*.82,(f.y-.95*ex_shape.z)/(.64*ex_shape.z)))*ex_cheeks.x;
    vec3 c=sample_linear(uv+vec2(0.,brow_shift+cheek*h*.13)/atlas_px)*vertex_color;
    c*=vec3(1.+.048*cheek,1.-.045*cheek,1.-.037*cheek);
    if (abs(x)>1.37 || y < -1.83 || y>1.92) {return c;}
    float n=clamp(ex_brows.w+side*ex_brows.z*.15+.21*max(ex_look.y,0.)+.11,-.24,.78);
    float blink=side<0. ? ex_look.z : ex_look.w;
    float almond=pow(max(.0,1.-x*x),.82);
    float seam=.17+.35*almond;
    float top=mix(.10-almond*(1.10-.89*n)+.19*ex_look.y*almond,seam,blink);
    float bottom=mix(.10+almond*(.80-.29*n-.25*ex_cheeks.x),seam,blink);
    float aa=clamp(fwidth(y)*.64,.047,.36);
    float w=1.-smoothstep(.85,1.03,abs(x));
    float opening=w*smoothstep(top-aa,top+aa,y)*(1.-smoothstep(bottom-aa,bottom+aa,y))*(1.-smoothstep(.79,1.,blink));
    // Hide all original sclera and iris under mobile lids. Sample skin below each eye.
    vec2 src=vec2(f.x,1.56*h+.21*ex_shape.z);
    vec3 skin=sample_linear((src+ex_eyes.xy)/atlas_px)*vertex_color;
    float lid=(1.-smoothstep(.94,1.30,abs(x)))*smoothstep(-1.76,-1.02,y)*(1.-smoothstep(1.02,1.79,y));
    vec3 eyelid=skin*mix(vec3(.51,.395,.375),vec3(.92,.81,.75),smoothstep(-1.34,.40,y));
    float fold=exp(-pow(abs((y-top+.39)/(.115+aa)),2.))*almond;
    eyelid*=1.-.32*fold;
    c=mix(c,eyelid,lid);
    // One warm catchlight and a smaller reflected rim. The eyelids occlude both.
    vec2 iris=vec2((x*side-ex_look.x*.47+.030*side)/(ex_shape.w*1.08),(y+.088-ex_look.y*.49)/1.18);
    float r=length(iris);
    vec3 sclera=vec3(.48,.408,.356)*(.49+.51*almond)*(.54+.46*smoothstep(top,top+.96,y));
    float spoke=atan(iris.y,iris.x+.00001);
    float detail=.063*sin(31.*spoke+5.*r)+.051*sin(53.*spoke-4.*r);
    vec3 pigment=ex_iris*(.65+.72*smoothstep(-.75,.55,iris.y)+detail);
    pigment=mix(pigment,vec3(.016,.006,.003),smoothstep(.79,.97,r));
    pigment=mix(vec3(.004,.002,.001),pigment,smoothstep(.39,.49,r));
    float bright=1.-smoothstep(.063,.156,length(iris-vec2(-.27,-.21)));
    float dim=1.-smoothstep(.008,.100,length(iris-vec2(.27,.23)));
    pigment+=vec3(1.,.89,.78)*(.81*bright+.23*dim);
    vec3 globe=mix(sclera,pigment,1.-smoothstep(.91,1.05,r));
    c=mix(c,globe,opening);
    float lash=exp(-pow(abs((y-top)/(.145+aa*.63)),2.))*w;
    float rim=exp(-pow(abs((y-bottom)/(.072+aa*.5)),2.))*w*(1.-blink);
    return mix(c*(1.-.24*rim),vec3(.018,.007,.005),lash*.94);
}
