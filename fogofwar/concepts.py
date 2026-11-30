"""Concept catalog and the tagger's first layer: static analysis.

The imports a function actually uses, the calls it makes, the syntax it
contains and its string constants. Every tag keeps the first line that
triggered it, so the UI can show the evidence. The other two layers (MiniLM
candidates, LLM confirmation) live in tagger.py and use each concept's
one-line description.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Concept:
    id: str
    label: str
    area: str
    desc: str
    imports: tuple[str, ...] = ()        # module prefixes used by the function
    calls: tuple[str, ...] = ()          # call names (bare or dotted suffix)
    nodes: tuple[type, ...] = ()         # AST node types inside the body
    strings: str | None = None           # regex over string constants
    decorators: tuple[str, ...] = ()     # decorator names on the function
    risky: bool = False                  # auth, payments, secrets, SQL: "danger fog" later


C = Concept
CATALOG: list[Concept] = [
    # ---- language
    C("async", "async / await", "Python", "coroutines, await, async with/for and event loops",
      imports=("asyncio", "anyio", "trio"), nodes=(ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)),
    C("generators", "generators", "Python", "functions that yield values lazily",
      nodes=(ast.Yield, ast.YieldFrom)),
    C("decorators", "decorators", "Python", "functions wrapped by @decorators",
      calls=("functools.wraps", "wraps")),
    C("context-managers", "context managers", "Python", "with-blocks that set up and tear down resources",
      nodes=(ast.With, ast.AsyncWith), calls=("contextlib.contextmanager", "contextmanager")),
    C("comprehensions", "comprehensions", "Python", "list, dict, set comprehensions and generator expressions",
      nodes=(ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)),
    C("closures", "closures", "Python", "inner functions that capture variables from the enclosing scope",
      nodes=(ast.Nonlocal,)),
    C("higher-order", "higher-order functions", "Python", "functions passed as values: lambda, map, filter, sort keys",
      nodes=(ast.Lambda,), calls=("map", "filter", "functools.partial", "partial", "functools.reduce", "reduce")),
    C("exceptions", "exceptions", "Python", "raising and catching errors with try/except/finally",
      nodes=(ast.Try, ast.Raise)),
    C("oop", "classes and methods", "Python", "objects, self, methods and class state"),
    C("inheritance", "inheritance", "Python", "subclasses calling parent behaviour with super()",
      calls=("super",)),
    C("dunder", "special methods", "Python", "__init__, __repr__, __iter__ and other protocol methods"),
    C("dataclasses", "dataclasses", "Python", "classes generated from typed fields",
      imports=("dataclasses", "attrs", "attr"), decorators=("dataclass",)),
    C("recursion", "recursion", "Python", "a function calling itself"),
    C("pattern-matching", "structural pattern matching", "Python", "match/case statements", nodes=(ast.Match,)),
    C("dynamic-code", "dynamic code", "Python", "exec, eval, compile, runpy and importlib",
      imports=("runpy", "importlib"), calls=("exec", "eval", "compile", "__import__")),
    C("introspection", "introspection and tracing", "Python", "inspecting frames, code objects and tracing execution",
      imports=("inspect", "dis", "sys.settrace", "sys.setprofile", "sys.monitoring", "sys._getframe"),
      calls=("sys.settrace", "sys.gettrace", "threading.settrace", "sys._getframe")),
    C("metaprogramming", "metaprogramming", "Python", "getattr/setattr and building types at runtime",
      calls=("getattr", "setattr", "hasattr", "delattr")),
    C("properties", "properties", "Python", "computed attributes with @property", decorators=("property",)),
    C("enums", "enums", "Python", "named constant sets", imports=("enum",)),
    C("typing", "advanced typing", "Python", "TypeVar, Protocol, generics and typing helpers",
      imports=("typing.TypeVar", "typing.Protocol", "typing.Generic", "typing_extensions")),
    C("itertools", "itertools and functools", "Python", "iteration helpers and function tools",
      imports=("itertools", "functools")),
    C("collections", "collections", "Python", "Counter, defaultdict, deque and OrderedDict",
      imports=("collections",)),
    C("sorting", "sorting", "Python", "sorting with sorted(), .sort() and key functions", calls=("sorted", ".sort")),
    C("heaps", "heaps and priority queues", "Python", "heapq and priority ordering", imports=("heapq",)),
    # ---- files, data, OS
    C("filesystem", "files and paths", "System", "reading and writing files, pathlib and os.path",
      imports=("pathlib", "os.path", "shutil", "glob"), calls=("open",)),
    C("atomic-writes", "atomic writes", "System", "writing to a temp file then renaming it into place",
      imports=("tempfile",), calls=("os.replace", "os.rename")),
    C("json", "JSON", "Data", "encoding and decoding JSON", imports=("json",)),
    C("serialization", "serialization formats", "Data", "pickle, YAML, CSV and TOML",
      imports=("pickle", "yaml", "csv", "tomllib", "toml", "marshal")),
    C("regex", "regular expressions", "Data", "pattern matching on text with re", imports=("re", "regex")),
    C("encoding", "text encoding", "Data", "bytes vs str, encode/decode, base64 and codecs",
      imports=("base64", "codecs", "binascii", "struct"), calls=(".encode", ".decode")),
    C("compression", "compression and archives", "Data", "gzip, zip and tar", imports=("gzip", "zipfile", "tarfile", "zlib", "bz2", "lzma")),
    C("datetime", "dates and times", "Data", "datetime, timezones and timestamps", imports=("datetime", "time", "zoneinfo", "dateutil")),
    C("subprocess", "subprocesses", "System", "running other programs and reading their output",
      imports=("subprocess",), calls=("os.system", "os.popen")),
    # a bare "status" or "log" string is not git; the command name itself is
    C("git", "git internals", "System", "blame, log and other git plumbing called from code",
      strings=r"^git$", calls=("_git", "run_git", "git_command")),
    C("env-config", "configuration and env vars", "System", "settings from environment variables and .env files",
      imports=("dotenv", "os.environ", "os.getenv"), calls=("os.getenv", "os.environ.get")),
    C("cli", "command-line interfaces", "System", "argument parsing and console entry points",
      imports=("argparse", "click", "typer", "sys.argv", "getopt")),
    C("logging", "logging", "System", "structured logs and log levels", imports=("logging", "structlog", "loguru")),
    # ---- concurrency
    C("threads", "threads", "Concurrency", "threads, thread pools and futures",
      imports=("threading", "concurrent.futures", "_thread")),
    C("locks", "locks and race conditions", "Concurrency", "shared state guarded by locks",
      calls=("threading.Lock", "threading.RLock", "threading.Semaphore", "asyncio.Lock", ".acquire", ".release")),
    C("multiprocessing", "multiprocessing", "Concurrency", "work split across processes", imports=("multiprocessing",)),
    # ---- web and network
    C("http-client", "HTTP clients", "Web", "calling HTTP APIs", imports=("requests", "httpx", "httpx2", "urllib.request", "aiohttp", "urllib3")),
    C("web-framework", "web frameworks and routing", "Web", "request handlers, routes and middleware",
      imports=("fastapi", "flask", "django", "starlette", "aiohttp.web", "bottle", "tornado"),
      decorators=("app.get", "app.post", "app.put", "app.delete", "app.route", "router.get", "router.post")),
    C("websockets", "websockets", "Web", "long-lived two-way connections", imports=("websockets",)),
    C("sockets", "sockets", "Web", "raw network sockets", imports=("socket", "ssl", "selectors")),
    C("browser", "opening the browser", "Web", "launching URLs in the user's browser", imports=("webbrowser",)),
    C("validation", "data validation", "Web", "typed request/response models and validation",
      imports=("pydantic", "marshmallow", "jsonschema", "cerberus")),
    C("templating", "templating", "Web", "rendering HTML or text templates", imports=("jinja2", "mako", "string.Template")),
    # ---- databases
    C("sql", "SQL", "Data", "SQL queries and database cursors", risky=True,
      imports=("sqlite3", "psycopg", "psycopg2", "pymysql", "asyncpg", "sqlalchemy"),
      # statement shape, not single words: "DELETE" alone is usually an HTTP method
      strings=r"(?is)^\s*(select\b.+\bfrom\b|insert\s+(or\s+\w+\s+)?into\b|update\s+\w+\s+set\b|delete\s+from\b"
              r"|(create|drop)\s+(temp\s+|temporary\s+)?(table|index|view)\b|alter\s+table\b|pragma\s+\w+)"),
    C("sql-joins", "SQL joins", "Data", "combining rows from several tables", risky=True, strings=r"(?i)\bjoin\b.+\bon\b"),
    C("orm", "ORMs", "Data", "mapping classes to database tables", imports=("sqlalchemy.orm", "django.db", "peewee", "tortoise", "sqlmodel")),
    C("caching", "caching", "Data", "memoising results to avoid repeated work",
      imports=("cachetools", "redis", "diskcache", "functools.lru_cache", "functools.cache"),
      decorators=("lru_cache", "functools.lru_cache", "cache", "functools.cache", "cached_property")),
    # ---- security
    C("hashing", "hashing", "Security", "hash functions, digests and HMAC", risky=True, imports=("hashlib", "hmac")),
    C("tokens", "random tokens and ids", "Security", "secrets, uuids and unguessable tokens", risky=True, imports=("secrets", "uuid")),
    C("crypto", "encryption", "Security", "symmetric and public-key encryption", risky=True,
      imports=("cryptography", "Crypto", "nacl", "Cryptodome")),
    C("jwt", "JWT", "Security", "signed JSON web tokens for sessions", risky=True, imports=("jwt", "jose", "authlib.jose")),
    C("oauth", "OAuth", "Security", "delegated login with access and refresh tokens", risky=True,
      imports=("oauthlib", "authlib", "requests_oauthlib")),
    C("passwords", "password storage", "Security", "hashing and checking passwords", risky=True,
      imports=("bcrypt", "passlib", "argon2", "scrypt")),
    C("secrets-handling", "API keys and secrets", "Security", "keeping credentials out of code and logs", risky=True,
      strings=r"(?i)^([a-z0-9]+_)*(api_?key|secret|secret_key|token|access_token|refresh_token|password|passwd)$"),
    # ---- testing and quality
    C("testing", "tests", "Quality", "assertions and pytest tests", imports=("pytest", "unittest"), nodes=(ast.Assert,)),
    C("mocking", "mocks and fakes", "Quality", "replacing real dependencies in tests",
      imports=("unittest.mock", "mock", "pytest_mock"), calls=("monkeypatch.setattr", "mocker.patch", "unittest.mock.patch")),
    C("ast", "parsing source code", "Quality", "abstract syntax trees and tokenizers", imports=("ast", "tokenize", "libcst", "tree_sitter")),
    # ---- numeric / ML
    C("numeric", "numeric arrays and dataframes", "Data science", "numpy and pandas", imports=("numpy", "pandas", "polars")),
    C("ml", "machine learning models", "Data science", "training and predicting with ML libraries",
      imports=("sklearn", "torch", "tensorflow", "pyBKT", "sentence_transformers", "transformers")),
    C("llm-api", "LLM APIs", "Data science", "calling language model APIs", imports=("anthropic", "openai")),
]
BY_ID = {c.id: c for c in CATALOG}


def catalog() -> list[dict]:
    return [{"id": c.id, "label": c.label, "area": c.area, "desc": c.desc, "risky": c.risky} for c in CATALOG]


def _dotted(e: ast.AST) -> str | None:
    parts = []
    while isinstance(e, ast.Attribute):
        parts.insert(0, e.attr)
        e = e.value
    if isinstance(e, ast.Name):
        parts.insert(0, e.id)
        return ".".join(parts)
    return None


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    """`.x` matches any method call named x; `a.b` matches that dotted name (or a
    longer chain ending in it); a bare name matches only that exact name."""
    for p in patterns:
        if p.startswith("."):
            if name.endswith(p):
                return True
        elif "." in p:
            if name == p or name.endswith("." + p):
                return True
        elif name == p:
            return True
    return False


def tag(node: ast.AST, decorators: list[str], bindings: dict[str, str], *, is_method: bool,
        self_recursive: bool) -> list[dict]:
    """Concepts used by one function. `bindings` maps local names to imported
    dotted targets (module- and function-level imports)."""
    found: dict[str, int] = {}

    def hit(cid: str, line: int) -> None:
        if cid not in found or line < found[cid]:
            found[cid] = line

    start = getattr(node, "lineno", 0)
    for d in decorators:
        for c in CATALOG:
            if c.decorators and _matches(d.split("(")[0], c.decorators):
                hit(c.id, start)
    if decorators:
        hit("decorators", start)
    if isinstance(node, ast.AsyncFunctionDef):
        hit("async", start)
    if is_method:
        hit("oop", start)
        name = getattr(node, "name", "")
        if name.startswith("__") and name.endswith("__"):
            hit("dunder", start)
    if self_recursive:
        hit("recursion", start)

    def visit(n: ast.AST) -> None:
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            return  # docstrings and bare strings are prose, not code the function runs
        if n is not node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                hit("closures", n.lineno)  # defines an inner function
            return
        line = getattr(n, "lineno", start)
        for c in CATALOG:
            if c.nodes and isinstance(n, c.nodes):
                hit(c.id, line)
        if isinstance(n, (ast.Name, ast.Attribute)):
            d = _dotted(n)
            if d:
                head, _, rest = d.partition(".")
                if head in bindings:
                    full = bindings[head] + ("." + rest if rest else "")
                    for c in CATALOG:
                        if c.imports and any(full == p or full.startswith(p + ".") for p in c.imports):
                            hit(c.id, line)
        if isinstance(n, ast.Call):
            d = _dotted(n.func)
            if d:
                head, _, rest = d.partition(".")
                full = (bindings[head] + ("." + rest if rest else "")) if head in bindings else d
                for c in CATALOG:
                    if c.calls and (_matches(d, c.calls) or _matches(full, c.calls)):
                        hit(c.id, line)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) < 400:
            for c in CATALOG:
                if c.strings and re.search(c.strings, n.value):
                    hit(c.id, line)
        for ch in ast.iter_child_nodes(n):
            visit(ch)

    for stmt in getattr(node, "body", []):
        visit(stmt)
    return [{"id": cid, "line": ln, "source": "ast"} for cid, ln in sorted(found.items(), key=lambda kv: kv[1])]
