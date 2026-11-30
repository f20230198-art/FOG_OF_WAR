from pathlib import Path
from textwrap import dedent

from fogofwar.scanner import scan


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(dedent(text).lstrip(), encoding="utf-8")


def make_repo(root: Path) -> None:
    write(root, "pkg/__init__.py", "from .core import helper\n")
    write(root, "pkg/util.py", """
        def fmt(x):
            return str(x)
    """)
    write(root, "pkg/core.py", """
        import os
        from pkg import util
        from .util import fmt as f2


        def helper(x):
            return f2(x) + util.fmt(x)


        class Base:
            def __init__(self):
                self.v = 1

            def run(self):
                return self.step()

            def step(self):
                return 1


        class Child(Base):
            def __init__(self):
                super().__init__()

            @property
            def step(self):
                def inner():
                    return helper(2)
                return inner()


        def make():
            c = Child()
            return Base.run(c) + os.getpid()
    """)
    write(root, "main.py", """
        import pkg
        from pkg.core import make


        def go():
            return pkg.helper(1) + make()
    """)
    write(root, "broken.py", "def oops(:\n")


def test_scan_builds_real_call_graph(tmp_path):
    make_repo(tmp_path)
    g = scan(tmp_path)
    ids = {f["id"] for f in g["functions"]}
    assert "pkg/core.py::Child.step.<locals>.inner" in ids
    assert "pkg/core.py::Base.__init__" in ids

    edges = {(e["from"], e["to"]) for e in g["edges"]}
    expected = {
        ("pkg/core.py::helper", "pkg/util.py::fmt"),
        ("pkg/core.py::Base.run", "pkg/core.py::Base.step"),
        ("pkg/core.py::Child.__init__", "pkg/core.py::Base.__init__"),
        ("pkg/core.py::Child.step", "pkg/core.py::Child.step.<locals>.inner"),
        ("pkg/core.py::Child.step.<locals>.inner", "pkg/core.py::helper"),
        ("pkg/core.py::make", "pkg/core.py::Child.__init__"),
        ("pkg/core.py::make", "pkg/core.py::Base.run"),
        ("main.py::go", "pkg/core.py::helper"),
        ("main.py::go", "pkg/core.py::make"),
    }
    assert expected <= edges

    make_fn = next(f for f in g["functions"] if f["id"] == "pkg/core.py::make")
    assert "os.getpid" in make_fn["unresolved_calls"]
    assert make_fn["source"].startswith("def make():")

    step = next(f for f in g["functions"] if f["id"] == "pkg/core.py::Child.step")
    assert step["start"] == step["lineno"] - 1  # decorator line included
    inner = next(f for f in g["functions"] if f["id"].endswith("inner"))
    assert not set(inner["own_lines"]) & set(step["own_lines"])  # nested lines counted once

    assert g["errors"] and g["errors"][0]["file"] == "broken.py"
    child = next(c for c in g["classes"] if c["name"] == "Child")
    assert child["bases"] == ["pkg/core.py::Base"]
