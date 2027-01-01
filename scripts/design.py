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

# Слова о человеке решают пол раньше прилагательных: «девушка в мужской рубашке» остаётся девушкой.
WOMAN = (r"\b(женщин|девуш|девчон|девоч|героин|сигнальщиц|спортсменк|старуш|старух|бабуш|бабк|тет[яеию]\b|тетк|"
         r"мам[аыуе]|мать\b|сестр|дочь|дочк|невест|леди\b|блондинк|брюнетк|шатенк|"
         r"female|woman|women|girl|lady|grandma|grandmother|mother|sister|daughter)")
MAN = (r"\b(мужчин|парен|парн[юяе]|паренек|механик|бородач|мужик|мальчик|мальчиш|мальчуган|юнош|пацан|старик|"
       r"старич|дед\b|деда\b|деду\b|дедом|дедушк|дядя\b|дядю\b|дяд[ьи]|отец\b|отца\b|пап[аыу]\b|сын\b|сына\b|брат\b|брата\b|"
       r"жених|муж\b|мужа\b|кач[ко]|кочк|культурист|атлет\b|блондин\b|брюнет\b|шатен\b|"
       r"man\b|men\b|male\b|boy|guy\b|gentleman|grandpa|grandfather|father|brother|bodybuilder)")


def figure_for(description, fallback="woman"):
    """Turn ordinary figure descriptions into an explicit editable recipe field."""
    text=description.casefold().replace("ё","е")
    if re.search(WOMAN,text):
        female=True
    elif re.search(MAN,text):
        female=False
    elif re.search(r"\bженск",text):
        female=True
    elif re.search(r"\bмужск|бород|\bbeard|\bусы\b|\bусами\b",text):
        female=False
    else:
        female=fallback.startswith("woman")
    if re.search(r"\b(полн(ый|ая|ого|ой|ее|оват|отел|еньк)|толст(ый|ая|ого|ой)|тучн|пышн|plus.?size|heavyset|stocky|plump)",text):
        return "woman_full" if female else "man_full"
    if re.search(r"\b(плечист|широкоплеч|широк\w* плеч|broad)",text):
        return "woman_athletic" if female else "man_broad"
    if re.search(r"\b(кач[ко]|кочк|мускулист|накачан|атлет|спортивн|спортсмен|культурист|бодибилд|силовик|athletic|muscular|bodybuilder)",text):
        return "woman_athletic" if female else "man_muscular"
    if female and re.search(r"\b(худ(ой|ая|ую|ые|еньк|ощав|ышк)|хрупк|стройн|тонкокост|slim|petite|lean\b)",text):
        return "woman_slim"
    return "woman" if female else "man"


# Русское прилагательное целиком: основа и окончание. «сер» не совпадает с «сердитый», «син» с «синтетика».
ENDING = r"(?:еньк|оват|ован)?(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его|ому|ему|ым|им|ыми|ими|ом|ем|ую|юю|ых|их|ей|ою|ею)"
BLACK = "#20212b"
# основа: (цвет, русский шаблон, английский шаблон)
COLOURS = {
    "оранжев": ("#ff641f", "оранжев" + ENDING, "orange"),
    "красн": ("#d23434", "красн" + ENDING, "red"),
    "бордов": ("#832c42", "бордов" + ENDING, "burgundy"),
    "син": ("#2e568e", "син" + ENDING, "blue"),
    "голуб": ("#6cbedb", "голуб" + ENDING, "sky"),
    "зелен": ("#478050", "зелен" + ENDING, "green"),
    "желт": ("#f7c243", "желт" + ENDING, "yellow"),
    "бирюз": ("#22888c", "бирюзов" + ENDING, "teal|turquoise"),
    "розов": ("#d4648a", "розов" + ENDING, "pink"),
    "черн": (BLACK, "черн" + ENDING, "black"),
    "темн": ("#203842", "темн" + ENDING, "dark"),
    "бел": ("#fff6e3", "бел" + ENDING, "white"),
    "сер": ("#92969b", "сер" + ENDING, "grey|gray"),
    "рыж": ("#bc5424", "(?:рыж|медн)" + ENDING + "|меди", "ginger|copper"),
    "каштан": ("#5c3027", r"каштан\w*|(?:коричнев|кар)" + ENDING, "brown|chestnut"),
    "светл": ("#ebcb93", "светл" + ENDING + "|русы(?:й|е|х|ми)|русая|русую", "blonde?|light|fair"),
    "сед": ("#d2d3d0", "(?:сед|пепельн)" + ENDING, "silver"),
    "фиолетов": ("#65469b", "фиолетов" + ENDING, "purple|violet"),
    "смугл": ("#b57a52", "смугл" + ENDING, "tan|tanned|olive"),
    "бледн": ("#f3d5c0", "бледн" + ENDING, "pale"),
}
# Кожа человека не красится краской: «чёрная кожа» это тёмный тон кожи.
SKIN = {"черн": "#5a3a29", "темн": "#8d5a3a", "каштан": "#8a5636", "смугл": "#b57a52", "бел": "#f0c8a6",
        "светл": "#f0c8a6", "бледн": "#f3d5c0"}

