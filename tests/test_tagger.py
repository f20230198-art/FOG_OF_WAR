import json

import pytest

from fogofwar import llm, tagger


def fn(source: str, start: int = 10, concepts=None) -> dict:
    return {"id": "m.py::f", "file": "m.py", "qualname": "f", "start": start,
            "end": start + source.count("\n"), "source": source, "doc": None,
            "concepts": concepts or [], "ai_fraction": 1.0}


SRC = "def f(path):\n    data = json.loads(open(path).read())\n    return sorted(data, key=lambda r: r['t'])"


def test_verify_keeps_only_claims_quoting_the_cited_line():
    f = fn(SRC, concepts=[{"id": "json", "line": 11, "source": "ast"}])
    ok, bad = tagger.verify(f, [
        {"concept": "sorting", "line": 12, "code": "sorted(data, key=lambda r: r['t'])"},   # true
        {"concept": "filesystem", "line": 11, "code": "open(path)"},                          # true
        {"concept": "json", "line": 11, "code": "json.loads"},                                # AST has it already
        {"concept": "regex", "line": 12, "code": "re.compile"},                               # not on that line
        {"concept": "caching", "line": 40, "code": "return"},                                 # outside the function
        {"concept": "blockchain", "line": 12, "code": "sorted"},                              # not in the catalog
    ])
    assert [t["id"] for t in ok] == ["sorting", "filesystem"]
    assert all(t["source"] == "llm" for t in ok)
    assert sorted(b["why"] for b in bad) == ["code is not on that line", "line outside the function", "not in the catalog"]


def test_cache_key_changes_with_the_code():
    assert tagger.cache_key(fn(SRC)) != tagger.cache_key(fn(SRC.replace("sorted", "list")))
    assert tagger.cache_key(fn(SRC)) == tagger.cache_key(fn(SRC, concepts=[{"id": "x", "line": 11, "source": "llm"}]))


def test_run_llm_caches_verified_verdicts_and_merges_them(tmp_path, monkeypatch):
    graph = {"functions": [fn(SRC)]}
    graph["functions"][0]["concept_candidates"] = [{"id": "sorting", "score": 0.4}]
    calls = []

    class Fake(llm.Backend):
        name = "fake"
        def available(self): return True
        def generate(self, system, prompt, schema, fast=False):
            calls.append(fast)
            assert "function id: f1" in prompt and "sorting (0.40)" in prompt
            return {"functions": [{"id": "f1", "concepts": [
                {"concept": "sorting", "line": 12, "code": "sorted(data"},
                {"concept": "regex", "line": 12, "code": "re.match"}]}]}, {"input_tokens": 5, "output_tokens": 3, "model": "m"}

    monkeypatch.setattr(llm, "backends", lambda: [Fake()])
    s = tagger.run_llm(tmp_path, graph, progress=lambda *_: None)
    assert (s["functions"], s["added"], s["rejected"]) == (1, 1, 1)
    assert calls == [True]  # bulk tagging asks for the small model
    tagger.merge_llm(tmp_path, graph)
    f = graph["functions"][0]
    assert {"id": "sorting", "line": 12, "source": "llm"} in f["concepts"] and f["concepts_checked"]
    # cached: a second run asks nothing
    assert tagger.run_llm(tmp_path, graph, progress=lambda *_: None)["functions"] == 0
    assert len(calls) == 1
    # the code changes: the verdict no longer applies
    graph["functions"][0]["source"] = SRC.replace("sorted", "list")
    tagger.merge_llm(tmp_path, graph)
    assert all(t["source"] != "llm" for t in graph["functions"][0]["concepts"])


def test_chunk_text_reads_like_words():
    t = tagger.chunk_text({**fn(SRC), "qualname": "loadSortedRows", "doc": "Load rows."})
    assert t.startswith("load sorted rows. Load rows.") and "json" in t and "def" not in t.split()


def test_minilm_candidates_exclude_ast_tags(monkeypatch):
    pytest.importorskip("fastembed")
    monkeypatch.setenv("FOG_EMBED", "1")
    monkeypatch.setattr(tagger, "CANDIDATE_MIN", 0.0)
    f = fn("def f(conn):\n    return conn.execute('select * from users').fetchall()",
           concepts=[{"id": "sql", "line": 11, "source": "ast"}])
    c = tagger.candidates([f])["m.py::f"]
    assert c and all(x["id"] != "sql" for x in c) and len(c) == tagger.TOP_K
