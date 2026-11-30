import json

from fogofwar import receipt, store
from fogofwar.graph import build_graph, source_hash
from tests.test_authorship import git

CLAUDE = "Claude <noreply@anthropic.com>"


def make_pr(tmp_path):
    """main: one human function. Branch: Claude adds two functions, one touching secrets."""
    repo = tmp_path / "proj"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("def human():\n    return 1\n", encoding="utf-8")
    git(repo, "add", "app.py")
    git(repo, "commit", "-q", "-m", "human")
    git(repo, "checkout", "-q", "-b", "feature")
    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef total(xs):\n    s = 0\n    for x in xs:\n        s += x\n    return s\n"
                "\n\ndef load_key(env):\n    key = env.get('api_key')\n    if not key:\n        raise KeyError('missing')\n    return key\n")
    git(repo, "commit", "-q", "-am", "add total and load_key\n\nCo-Authored-By: " + CLAUDE)
    return repo


def test_changed_lines_are_the_branch_additions(tmp_path):
    repo = make_pr(tmp_path)
    changed = receipt.changed_lines(repo, "main")
    assert set(changed) == {"app.py"} and min(changed["app.py"]) == 3 and 1 not in changed["app.py"]


def test_person_facts_split_checked_manual_and_risky_fog(tmp_path):
    repo = make_pr(tmp_path)
    g = build_graph(repo)
    total = next(f for f in g["functions"] if f["name"] == "total")
    understood = {total["id"]: {"via": "check", "source_hash": source_hash(total)}}
    facts = receipt.person_facts(g, receipt.changed_lines(repo, "main"), understood)
    assert (facts["functions"], facts["ai_functions"], facts["checked"], facts["manual"]) == (2, 2, 1, 0)
    assert facts["fogged"] == 1 and facts["risky_fogged"] == 1
    assert facts["fogged_list"][0]["name"] == "load_key" and facts["fogged_list"][0]["risky"] == ["API keys and secrets"]
    # a hand-marked clear counts separately: it is not evidence of understanding
    understood = {total["id"]: {"via": "manual", "source_hash": source_hash(total)}}
    facts = receipt.person_facts(g, receipt.changed_lines(repo, "main"), understood)
    assert (facts["checked"], facts["manual"], facts["checked_lines"]) == (0, 1, 0)


def person(login, role, **kw):
    base = {"login": login, "role": role, "sha": "a" * 40, "at": 1, "functions": 2, "ai_functions": 2,
            "ai_lines": 9, "checked": 1, "checked_lines": 4, "manual": 0, "fogged": 1, "risky_fogged": 1,
            "fogged_list": [{"id": "a--b.py::f", "file": "a--b.py", "line": 3, "name": "f", "lines": 5,
                             "risky": ["JWT"]}]}
    return {**base, **kw}


def test_render_and_parse_round_trip_even_with_double_dashes():
    body = receipt.render({"ann": person("ann", "author"), "bo": person("bo", "reviewer", checked=2,
                                                                         checked_lines=9, fogged=0,
                                                                         risky_fogged=0, fogged_list=[])}, {})
    assert body.startswith(receipt.MARKER)
    assert "| @ann (author) | 44% (1 of 2 functions) | 0 | 1 | **1** |" in body
    assert "| @bo (reviewer) | 100% (2 of 2 functions) | 0 | 0 | 0 |" in body
    assert "risky (JWT)" in body
    for m in receipt.DATA.finditer(body):
        assert "--" not in m.group(1)  # would end the HTML comment early on GitHub
    people = receipt.parse(body)
    assert set(people) == {"ann", "bo"} and people["ann"]["fogged_list"][0]["id"] == "a--b.py::f"


def test_post_merges_into_the_existing_comment(monkeypatch, tmp_path):
    existing = receipt.render({"ann": person("ann", "author")}, {})
    calls = []

    def fake_run(args, cwd, input=None):
        calls.append((args, input))
        if args[:3] == ["gh", "api", "--paginate"]:
            return json.dumps({"id": 77, "body": existing}) + "\n"
        return "https://github.com/o/r/pull/5#issuecomment-77\n"

    monkeypatch.setattr(receipt, "_run", fake_run)
    url = receipt.post(tmp_path, {"pr": {"number": 5}, "person": person("bo", "reviewer")})
    assert url.endswith("issuecomment-77")
    args, payload = calls[-1]
    assert args[:4] == ["gh", "api", "-X", "PATCH"] and args[4].endswith("/issues/comments/77")
    assert set(receipt.parse(json.loads(payload)["body"])) == {"ann", "bo"}


def test_post_creates_a_comment_when_there_is_none(monkeypatch, tmp_path):
    calls = []

    def fake_run(args, cwd, input=None):
        calls.append(args)
        return "" if args[:3] == ["gh", "api", "--paginate"] else "https://x\n"

    monkeypatch.setattr(receipt, "_run", fake_run)
    receipt.post(tmp_path, {"pr": {"number": 5}, "person": person("ann", "author")})
    assert calls[-1][:4] == ["gh", "api", "-X", "POST"] and calls[-1][4].endswith("/issues/5/comments")


def test_build_offline_against_a_base(tmp_path):
    repo = make_pr(tmp_path)
    store.write_json(store.graph_path(repo), build_graph(repo))
    b = receipt.build(repo, base="main", use_gh=False)
    assert b["person"]["login"] == "you" and b["person"]["ai_functions"] == 2 and b["changed_files"] == ["app.py"]