NOUNS = (      # ключ палитры, слово целиком
    ("coat", r"(?:куртк|курточ|рубаш|футболк|свитер|джемпер|толстовк)\w*|худи|топ(?:а|у|ом|е|ик\w*)?|"
             r"jackets?|(?:t-)?shirts?|sweaters?|sweatshirt|hoodie|top"),
    ("eyes", r"глаз(?:а|у|ом|ами|ах|ам|ки|ками)?|eyes?"),
    ("hair", r"волос(?:ы|а|ом|ами|ах|ам)?|локон\w*|каре|ирокез\w{0,3}|ежик\w{0,3}|пуч(?:ок|ка|ком|ке)|"
             r"кос(?:а|ы|у|ой|ами)|hair|bob|mohawk|bun"),
    ("pants", r"брюк(?:и|ах|ам|ами)?|штан\w*|шорт(?:ы|ов|ам|ами|ах|ик\w*)?|джинс(?:ы|ов|ам|ами|ах)?|"
              r"pants|shorts|trousers|jeans"),
    ("boots", r"сапог(?:и|а|у|ом|ами|ах|ам)?|сапож\w+|ботин\w+|boots?"),
    ("skin", r"кож(?:а|и|е|у|ей|ею)|skin"),
    ("accent", r"полос(?:а|ы|у|ой|ами|ах|ка|ки|ку|ками)?|stripes?"),
    ("trim", r"шарф\w{0,3}|плат(?:ок|к(?:а|и|е|у|ом|ами))|платоч\w+|scarf"),
    ("beard", r"бород\w{0,3}|beard"),
)
PLURAL_NOUN = r"глаза|глазами|глазах|глазки|волосы|волосами|волосах|локоны|косы|брюки|брюками|штаны|штанами|шорты|джинсы|сапоги|ботинки|полосы|полоски"
PLURAL_ADJECTIVE = r".*(?:ые|ие|ыми|ими|ых|их)"
SINGULAR_ADJECTIVE = r".*(?:ый|ий|ой|ая|яя|ое|ее|ого|его|ому|ему|ую|юю|ей)"
ADJECTIVE = r"[а-я-]+(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его|ому|ему|ым|им|ыми|ими|ом|ем|ую|юю|ых|их|ей|ою|ею)"
THROUGH = r"очень|цвет(?:а|ом)?|оттенок|оттенка|у|нее|него|are|is"   # не разрывает связь слова и цвета
BARRIER = r"и|а|с|со|в|во|на|из|под|над|к|у|но|или|and|with|in|on|of|the|a|an|from|has|wearing|whose"


def colour_of(word):
    word = word.split("-")[-1]      # «тёмно-синяя», «серо-голубые»
    for stem, (_, russian, english) in COLOURS.items():
        if re.fullmatch(russian + "|" + english, word):
            return stem
    return None


def noun_of(word):
    return next((key for key, pattern in NOUNS if re.fullmatch(pattern, word)), None)


def agrees(adjective, noun):
    """Число русского прилагательного не противоречит существительному."""
    if re.fullmatch(PLURAL_NOUN, noun):
        return not re.fullmatch(SINGULAR_ADJECTIVE, adjective)
    return not (re.match("[а-я]", noun) and re.fullmatch(PLURAL_ADJECTIVE, adjective))


