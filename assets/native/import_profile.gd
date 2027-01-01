extends SceneTree
## Import an HTML editor profile. This file can also run outside the project via --script.
const Profile := preload("res://native/profile.gd")
const FORMAT := "gd-3d-profile/1"
const FIELDS := ["format", "actor", "seed_sha256", "values"]


static func read_profile(path: String, actor: String) -> Dictionary:
	if not RegEx.create_from_string("^[a-z][a-z0-9_-]{0,55}$").search(actor):
		return {"error":"Неверный код персонажа"}
	if path.get_extension().to_lower() != "json":
		return {"error":"Выберите файл профиля JSON"}
	var file := FileAccess.open(path, FileAccess.READ)
	if not file or file.get_length() > 65536:
		return {"error":"Не удалось прочитать профиль"}
	var raw := file.get_as_text().trim_prefix("\uFEFF")
	file.close()
	var json := JSON.new()
	if json.parse(raw) != OK or not json.data is Dictionary:
		return {"error":"Ошибка в файле JSON"}
	var data: Dictionary = json.data
	if data.size() != FIELDS.size() or not data.has_all(FIELDS) or not data.format is String or data.format != FORMAT:
		return {"error":"Неверный формат профиля"}
	if not data.actor is String or data.actor != actor:
		return {"error":"Профиль другого персонажа"}
	if not data.values is Dictionary or data.values.size() != Profile.KEYS.size() or not data.values.has_all(Profile.KEYS):
		return {"error":"Проверьте все 12 параметров"}
	# Godot accepts repeated keys, trailing commas and float literals. All strings
	# in this schema are colon-free. Count fields and literal integers before converting.
	var integer := RegEx.create_from_string(r":\s*-?(?:0|[1-9][0-9]{0,2})(?=\s*[,}])")
	if raw.count(":") != FIELDS.size() + Profile.KEYS.size() or RegEx.create_from_string(r",\s*}").search(raw):
		return {"error":"Лишнее поле или запятая в JSON"}
	if integer.search_all(raw).size() != Profile.KEYS.size():
		return {"error":"Нужны целые числа от −100 до 100"}
	var values := {}
	for key in Profile.KEYS:
		var value: Variant = data.values[key]
		if not (value is float or value is int) or not is_finite(value) or value < -100 or value > 100 or value != int(value):
			return {"error":"Нужны целые числа от −100 до 100"}
		values[key] = int(value)
	var bank: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://cast.json"))
	if not bank is Dictionary or not bank.get(actor) is Dictionary:
		return {"error":"Персонаж не найден в проекте"}
	var record: Dictionary = bank[actor]
	if record.get("ref") != "native" or not record.get("source") is Dictionary:
		return {"error":"Нужна нативная модель GD-3D"}
	var digest := FileAccess.get_sha256("res://source/"+actor+"/base.gdseed")
	if not data.seed_sha256 is String or digest.length() != 64 or data.seed_sha256 != digest or record.source.get("base.gdseed") != digest:
		return {"error":"Профиль от другой версии модели"}
	return {"values":values}


static func save_checked(path: String, profile: Resource, expected_hash: String) -> String:
	var conflict := "Профиль изменён извне. Откройте заново."
	if expected_hash.is_empty() or FileAccess.get_sha256(path) != expected_hash:
		return conflict
	# The verified temporary file stays on the same volume as the destination.
	var tmp := path.get_base_dir().path_join(".profile-%d-%d.tres" % [OS.get_process_id(),Time.get_ticks_usec()])
	if FileAccess.file_exists(tmp):
		return "Временный файл уже занят"
	var error := ""
	if ResourceSaver.save(profile,tmp) != OK:
		error = "Не удалось записать профиль"
	else:
		var check := ResourceLoader.load(tmp,"Resource",ResourceLoader.CACHE_MODE_IGNORE)
		if not check or check.get_script() != Profile or check.values() != profile.values():
			error = "Не удалось проверить настройки"
		elif FileAccess.get_sha256(path) != expected_hash:
			error = conflict
		elif DirAccess.rename_absolute(ProjectSettings.globalize_path(tmp),ProjectSettings.globalize_path(path)) != OK:
			error = "Не удалось заменить профиль"
	if not error.is_empty() and FileAccess.file_exists(tmp):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(tmp))
	return error


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		return fail("Expected ACTOR PROFILE.json")
	var loaded := read_profile(args[1],args[0])
	if loaded.has("error"):
		return fail(loaded.error)
	var path := "res://cast/"+args[0]+"/profile.tres"
	var expected := FileAccess.get_sha256(path)
	var profile := Profile.new()
	for key in Profile.KEYS:
		profile.set(key,loaded.values[key])
	var error := save_checked(path,profile,expected)
	if not error.is_empty():
		return fail(error)
	print("IMPORT_OK ",JSON.stringify(profile.values()))
	quit(0)


func fail(message: String) -> void:
	printerr("IMPORT_ERROR ",message)
	quit(2)
