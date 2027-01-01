"""Build an original RIG-32 actor from a brief, an editable recipe or a verified prior ID."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from jsonschema import Draft202012Validator

import cast
import pair
from timeline import need

DEFAULT = cast.HOME / "recipes/design.json"
SCHEMA = cast.read(cast.HOME / "schemas/design.schema.json")


def validate_recipe(spec):
    json.dumps(spec, allow_nan=False)
    error = next(Draft202012Validator(SCHEMA).iter_errors(spec), None)
    if error:
        raise ValueError(f"design {error.json_path}: {error.message[:200]}")


def from_id(project, alias):
    cast.valid_id(alias)
    bank = cast.read(project/"cast.json")
    need(bank.get(alias, {}).get("ref") == "pair", "Choose an existing design ID")
    cast.verify(project, {}, [{"cast": alias}])
    folder = project/"pair"/alias
    need(cast.read(folder/"report.json").get("input_mode") == "design", "Expected a design recipe")
    raw = (folder/"marks.json").read_bytes()
    source = bank[alias]
    need(hashlib.sha256(raw).hexdigest() == source["marks_sha256"], "Source changed")
    recipe = json.loads(raw)
    validate_recipe(recipe)
    recipe["parent"] = dict(id=alias, sha256=source["sha256"], marks_sha256=source["marks_sha256"])
    return recipe


FIGURES = SCHEMA["properties"]["figure"]["enum"]


def figure_for(description, fallback="woman"):
    """Turn ordinary figure descriptions into an explicit editable recipe field."""
    text=description.casefold().replace("ё","е")
    if re.search(r"\b(женщин|женск|девуш|героин|сигнальщиц|спортсменк|female|woman|women|girl)",text):
        female=True
    elif re.search(r"\b(мужчин|мужск|парен|парня|механик|бородач|мужик|кач[ко]|кочк|культурист|атлет\b|man\b|male\b|guy\b|bodybuilder)", text):
        female=False
    else:
        female=fallback.startswith("woman")
    if re.search(r"\b(полн(ый|ая|ого|ой|ее|оват|отел|еньк)|толст(ый|ая|ого|ой)|тучн|пышн|plus.?size|heavyset|stocky|plump)",text):
        return "woman_full" if female else "man_full"
    if re.search(r"\b(плечист|широкоплеч|широк\w* плеч|broad)",text):
        return "woman_athletic" if female else "man_broad"
    if re.search(r"\b(кач[ко]|кочк|мускулист|накачан|атлет|спортивн|спортсмен|культурист|бодибилд|силовик|athletic|muscular|bodybuilder)",text):
        return "woman_athletic" if female else "man_muscular"
    if female and re.search(r"\b(худ|хрупк|стройн|тонкокост|slim|petite|lean\b)",text):
        return "woman_slim"
    return "woman" if female else "man"


def interpret(spec, brief, fresh=False, figure=None):
    """Deterministic starting point. The saved numbers remain the authority on replay."""
    text = brief.lower().replace("ё","е")
    spec["brief"] = brief
    body, face, clothes, colors = (spec[k] for k in ("body","face","clothes","palette"))
    if fresh or figure:
        spec["figure"]=figure or figure_for(text)
    if fresh:
        # Keep identities stable across reruns. Use the full brief only for
        # picking initial design choices, never reseed a revision.
        seed = hashlib.sha256(text.encode()).digest()
        for i,key in enumerate(("width","jaw","nose","eyes","spacing","brow")):
            face[key] = round((.0 if key=="brow" else 1.) + (seed[i]/255-.5)*(.9 if key=="brow" else .18), 3)
        female=spec["figure"].startswith("woman")
        spec["cm"]=170 if female else 180
        face.update(hair=("bob","bun")[seed[6]%2] if female else "crop",freckles=False,
                    smile=.24 if female else .04,beard=False)
        colors.update(eyes="#614229",hair="#47291b",skin="#d39368")
        clothes.update(cargo=False, scarf=False, stripes=False)
        colors["coat"] = ("#3c8688","#cd4430","#518551","#325e93","#993e60","#d6963e")[seed[7]%6]
    height = re.search(r"\b(\d{3})\s*(?:см|cm)\b", text)
    if height:
        spec["cm"] = int(height.group(1))
    elif re.search(r"\b(высок|tall)", text):
        spec["cm"] = 190
    elif re.search(r"невысок|низкого роста|short stature", text):
        spec["cm"] = 158
    if re.search(r"худощав|стройн|slim|lean\b", text):
        body.update(chest=.97, waist=.95, depth=.97, arms=.96)
    elif re.search(r"крепк|мускулист|широкоплеч|stocky|broad|muscular", text):
        body.update(chest=1.025,waist=1.01,depth=1.015,arms=1.025)
    for pattern, style in [(r"каре|\bbob\b","bob"),(r"пуч[ке]|hair bun","bun"),
                           (r"коротк\w* волос|ежик|crop|short hair","crop"),
                           (r"ирокез|mohawk|crest","crest"),(r"лыс|bald","bald")]:
        if re.search(pattern,text):
            face["hair"] = style
    if re.search(r"улыб|smil",text):
        face["smile"] = .86
    if re.search(r"хмур|сердит|frown",text):
        face.update(smile=-.68, brow=.83)
    for field, key, pattern in [(face,"freckles","веснуш|freckle"),(face,"beard","бород|beard"),
                                (clothes,"cargo","карго|cargo"),(clothes,"gloves","перчат|glove"),
                                (clothes,"scarf","шарф|плат[ко]|scarf"),
                                (clothes,"stripes","полос|stripe|светоотраж")]:
        match = re.search(r"\b(без |no |without )?(?:"+pattern+")", text)
        if match:
            field[key] = not bool(match[1])
    for pattern, style in [("рубаш|футбол|shirt","shirt"),("свитер|джемпер|sweater","sweater"),
                           ("куртк|куртке|курточ|jacket","jacket")]:
        if re.search(pattern,text):
            clothes["style"] = style
    if re.search("шорт|shorts",text):
        clothes["pants"] = "short"
    elif re.search("брюк|джинс|trousers|pants",text):
        clothes["pants"] = "long"
    if re.search("футбол|коротк\\w* рукав|short sleeve",text):
        clothes["sleeves"] = "short"
    elif re.search("длинн\\w* рукав|long sleeve",text):
        clothes["sleeves"] = "long"
    colors_by_word = {"оранжев|orange":"#ff641f","красн|red":"#d23434","бордов|burgundy":"#832c42",
                      "син|blue":"#2e568e","голуб|sky":"#6cbedb","зелен|green":"#478050",
                      "желт|yellow":"#f7c243","бирюз|teal":"#22888c","розов|pink":"#d4648a",
                      "черн|black":"#20212b","темн|dark":"#203842","бел|white":"#fff6e3",
                      "сер|grey|gray":"#92969b","рыж|ginger":"#bc5424","каштан|brown":"#5c3027",
                      "светл|blond":"#ebcb93","сед":"#d2d3d0","фиолетов|purple":"#65469b"}
    for key, noun in [("coat","куртк|курточ|рубаш|футбол|свитер|jacket|shirt|sweater"),
                      ("eyes","глаз|eye"),("hair","волос|каре|ирокез|hair|bob"),
                      ("pants","брюк|штан|шорт|pants|shorts|trousers"),
                      ("boots","сапог|ботин|boot"),("skin","кож|skin"),
                      ("accent","полос|stripe"),("trim","шарф|плат[ко]|scarf")]:
        for pattern, rgb in colors_by_word.items():
            if re.search(r"\b(?:"+pattern+r")\w*\s+(?:"+noun+")",text):
                colors[key] = rgb
                break


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("id")
    p.add_argument("--native", action="store_true", help="Create a new Godot atelier, with no GLB intermediate")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--recipe", type=Path)
    source.add_argument("--from-id", help="Start from an existing, verified design in this project")
    p.add_argument("--figure",choices=FIGURES,help="Set a body and portrait family")
    p.add_argument("--brief", help="Apply keyword hints to the initial recipe")
    p.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                   help="Override one control, e.g. face.hair=bun or clothes.cargo=false")
    p.add_argument("--add", action="store_true", help="Register a new ID and leave take.json untouched")
    args = p.parse_args(argv)
    if args.native and (args.add or args.from_id):
        p.error("Native builds use a new project. Use --recipe with source/ID/design.json.")
    project = args.project.resolve()
    need(args.recipe or args.from_id or args.brief or args.figure, "Pass --brief, --recipe, --figure or --from-id")
    need(not args.from_id or args.add, "--from-id requires --add and a new ID")
    spec = from_id(project,args.from_id) if args.from_id else cast.read(args.recipe or DEFAULT)
    validate_recipe(spec)
    if args.brief is not None:
        interpret(spec,args.brief,not (args.recipe or args.from_id),args.figure)
    elif args.figure:
        spec["figure"]=args.figure
        if not (args.recipe or args.from_id):
            spec["brief"]=args.figure
            male=args.figure.startswith("man")
            spec["cm"]=180 if male else 170
            spec["face"].update(hair="crop" if male else "bob",freckles=False,smile=.04 if male else .25)
            spec["clothes"].update(style="shirt",sleeves="short",cargo=False,scarf=False,stripes=False)
            spec["palette"].update(coat="#428f99",pants="#36445e",boots="#282330")
    for item in args.set:
        key, sep, value = item.partition("=")
        path = key.split(".")
        need(sep and value and len(path)<=2 and path[0] in ("cm","body","face","clothes","palette"),
             "Expected cm or section.field=value")
        section = spec if len(path)==1 else spec.get(path[0])
        name = path[-1]
        need(isinstance(section,dict) and name in section and not isinstance(section[name],dict),
             f"Unknown control: {key}")
        section[name] = value if isinstance(section[name],str) else json.loads(value)
    validate_recipe(spec)
    if args.native:
        from native import create
        return create(project,args.id,spec)
    result = pair.create(project,args.id,None,None,spec,add=args.add,design=True)
    result["recipe"] = str(project/"pair"/args.id/"marks.json")
    result["controls"] = spec
    return result


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"design: {exc}") from None