def colours(text):
    """Цвета палитры по словам: цвет относится к своему слову, а не к соседнему."""
    text = re.sub(r"(\w+)-(?:(hair|eye)e?d|(skin)ned)\b", r"\1 \2\3", text)
    words = re.findall(r"[a-zа-я]+(?:-[a-zа-я]+)*|[^\sa-zа-я-]", text)
    used, found = set(), []

    def before(i):
        """Цвет слева: через другие прилагательные, но не через союз, знак или чужое слово."""
        j, skipped = i-1, 0
        while j >= 0 and skipped <= 3:
            word = words[j]
            if j not in used and colour_of(word):
                return j
            english = re.fullmatch("[a-z-]+", word) and not noun_of(word)
            if not (re.fullmatch(ADJECTIVE + "|" + THROUGH, word) or english) or re.fullmatch(BARRIER, word):
                return None
            j, skipped = j-1, skipped+1
        return None

    def after(i):
        """Цвет справа: «кожа тёмная», «глаза карего цвета»."""
        j, named = i+1, False
        while j < len(words) and j <= i+4:
            word = words[j]
            if re.fullmatch(r"цвет(?:а|ом)?", word):
                named = True
            if j not in used and colour_of(word):
                k = j+1
                while k < len(words) and re.fullmatch(ADJECTIVE, words[k]):
                    k += 1
                if k < len(words) and re.fullmatch(r"цвет(?:а|ом)?", words[k]):
                    return j
                if k < len(words) and noun_of(words[k]) and agrees(word, words[k]):
                    return None             # цвет принадлежит следующему слову
                return j if named or agrees(word, words[i]) else None
            if not re.fullmatch(ADJECTIVE + "|" + THROUGH, word):
                return None
            j += 1
        return None

    for i, word in enumerate(words):
        key = noun_of(word)
        if not key:
            continue
        j = before(i)
        if key == "skin":
            # «куртка из чёрной кожи»: это материал, цвет получает вещь перед «из».
            start = (j if j is not None else i)-1
            if start >= 0 and words[start] == "из":
                key = next((noun_of(w) for w in reversed(words[:start]) if noun_of(w) not in (None, "skin")), None)
                if not key:
                    continue
        if j is None:
            j = after(i)
        if j is None:
            continue
        used.add(j)
        found.append((key, colour_of(words[j]), word))

    picked = {}
    # Куртка поверх футболки, волосы важнее бороды: они и задают цвет.
    for key, stem, noun in sorted(found, key=lambda f: 0 if re.match("курт|курточ|jacket", f[2]) else 2 if f[0] == "beard" else 1):
        key = "hair" if key == "beard" else key
        picked.setdefault(key, SKIN.get(stem, COLOURS[stem][0]) if key == "skin" else COLOURS[stem][0])

    # Слова, в которых цвет и вещь слиты.
    compounds = (("eyes", r"\b(сер|голуб|зелен|кар|син)[а-я]?[ое]глаз"),
                 ("hair", r"\b(рыж|темн|светл|черн|бел|рус|сед)[ое]?(?:волос|влас)"),
                 ("skin", r"\b(черн|темн|бел|светл|смугл)[ое]?кож(?!ан)"))
    stems = dict(кар="каштан", рус="светл")
    for key, pattern in compounds:
        match = re.search(pattern, text)
        if match:
            stem = stems.get(match[1], match[1])
            picked.setdefault(key, SKIN.get(stem, COLOURS[stem][0]) if key == "skin" else COLOURS[stem][0])
    for pattern, stem in ((r"\bблондин|\bblonde\b", "светл"), (r"\bбрюнет|\bbrunette\b", "черн"),
                          (r"\bшатен", "каштан"), (r"\bredhead|\bрыжая\b|\bрыжий\b(?!\s+\w*(?:куртк|рубаш))", "рыж")):
        if re.search(pattern, text):
            picked.setdefault("hair", COLOURS[stem][0])
    return picked


def interpret(spec, brief, fresh=False, figure=None):
    """Deterministic starting point. The saved numbers remain the authority on replay."""
    text = brief.lower().replace("ё","е")
    spec["brief"] = brief
    body, face, clothes, palette = (spec[k] for k in ("body","face","clothes","palette"))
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
        palette.update(eyes="#614229",hair="#47291b",skin="#d39368")
        clothes.update(cargo=False, scarf=False, stripes=False)
        palette["coat"] = ("#3c8688","#cd4430","#518551","#325e93","#993e60","#d6963e")[seed[7]%6]
    height = re.search(r"\b(\d{3})\s*(?:см|cm)\b", text)
    # «с высоким хвостом», «в высоких сапогах» говорят не о росте.
    tall = (r"\b(?:высок\w*|tall)\b(?!\s+(?:[а-яa-z]+\s+)?(?:хвост|сапог|ботфорт|ботин|ворот|пучок|пучк|талии|талией|"
            r"каблук|лоб|boots|collar|ponytail|bun|heels|waist|socks))")
    if height:
        spec["cm"] = int(height.group(1))
    elif re.search(tall, text):
        spec["cm"] = 190
    elif re.search(r"невысок|низкого роста|short stature", text):
        spec["cm"] = 158
    if re.search(r"худощав|стройн|slim|lean\b", text):
        body.update(chest=.97, waist=.95, depth=.97, arms=.96)
    elif re.search(r"крепк|мускулист|широкоплеч|stocky|broad|muscular", text):
        body.update(chest=1.025,waist=1.01,depth=1.015,arms=1.025)
    short = r"(?:коротк\w*\s+(?:[а-я]+(?:ые|ие|ыми|ими|ых|их)\s+){0,2}волос|short\s+(?:\w+\s+){0,2}hair"
    for pattern, style in [(r"\bкаре\b|\bbob\b","bob"),(r"\bпуч(?:ок|к[аеиу]|ком)\b|hair bun|\bbun\b","bun"),
                           (short+r"|\bежик|\bcrop\b(?![\s-]+(?:top|jacket|shirt|sweater|hoodie|tee|pants))|"
                            r"cropped\s+(?:hair|cut)|crew ?cut|buzz ?cut)","crop"),
                           (r"ирокез|mohawk|\bcrest\b","crest"),(r"\bлыс(?:ый|ая|ого|ой|ую|ым|ина)|\bbald","bald")]:
        if re.search(pattern,text):
            face["hair"] = style
    smile = re.search(r"\b(без |no |without |не )?(?:\w+\s+)?(улыб|smil)",text)
    if smile:
        face["smile"] = .04 if smile[1] else .86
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
    elif re.search(r"брюк|джинс(?!ов)|штан|trousers|pants|jeans",text):
        clothes["pants"] = "long"
    if re.search("футбол|коротк\\w* рукав|short sleeve",text):
        clothes["sleeves"] = "short"
    elif re.search("длинн\\w* рукав|long sleeve",text):
        clothes["sleeves"] = "long"
    palette.update(colours(text))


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
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"design: {exc}") from None
