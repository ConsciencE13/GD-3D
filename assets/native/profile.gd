@tool
extends Resource
## Signed percent of an authored shape. Zero is the unmodified design.
const BODY := ["chest", "waist", "hips", "depth", "arms"]
const FACE := ["width", "jaw", "nose", "eyes", "spacing", "smile", "brow"]
const KEYS := BODY + FACE

@export_group("Body")
@export_range(-100, 100, 1, "suffix:%") var chest: int = 0:
	set(value):
		chest = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var waist: int = 0:
	set(value):
		waist = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var hips: int = 0:
	set(value):
		hips = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var depth: int = 0:
	set(value):
		depth = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var arms: int = 0:
	set(value):
		arms = clampi(value, -100, 100)
		emit_changed()

@export_group("Face")
@export_range(-100, 100, 1, "suffix:%") var width: int = 0:
	set(value):
		width = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var jaw: int = 0:
	set(value):
		jaw = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var nose: int = 0:
	set(value):
		nose = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var eyes: int = 0:
	set(value):
		eyes = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var spacing: int = 0:
	set(value):
		spacing = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var smile: int = 0:
	set(value):
		smile = clampi(value, -100, 100)
		emit_changed()
@export_range(-100, 100, 1, "suffix:%") var brow: int = 0:
	set(value):
		brow = clampi(value, -100, 100)
		emit_changed()

func values() -> Dictionary:
	var result := {}
	for key in KEYS:
		result[key] = get(key)
	return result
