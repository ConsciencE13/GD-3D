extends RefCounted
## One timeline per cut. Load a JSON produced by shotmap.py bake.
var data:Dictionary
var measured:Dictionary

func _init(file_path:String) -> void:
	data = JSON.parse_string(FileAccess.get_file_as_string(file_path))
	assert(int(data.version)==1 and data.pts.size()>0)
	measured={"size":data.size,"pts":data.pts,"source_sha256":data.source_sha256,"tracks":{}}

func frame_at(seconds:float) -> int:
	return clampi(data.pts.bsearch(seconds,false)-1,0,data.pts.size()-1)

func value(id:String,i:int) -> Variant:
	return data.tracks[id][i]

func target(camera:Camera3D,id:String,i:int,depth_m:float) -> Vector3:
	var xy:Array=value(id,i)
	return camera.project_position(Vector2(xy[0],xy[1])*_size(camera),depth_m)

# Screen anchors are fractions, so a preview with a smaller viewport measures the same values.
func _size(camera:Camera3D) -> Vector2:
	return camera.get_viewport().get_visible_rect().size

func observe(camera:Camera3D,id:String,i:int,point:Vector3) -> void:
	if not measured.tracks.has(id):
		var rows:Array=[]
		rows.resize(data.pts.size())
		measured.tracks[id]=rows
	if camera.is_position_behind(point):
		measured.tracks[id][i]=null
		return
	var p:=camera.unproject_position(point)/_size(camera)
	measured.tracks[id][i]=[p.x,p.y]

func save_report(file_path:String) -> Error:
	if FileAccess.file_exists(file_path):
		return ERR_ALREADY_EXISTS
	var file:=FileAccess.open(file_path,FileAccess.WRITE)
	if not file:
		return FileAccess.get_open_error()
	file.store_string(JSON.stringify(measured,"",false,true))
	file.flush()
	return file.get_error()

## Each listed frame is drawn exactly once. An empty list means the whole take.
func capture(viewport:SubViewport,sample:Callable,file_path:String,frames:Array=[],any_size:=false) -> Error:
	if FileAccess.file_exists(file_path):
		return ERR_ALREADY_EXISTS
	if not any_size and viewport.size!=Vector2i(data.size[0],data.size[1]):
		return ERR_INVALID_PARAMETER
	var file:=FileAccess.open(file_path,FileAccess.WRITE)
	if not file:
		return FileAccess.get_open_error()
	for i:int in (data.pts.size() if frames.is_empty() else frames):
		sample.call(i)
		await RenderingServer.frame_post_draw
		var img:=viewport.get_texture().get_image()
		if img==null or img.get_size()!=viewport.size:
			return ERR_CANT_ACQUIRE_RESOURCE
		img.convert(Image.FORMAT_RGB8)
		if not file.store_buffer(img.get_data()):
			return ERR_FILE_CANT_WRITE
	file.flush()
	return file.get_error()
