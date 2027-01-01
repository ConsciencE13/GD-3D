extends Node3D

# Placement and light live only in the editable scene. Camera and time live in the take.
const SITE := preload("res://environment.tscn")
var site: Node3D

func mount(_spec: Dictionary) -> void:
    site = SITE.instantiate()
    add_child(site)

func sample(t: float) -> void:
    if site.has_method("sample"):
        site.call("sample", t)
