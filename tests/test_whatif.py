import pytest

from fogofwar import whatif
from fogofwar.scanner import scan

SRC = '''\
def sign(x):
    if x < 0:
        return "neg"
    return "pos"


def save(path):
    with open(path, "w") as f:
        f.write("x")


def calls_save(path):
    return save(path)


class Box:
    def get(self):
        return 1
'''


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "calc.py").write_text(SRC, encoding="utf-8")
    g = scan(tmp_path)
    callers, callees = {}, {}
    for e in g["edges"]:
        callees.setdefault(e["from"], []).append(e)
    return tmp_path, {"fn": {f["id"]: f for f in g["functions"]}, "callees": callees, "callers": callers}


def call(fn, args):
    return {"i": 0, "kind": "call", "fn": fn, "args": args}


def test_rerun_takes_the_other_branch_and_reproduces_the_recording(repo):
    root, idx = repo
    fn = idx["fn"]["calc.py::sign"]
    ev = call(fn["id"], {"x": "-1"})
    assert whatif.options(fn, idx, ev)["eligible"]
    r = whatif.run(root, fn, ev, {"kind": "return", "value": "'neg'"}, {"x": "5"})
    assert r["reproduced"] is True
    assert r["baseline"]["value"] == "'neg'" and r["whatif"]["value"] == "'pos'"
    assert r["only_whatif_lines"] == [4] and r["only_baseline_lines"] == [3]
    assert r["changed"] == {"x": {"from": "-1", "to": "5"}}


def test_not_reproduced_is_reported(repo):
    root, idx = repo
    fn = idx["fn"]["calc.py::sign"]
    r = whatif.run(root, fn, call(fn["id"], {"x": "-1"}), {"kind": "return", "value": "'something else'"}, {"x": "5"})
    assert r["reproduced"] is False


def test_side_effects_anywhere_below_make_it_ineligible(repo):
    _, idx = repo
    for fid in ("calc.py::save", "calc.py::calls_save"):
        o = whatif.options(idx["fn"][fid], idx, call(fid, {"path": "'out.txt'"}))
        assert not o["eligible"] and "reads or writes files" in o["reason"]
    assert "`save`, which it can call," in whatif.options(
        idx["fn"]["calc.py::calls_save"], idx, call("calc.py::calls_save", {"path": "'o'"}))["reason"]


def test_objects_truncated_values_and_methods_are_refused(repo):
    _, idx = repo
    sign = idx["fn"]["calc.py::sign"]
    assert not whatif.options(sign, idx, call(sign["id"], {"x": "<calc.Box object at 0x1>"}))["eligible"]
    assert not whatif.options(sign, idx, call(sign["id"], {"x": "'abcdefgh…"}))["eligible"]
    get = idx["fn"]["calc.py::Box.get"]
    assert "method" in whatif.options(get, idx, call(get["id"], {}))["reason"]


def test_new_values_must_be_plain_literals(repo):
    root, idx = repo
    fn = idx["fn"]["calc.py::sign"]
    with pytest.raises(ValueError):
        whatif.run(root, fn, call(fn["id"], {"x": "-1"}), None, {"x": "__import__('os').getcwd()"})
    with pytest.raises(ValueError):
        whatif.run(root, fn, call(fn["id"], {"x": "-1"}), None, {"y": "1"})
