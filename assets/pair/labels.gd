extends Control
var total := 1.0
var cards := []
var counts := []
var tick := 0.0
var face := SystemFont.new()
var bold := SystemFont.new()
const INK := Color("12233a")
const MUTED := Color("42576a")
const ICE := Color("88dfdd")
const BLUE := Color("195edf")

func _ready():
    mouse_filter = MOUSE_FILTER_IGNORE
    face.font_names = PackedStringArray(["Segoe UI","Noto Sans","Arial"])
    bold.font_names = face.font_names
    bold.font_weight = 700

func advance(t: float):
    tick = t
    queue_redraw()

func label(at:Vector2,s:String,font:Font,pt:int,tint:Color=INK,right:=false):
    var xx := at.x
    if right:
        xx -= font.get_string_size(s,HORIZONTAL_ALIGNMENT_LEFT,-1,pt).x
    draw_string(font,Vector2(xx,at.y),s,HORIZONTAL_ALIGNMENT_LEFT,-1,pt,tint)

func _draw():
    var scale_factor := size.y/900.0
    var w := size.x/scale_factor
    var half := w*.5
    draw_set_transform(Vector2.ZERO,0,Vector2.ONE*scale_factor)
    draw_rect(Rect2(0,0,w,72),Color("f4f7fa"))
    draw_rect(Rect2(0,72,w,1),Color("6880945f"))
    var p := Vector2(49,36)
    draw_colored_polygon([p,p+Vector2(-17,-9),p+Vector2(-17,9),p+Vector2(0,19)],BLUE)
    draw_colored_polygon([p,p+Vector2(17,-9),p+Vector2(17,9),p+Vector2(0,19)],Color("2498a4"))
    draw_colored_polygon([p,p+Vector2(17,-9),p+Vector2(0,-18),p+Vector2(-17,-9)],Color("6993f6"))
    label(Vector2(82,46),"GD-3D",bold,31)
    label(Vector2(211,45),"1.1",bold,26,BLUE)
    draw_rect(Rect2(278,23,2,27),Color("cad3dc"))
    label(Vector2(307,45),"Патрульный",bold,26)
    var shot = cards[0]
    for key in cards:
        if tick >= key[0]: shot=key
    label(Vector2(w-38,45),shot[1],bold,24,MUTED,true)
    draw_rect(Rect2(half-1,73,2,743),Color("eff5f7a0"))
    draw_rect(Rect2(0,815,w,85),INK)
    draw_rect(Rect2(half-1,832,2,47),Color("46617c"))
    for i in 2:
        var x := half*i
        label(Vector2(x+39,866),"0%d" % [i+1],bold,24,ICE)
        label(Vector2(x+94,866),"Открытое лицо" if i==0 else "Фуражка и очки",bold,28,Color.WHITE)
        var num := str(int(counts[i]))
        var units := num.left(-3)+" "+num.right(3)+" треугольников"
        label(Vector2(x+half-39,865),units,face,21,Color("b5c7dc"),true)
    draw_rect(Rect2(0,895,w,5),Color("223c54"))
    draw_rect(Rect2(0,895,w*tick/total,5),ICE)
