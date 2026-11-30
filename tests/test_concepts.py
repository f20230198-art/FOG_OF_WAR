import ast

import pytest

from fogofwar import concepts


def tags(src):
    n = ast.parse(src).body[0]
    return {t["id"] for t in concepts.tag(n, [], {}, is_method=False, self_recursive=False)} & {"sql", "git"}


@pytest.mark.parametrize("src,want", [
    ('def f():\n    """Insert or replace the block."""\n    return 1', set()),          # docstrings are prose
    ('def f(app):\n    app.add(allow_methods=["GET", "DELETE"])', set()),             # HTTP verbs are not SQL
    ('def f(db):\n    db.execute("DELETE FROM users WHERE id = ?")', {"sql"}),
    ('def f(db):\n    db.execute("""\n  SELECT a\n  FROM t""")', {"sql"}),
    ('def f(db):\n    db.execute("UPDATE users SET x = 1")', {"sql"}),
    ('def f(op):\n    op.execute("DROP INDEX IF EXISTS idx")', {"sql"}),
    ('def f():\n    return {"status": "ok", "log": 1}', set()),                     # "status" is not git
    ('def f(r):\n    subprocess.run(["git", "log"])', {"git"}),
    ('def f(r):\n    return _git(r, "blame")', {"git"}),
])
def test_string_rules_need_real_evidence(src, want):
    assert tags(src) == want
