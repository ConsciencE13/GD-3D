extends Node2D

# A contact sheet from Godot framebuffer captures. No image generation or retouching.
var images = {}
var page := "body"
var sheet_width := 0
var px_height := 0
var ink = Color("efeae4")
var sand = Color("e6b58a")
var faint = Color("aba9b0")
var rule = Color("656069")
var font := ThemeDB.fallback_font

func label(s:String,x:float,y:float,size:int,color:Color,box := -1):
    draw_string(font,Vector2(x,y),s,HORIZONTAL_ALIGNMENT_CENTER if box>0 else HORIZONTAL_ALIGNMENT_LEFT,box,size,color)

func panel(key:String, x:int, y:int, w:int, h:int, caption:String):
    var t: Texture2D = images[key]
    var box = Rect2(x,y,w,h)
    var factor = float(t.get_height())/h
    var region = Rect2((t.get_width()-w*factor)*.5,0,w*factor,t.get_height())
    draw_texture_rect_region(t,box,region)
    if caption!="":
        label(caption,x,y+h+34,21,ink,w)

func _draw():
    var w=sheet_width
    var bg = images["bg"]
    draw_rect(Rect2(0,0,w,px_height),bg)
    label("GD  /  3D",42,53,26,sand)
    label("СИЛУЭТ     +     Т-ПОЗА" if page=="body" else "ПОРТРЕТ     +     ПОВОРОТ ГОЛОВЫ",230,53,24,ink)
    label("GODOT     /     RIG 32                 "+("01" if page=="body" else "02"),w-408,53,21,faint)
    draw_line(Vector2(42,81),Vector2(w-42,81),rule,1.5)
    draw_line(Vector2(42,81), Vector2(180,81),sand,3)
    if page=="body":
        var x=30
        for entry in [["front",890,"АНФАС     0°"],["quarter",732,"ТРИ ЧЕТВЕРТИ     38°"],["side",285,"ПРОФИЛЬ     90°"],["back",890,"СЗАДИ     180°"]]:
            panel(entry[0],x,90,entry[1],1020,entry[2])
            x+=entry[1]
        draw_line(Vector2(44,1061),Vector2(w-44,1061),Color(rule,.6),1)
    else:
        var i=0
        for entry in [["face","АНФАС"],["face_34","ПОВОРОТ ВЛЕВО"],["profile","ЛЕВЫЙ ПРОФИЛЬ"],["hair","ЗАТЫЛОК"],["face_r","ПОВОРОТ ВПРАВО"],["profile_r","ПРАВЫЙ ПРОФИЛЬ"]]:
            var x=39+(i%3)*714
            var y=108+int(i/3.0)*774
            panel(entry[0],x,y,696,694,entry[1])
            if (i%3)!=2:
                draw_line(Vector2(x+705,y),Vector2(x+705,y+694),rule,1.0)
            i+=1

func save_views(folder:String):
    for key in ["front","quarter","side","back","face","face_34","profile","face_r","profile_r","hair"]:
        var capture := Image.load_from_file(folder.path_join(key+".png"))
        if capture==null:
            return false
        images["bg"]=capture.get_pixel(2,2)
        capture.generate_mipmaps()
        images[key]=ImageTexture.create_from_image(capture)
    texture_filter=CanvasItem.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    for spec in [["body",2857,1188],["head",2202,1667]]:
        page=spec[0]
        sheet_width=spec[1]
        px_height=spec[2]
        var viewport := get_viewport()
        viewport.size=Vector2i(sheet_width,px_height)
        queue_redraw()
        await RenderingServer.frame_post_draw
        await RenderingServer.frame_post_draw
        var img=viewport.get_texture().get_image()
        if img.save_png(folder.path_join(page+".png")) != OK:
            return false
        img.resize(sheet_width/2,px_height/2,Image.INTERPOLATE_LANCZOS)
        img.save_png(folder.path_join(page+"-preview.png"))
    return true
