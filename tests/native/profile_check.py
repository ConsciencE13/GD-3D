"""Check the HTML profile importer on a temporary copy of a trusted native Kate project."""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/"scripts"))
import gd

KEYS = "chest waist hips depth arms width jaw nose eyes spacing smile brow".split()
OFFLINE = "ERROR: Failed to read the root certificate store."


def check(source,qa):
    source = source.resolve(strict=True)
    project = qa/"Kate"
    shutil.copytree(source, project, ignore=shutil.ignore_patterns(".godot"))
    profile = Path("cast/kate/profile.tres")
    start = (source/profile).read_bytes()
    seed = sha256((project/"source/kate/base.gdseed").read_bytes()).hexdigest()
    initial = dict(zip(KEYS, range(-88, 89, 16), strict=True))
    target = dict(zip(KEYS, [-100,100,0,1,-1,24,49,81,-71,38,-22,97], strict=True))
    data = dict(format="gd-3d-profile/1", actor="kate", seed_sha256=seed, values=initial)
    a, b, bad = [qa/name for name in ("first.json","second profile.json","bad.json")]
    a.write_text(json.dumps(data), encoding="utf-8")
    b.write_text(json.dumps(dict(data, values=target),indent=2), encoding="utf-8")
    env = gd.profile_env(qa)
    godot = gd.find_binary()

    def run(name, script, args):
        return gd.run([godot,"--headless","--path",project,"--log-file",qa/(name+".log"),
                       "--script",((HERE.parents[1]/"assets/native"/script) if script=="import_profile.gd" else (HERE/script)).as_posix(),"--",*args],project,30,env).replace(OFFLINE,"")

    def positive(output, prefix, values):
        lines = [s[len(prefix):] for s in output.splitlines() if s.startswith(prefix)]
        assert "ERROR:" not in output and len(lines)==1 and json.loads(lines[0]) == values, output

    # Run the absolute-path importer on the legacy copy without updating any project scripts.
    positive(run("cli","import_profile.gd",["kate",a.as_posix()]),"IMPORT_OK ",initial)
    accepted = (project/profile).read_bytes()
    broken = [
        dict(data,format="other"),dict(data,actor="unknown"),dict(data,extra=0),
        dict(data,values={}),dict(data,values=dict(initial,unknown=0)),
        dict(data,values=[]),dict(data,actor=3),dict(data,seed_sha256=42),
        *(dict(data,values=dict(initial,chest=x)) for x in (True,"1",1.5,None,101,-101,[],{})),
        '{"invalid":',json.dumps(data).replace('"chest":','"chest": 3, "chest":'),
        dict(data,seed_sha256="0"*64)
    ]
    for index,item in enumerate(broken):
        bad.write_text(item if isinstance(item,str) else json.dumps(item),encoding="utf-8")
        try:
            run(f"reject-{index}","import_profile.gd",["kate",bad.as_posix()])
        except ValueError as exc:
            assert "IMPORT_ERROR " in str(exc) and "SCRIPT ERROR" not in str(exc), str(exc)
        else:
            raise AssertionError(f"Invalid input accepted at index {index}")
        assert (project/profile).read_bytes() == accepted
    for file in ("atelier.gd","import_profile.gd"):
        shutil.copyfile(HERE.parents[1]/"assets/native"/file,project/"native"/file)
    positive(run("ui","profile_check.gd",[p.as_posix() for p in (a,b,bad)]),"UI_OK ",dict(target,chest=17))
    assert (source/profile).read_bytes() == start
    assert not list((project/profile).parent.glob(".profile-*.tres"))
    result = dict(cli=True,legacy=True,rejected=len(broken),picker=True,drop=True,
                  editable=True,save=True,seed_sha256=seed)
    print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    with tempfile.TemporaryDirectory(prefix="gd-profile-test-") as tmp:
        check(parser.parse_args().project,Path(tmp).resolve())
