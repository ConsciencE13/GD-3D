"""Субтитры, плашки и надписи: JSON или SRT -> captions.json по абсолютному времени."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

from timeline import need, number

HOME=Path(__file__).resolve().parents[1]
LOOKS=HOME/"assets"/"looks"
MODES=("phrase","chunk","word")
ENTER=("none","pop","fade","blur")
HEX=re.compile(r"#[0-9a-fA-F]{6}\Z")
SAFE=dict(top=.08,bottom=.17,side=.06)
MIN_SHOW=.25   # короче этого фразу не успеть увидеть
MAX_CPS=22     # знаков в секунду; выше CLI предупреждает

def read(path):
    def bad(x):
        raise ValueError(f"{path}: {x} в JSON не допускается")
    return json.loads(Path(path).read_text("utf-8-sig"),parse_constant=bad)

def styles(extra=None):
    """Готовые стили плюс стили автора. `base` разворачивается, результат самодостаточен."""
    raw=read(LOOKS/"captions.json")
    for key,row in (extra or {}).items():
        need(isinstance(row,dict),f"Стиль {key}: нужен объект")
        raw[key]={**({} if "base" in row else {"base":key if key in raw else "phrase"}),**row} if key not in raw else {**raw[key],**row}
    out={}
    def solve(key,seen=()):
        need(key in raw,f"Нет стиля субтитров «{key}». Есть: {', '.join(sorted(raw))}")
        need(key not in seen,f"Стиль «{key}» ссылается сам на себя")
        row=dict(raw[key])
        base=solve(row.pop("base"),(*seen,key)) if "base" in row else {}
        return {**base,**row,"key":{**base.get("key",{}),**row.get("key",{})}}
    for key in raw:
        s=out[key]=solve(key)
        need(s["mode"] in MODES and s["enter"] in ENTER,f"Стиль {key}: mode {MODES}, enter {ENTER}")
        for name,low,high in (("size",.008,.2),("width",.2,1),("y",0,1),("line",.7,2.5),("outline",0,.03)):
            need(number(s.get(name,0)) and low<=s.get(name,0)<=high,f"Стиль {key}: {name} вне {low}..{high}")
        need(number(s["key"].get("scale",1)) and .5<=s["key"].get("scale",1)<=3,f"Стиль {key}: key.scale вне 0.5..3")
        for c in (s["color"],s.get("outline_color","#000000"),s["key"].get("color","#000000"),s["key"].get("box") or "#000000"):
            need(isinstance(c,str) and HEX.match(c),f"Стиль {key}: цвет вида #rrggbb, получено {c!r}")
    return out

def srt(text):
    """SRT или VTT. *слово* = выделенное, перевод строки сохраняется."""
    rows=[]
    stamp=r"(?:(\d+):)?(\d\d):(\d\d)[,.](\d{3})"
    for block in re.split(r"\n\s*\n",text.lstrip("\ufeff").replace("\r\n","\n").strip()):
        lines=block.split("\n")
        i=next((n for n,x in enumerate(lines) if "-->" in x),None)
        if i is None:
            need(block.startswith(("WEBVTT","NOTE","STYLE")),f"SRT: нет строки времени в блоке {block[:60]!r}")
            continue
        m=re.match(rf"\s*{stamp}\s*-->\s*{stamp}",lines[i])
        need(m,f"SRT: неверное время {lines[i]!r}")
        v=[int(x or 0) for x in m.groups()]
        a,b=(v[k]*3600+v[k+1]*60+v[k+2]+v[k+3]/1000 for k in (0,4))
        body=re.sub(r"<[^>]+>|\{\\[^}]*\}","","\n".join(lines[i+1:])).strip()
        if body:
            rows.append(dict(at=a,end=b,text=body))
    need(rows,"SRT: реплик нет")
    return rows

def split(text):
    """Слова с пометками: *слово* выделено, \\n начинает новую строку."""
    words,hot=[],False
    for n,line in enumerate(text.split("\n")):
        for i,token in enumerate(line.split()):
            opens,closes=token.startswith("*") and len(token)>1,bool(re.search(r"\*[^\w*]*\Z",token)) and len(token.strip("*"))>0
            hot=hot or opens
            clean=token.replace("*","")
            need(clean,f"Пустое выделение в {text!r}")
            w=dict(text=clean)
            if hot:
                w["key"]=True
            if n and not i:
                w["break"]=True
            words.append(w)
            if closes:
                hot=False
    need(not hot,f"Не закрыто выделение * в {text!r}")
    return words

def timed(row,where):
    """Слова реплики со временем. Второе значение: пришлось ли делить время по длине слов."""
    a,b=row.get("at",row.get("in")),row.get("end",row.get("out"))
    if row.get("words"):
        words=[dict(w) for w in row["words"]]
        need(all(isinstance(w,dict) and str(w.get("text","")).strip() and number(w.get("at")) for w in words),
             f"{where}: у слова нужны text и at")
        a=words[0]["at"] if a is None else a
        last=words[-1].get("end",b)
        need(number(last),f"{where}: у последнего слова или реплики нужен end")
        b=last if b is None else b
        for w,nxt in zip(words,[*words[1:],None]):
            w["text"]=str(w["text"]).strip()
            w.setdefault("end",nxt["at"] if nxt else last)
        guessed=False
    else:
        need(isinstance(row.get("text"),str) and row["text"].strip(),f"{where}: нет текста")
        need(number(a) and number(b) and b>a,f"{where}: нужны at < end")
        words=split(row["text"])
        for c in row.get("key",[]) if isinstance(row.get("key"),list) else []:
            hits=[w for w in words if w["text"].strip(".,!?…:;«»\"'").casefold()==str(c).casefold()]
            need(hits,f"{where}: выделенного слова {c!r} нет в тексте")
            for w in hits:
                w["key"]=True
        # Без меток слов делим фразу по числу букв. Это оценка, а не речь.
        weight=[len(re.sub(r"\W","",w["text"]))+1.5 for w in words]
        t=a
        for w,k in zip(words,weight):
            w["at"],t=t,t+(b-a)*k/sum(weight)
            w["end"]=t
        guessed=len(words)>1
    prev=a-1e-9
    for w in words:
        need(number(w["end"]) and prev<=w["at"]<w["end"]<=b+1e-6,f"{where}: время слова {w['text']!r} вне реплики или идёт назад")
        prev=w["at"]
        need("color" not in w or HEX.match(str(w["color"])),f"{where}: цвет слова вида #rrggbb")
    need(a>=0 and b>a,f"{where}: нужны 0 <= at < end")
    return a,b,words,guessed

def chunks(words,limit):
    """Группы по 1-3 слова. Знак конца фразы и выделенное слово закрывают группу."""
    need(1<=limit<=6,"--max-words: от 1 до 6")
    out,now=[],[]
    for i,w in enumerate(words):
        now.append(w)
        stop=w["text"][-1] in ".!?…,;:"
        last=i+1==len(words)
        run=0
        while not w.get("key") and i+1+run<len(words) and words[i+1+run].get("key"):
            run+=1   # выделение из нескольких слов не рвём между группами
        if last or run and len(now)+run>limit or len(now)==limit or stop or w.get("key") and not words[i+1].get("key"):
            out.append(now)
            now=[]
    return out

def bake(source,style="phrase",mode=None,max_words=3,fps=None,offset=0.,duration=None,hold=.35):
    """Единый путь для SRT и JSON. Возвращает (книга, предупреждения)."""
    data=dict(cues=srt(source)) if isinstance(source,str) else source
    data=dict(cues=data) if isinstance(data,list) else data
    need(isinstance(data,dict) and set(data)<={"version","cues","badges","styles","safe","fps","note"},
         "Нужен SRT, список реплик или объект с cues, badges, styles, safe")
    need(fps is None or number(fps) and fps>0,"fps должно быть положительным")
    table=styles(data.get("styles"))
    safe={**SAFE,**data.get("safe",{})}
    need(set(safe)==set(SAFE) and all(number(v) and 0<=v<.45 for v in safe.values()),"safe: top, bottom, side в долях 0..0.45")
    def snap(t):
        return round(math.floor((t+offset)*fps+.5)/fps if fps else t+offset,6)
    cues,notes,used,guess=[],[],set(),0
    for n,row in enumerate(data.get("cues",[])):
        where=f"Реплика {n+1}"
        need(isinstance(row,dict),where+": нужен объект")
        name=row.get("style",style)
        need(name in table,f"{where}: нет стиля «{name}». Есть: {', '.join(sorted(table))}")
        how=mode if mode and "style" not in row else table[name]["mode"]
        how=row.get("mode",how)
        need(how in MODES,f"{where}: mode из {MODES}")
        a,b,words,guessed=timed(row,where)
        guess+=guessed and how!="phrase"
        parts=chunks(words,row.get("max_words",max_words)) if how=="chunk" else [words]
        target=name
        if how!="chunk" and how!=table[name]["mode"]:
            target=f"{name}@{how}"
            table[target]={**table[name],"mode":how}
        elif how=="chunk":
            target=f"{name}@chunk" if table[name]["mode"]!="phrase" else name
            table[target]={**table[name],"mode":"phrase"}
        used.add(target)
        for i,part in enumerate(parts):
            start=a if not i and how!="chunk" else part[0]["at"]
            stop=b if i+1==len(parts) else parts[i+1][0]["at"]
            # В тишине между группами слово не висит дольше hold.
            if how=="chunk":
                stop=min(stop,part[-1]["end"]+hold)
            cue=dict(style=target,words=[{**w,"at":snap(w["at"]),"end":snap(w["end"])} for w in part])
            cue["in"],cue["out"]=snap(start),snap(stop)
            for k in ("x","y"):
                if k in row:
                    need(number(row[k]) and 0<=row[k]<=1,f"{where}: {k} в долях кадра 0..1")
                    cue[k]=row[k]
            need(cue["in"]>=0,f"{where}: после --offset начало раньше нуля")
            need(cue["out"]>cue["in"],f"{where}: «{' '.join(w['text'] for w in part)}» короче одного кадра")
            cues.append(cue)
    cues.sort(key=lambda c:c["in"])
    layers={}
    for c in cues:
        text=" ".join(w["text"] for w in c["words"])
        s=table[c["style"]]
        layer=s.get("layer","speech")
        before=layers.get(layer)
        if before and c["in"]<before["out"]-1e-6:
            need(before["in"]<c["in"],f"Две надписи на одном месте с {c['in']} с: «{text}»")
            notes.append(f"{c['in']:.2f} с: «{text}» начинается раньше конца прошлой, прошлая обрезана")
            before["out"]=c["in"]
        layers[layer]=c
    for c in cues:
        text=" ".join(w["text"] for w in c["words"])
        span=c["out"]-c["in"]
        if span<MIN_SHOW-1e-6:
            notes.append(f"{c['in']:.2f} с: «{text}» видно {span:.2f} с")
        elif len(text)/span>MAX_CPS and len(c["words"])>3:
            notes.append(f"{c['in']:.2f} с: «{text}» {len(text)/span:.0f} знаков/с")
        if duration and c["out"]>duration+1e-6:
            notes.append(f"{c['in']:.2f} с: «{text}» заканчивается после конца дубля")
    if guess:
        notes.append(f"Время слов в {guess} репликах поделено по числу букв: это оценка. Для точных слов дай words с at")
    badges=[]
    for n,row in enumerate(data.get("badges",[])):
        where=f"Плашка {n+1}"
        row=dict(row)
        kind=row.setdefault("kind","tag")
        need(kind in ("tag","calendar"),where+": kind tag или calendar")
        a,b=row.pop("in",None),row.pop("out",None)
        need(number(a) and number(b) and 0<=a<b,where+": нужны in < out")
        need(isinstance(row.get("text" if kind=="tag" else "main"),str),where+(": нужен text" if kind=="tag" else ": нужен main, по желанию top и bottom"))
        row.setdefault("at",[.5,.12] if kind=="tag" else [.2,.14])
        need(len(row["at"])==2 and all(number(v) and 0<=v<=1 for v in row["at"]),where+": at в долях кадра")
        for k in ("color","ink","band"):
            need(k not in row or HEX.match(str(row[k])),f"{where}: {k} вида #rrggbb")
        row["in"],row["out"]=snap(a),snap(b)
        badges.append(row)
    need(cues or badges,"Нет ни одной надписи")
    book=dict(version=1,safe=safe,styles={k:table[k] for k in sorted(used)},cues=cues,badges=badges)
    if fps:
        book["fps"]=fps
    return book,notes

def check(book):
    """Проверка готового captions.json перед рендером."""
    need(isinstance(book,dict) and book.get("version")==1 and isinstance(book.get("styles"),dict),"Это не captions.json: собери его captions.py bake")
    for c in book.get("cues",[]):
        need(c.get("style") in book["styles"] and number(c.get("in")) and number(c.get("out")) and 0<=c["in"]<c["out"] and c.get("words"),
             f"Повреждённая реплика: {str(c)[:120]}")
    for b in book.get("badges",[]):
        need(number(b.get("in")) and number(b.get("out")) and 0<=b["in"]<b["out"],f"Повреждённая плашка: {str(b)[:120]}")
    return len(book.get("cues",[]))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("bake",help="собрать captions.json")
    b.add_argument("source",type=Path,help=".srt, .vtt или .json")
    b.add_argument("--out",type=Path,required=True,help="новый файл, обычно PROJECT/captions.json")
    b.add_argument("--style",default="phrase")
    b.add_argument("--mode",choices=MODES,help="phrase: фраза целиком, chunk: по 1-3 слова, word: слово входит, звучит, гаснет")
    b.add_argument("--max-words",type=int,default=3)
    b.add_argument("--fps",type=float,help="прижать границы к кадрам")
    b.add_argument("--offset",type=float,default=0.,help="сдвиг всех меток, с")
    b.add_argument("--duration",type=float)
    sub.add_parser("styles",help="показать готовые стили")
    a=p.parse_args()
    if a.command=="styles":
        return {k:dict(mode=s["mode"],font=s["font"],enter=s["enter"],y=s["y"]) for k,s in styles().items()}
    need(not a.out.exists() and not a.out.is_symlink(),f"Файл уже есть: {a.out}")
    src=a.source.read_text("utf-8-sig") if a.source.suffix.lower() in (".srt",".vtt") else read(a.source)
    book,notes=bake(src,a.style,a.mode,a.max_words,a.fps,a.offset,a.duration)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(book,f,ensure_ascii=False,indent=1,allow_nan=False)
    return dict(out=str(a.out),cues=len(book["cues"]),badges=len(book["badges"]),styles=list(book["styles"]),warnings=notes)

if __name__=="__main__":
    for stream in (sys.stdout,sys.stderr):
        stream.reconfigure(encoding="utf-8",errors="backslashreplace")
    try:
        print(json.dumps(main(),ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,OSError,UnicodeDecodeError) as err:
        raise SystemExit(f"GD-3D: {err}") from None
