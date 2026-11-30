from fogofwar import agent_profile as ap
from fogofwar import learner


def graph():
    def fn(i, cids, ai=1.0):
        return {"id": f"m.py::f{i}", "file": "m.py", "total_lines": 10, "ai_fraction": ai, "source": f"def f{i}(): pass",
                "concepts": [{"id": c, "line": 1, "source": "ast"} for c in cids]}
    return {"functions": [fn(1, ["regex", "json"]), fn(2, ["regex", "threads"]), fn(3, ["json"], ai=0.0)]}


def test_no_profile_means_nothing_to_write(tmp_path):
    assert ap.build(graph(), {}) is None
    assert not ap.refresh(tmp_path, graph(), {})


def test_block_reflects_the_learner_model():
    learner.save_profile({"experience": "junior", "strong": ["json"], "weak": [], "new": ["regex"], "style": "code-first"})
    facts = ap.build(graph(), {})
    assert [r["id"] for r in facts["learning"]] == ["regex", "threads"]   # weakest first
    assert [r["id"] for r in facts["todo"]] == ["regex"]                  # threads is used only once
    assert [r["id"] for r in facts["known"]] == ["json"]
    md = ap.render(facts)
    assert md.startswith(ap.START) and md.endswith(ap.END)
    assert "regular expressions (0.10; used in 2 functions here)" in md and "TODO(human)" in md
    assert "no answers yet" in md and "2 of 3 functions here are AI-written" in md


def test_write_replace_remove_leave_the_rest_of_claude_md_alone(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# Project rules\n\nUse tabs.\n", encoding="utf-8")
    ap.write(tmp_path, f"{ap.START}\nv1\n{ap.END}")
    ap.write(tmp_path, f"{ap.START}\nv2\n{ap.END}")
    text = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert text == f"# Project rules\n\nUse tabs.\n\n{ap.START}\nv2\n{ap.END}\n"
    assert ap.remove(tmp_path)
    assert (tmp_path / "CLAUDE.md").read_text(encoding="utf-8") == "# Project rules\n\nUse tabs.\n"
    assert not ap.remove(tmp_path)


def test_refresh_only_after_opt_in_and_only_on_real_change(tmp_path):
    learner.save_profile({"experience": "mid", "strong": [], "weak": [], "new": [], "style": "code-first"})
    assert not ap.refresh(tmp_path, graph(), {})          # never written: never created
    assert not (tmp_path / "CLAUDE.md").exists()
    ap.write(tmp_path, ap.render(ap.build(graph(), {})))
    assert not ap.refresh(tmp_path, graph(), {})          # same facts, only the timestamp would differ
    learner.observe(["regex"], False, 4, source="test")
    assert ap.refresh(tmp_path, graph(), {})              # a wrong answer moves regex: block rewritten
    assert "1 so far" in (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")


def test_remove_deletes_a_claude_md_that_only_held_the_block(tmp_path):
    ap.write(tmp_path, f"{ap.START}\nv1\n{ap.END}")
    assert ap.remove(tmp_path) and not (tmp_path / "CLAUDE.md").exists()
