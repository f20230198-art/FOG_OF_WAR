import ast
from textwrap import dedent

import pytest

from fogofwar import concepts, learner


def tags(src: str, bindings=None, **kw):
    node = ast.parse(dedent(src)).body[0]
    return {c["id"] for c in concepts.tag(node, [ast.unparse(d) for d in node.decorator_list], bindings or {},
                                          is_method=kw.get("is_method", False), self_recursive=kw.get("rec", False))}


def test_tagger_uses_real_evidence():
    t = tags("""
        async def fetch(session, url):
            async with session.get(url) as r:
                data = json.loads(await r.text())
            return [x for x in data if re.match(r"a", x)]
    """, {"json": "json", "re": "re"})
    assert {"async", "context-managers", "json", "regex", "comprehensions"} <= t
    assert "filesystem" not in tags("def f(u):\n    webbrowser.open(u)\n", {"webbrowser": "webbrowser"})
    assert "filesystem" in tags("def f(p):\n    return open(p).read()\n")
    sql = tags('def q(db):\n    return db.execute("SELECT a FROM t JOIN u ON t.id = u.id")\n')
    assert {"sql", "sql-joins"} <= sql
    assert "secrets-handling" in tags('def k():\n    return os.environ["ANTHROPIC_API_KEY"]\n', {"os": "os"})
    assert "secrets-handling" not in tags('def u(r):\n    return r["input_tokens"]\n')
    assert "recursion" in tags("def f(n):\n    return f(n - 1)\n", rec=True)


def test_bkt_update_matches_the_formula():
    p = learner.bkt_step(0.3, True, guess=0.25, slip=0.1, learn=0.15)
    post = 0.3 * 0.9 / (0.3 * 0.9 + 0.7 * 0.25)
    assert p == pytest.approx(post + (1 - post) * 0.15)
    assert learner.bkt_step(0.3, False, 0.25, 0.1, 0.15) < 0.3


def test_profile_sets_priors_and_answers_move_them():
    learner.save_profile({"experience": "junior", "strong": ["json"], "new": ["jwt"], "weak": []})
    assert learner.p_known("json") == learner.STRONG
    assert learner.p_known("jwt") == learner.NEW
    assert learner.p_known("regex") == learner.EXPERIENCE_PRIOR["junior"]
    ch = learner.observe(["regex"], True, 4, source="test")
    assert ch[0]["before"] == 0.3 and ch[0]["after"] > 0.5
    learner.observe(["regex"], True, 4, source="test")
    assert learner.p_known("regex") > learner.THRESHOLD
    assert learner.below_threshold(["regex", "jwt"])[0]["id"] == "jwt"
    assert len((learner.home() / "answers.jsonl").read_text().splitlines()) == 2
