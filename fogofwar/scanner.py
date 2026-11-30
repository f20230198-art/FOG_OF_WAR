"""Static scan of a Python repo with `ast`: modules, classes, functions and the call graph.

Node ids are `<posix relpath>::<qualname>`, where qualname matches CPython's
`co_qualname` (nested functions use `outer.<locals>.inner`). The tracer uses the
same ids, so static nodes and recorded runs line up exactly.

Call resolution is static and conservative: an edge is only added when the
callee can be resolved to a definition inside the repo (local names, imports,
`self`/`cls`/`super()` method calls, `Class.method`, `module.func`). Calls on
arbitrary objects (`obj.method()`) stay unresolved; the tracer fills those in
with edges that were actually observed at runtime.
"""

from __future__ import annotations

import ast
import os
import subprocess
from dataclasses import dataclass, field

from . import concepts
from pathlib import Path, PurePosixPath

EXCLUDED_DIRS = {
    ".git", ".fog", ".hg", ".svn", ".venv", "venv", "env", ".env", "__pycache__",
    "node_modules", "site-packages", "build", "dist", ".tox", ".nox", ".eggs",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next",
}

DEF_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)


# ---------------------------------------------------------------- discovery

def _is_excluded(rel: PurePosixPath) -> bool:
    return any(part in EXCLUDED_DIRS or part.endswith(".egg-info") for part in rel.parts[:-1])


def list_python_files(root: Path) -> list[PurePosixPath]:
    """Python files in the repo. Uses git (respects .gitignore) when available."""
    files: list[PurePosixPath] = []
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py"],
            cwd=root, capture_output=True, check=True,
        ).stdout.decode("utf-8", "replace")
        for p in out.split("\0"):
            if p and (root / p).is_file():
                files.append(PurePosixPath(p))
    except (OSError, subprocess.CalledProcessError):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS and not d.endswith(".egg-info")]
            for fn in filenames:
                if fn.endswith(".py"):
                    files.append(PurePosixPath(Path(dirpath, fn).relative_to(root).as_posix()))
    return sorted({f for f in files if not _is_excluded(f)})


def module_name_for(root: Path, rel: PurePosixPath) -> str:
    """Dotted module name, following the __init__.py chain (handles src/ layouts)."""
    pkg: list[str] = []
    d = (root / rel).parent
    root_resolved = root.resolve()
    while d.resolve() != root_resolved and (d / "__init__.py").exists():
        pkg.insert(0, d.name)
        d = d.parent
    if rel.stem == "__init__":
        return ".".join(pkg) or rel.parent.name or root.name
    return ".".join(pkg + [rel.stem])


def file_sha1(path: Path) -> str:
    """Content hash; a trace is only trusted for files whose hash still matches."""
    import hashlib
    try:
        return hashlib.sha1(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def read_source(path: Path) -> str:
    import tokenize
    with tokenize.open(path) as f:
        text = f.read()
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ---------------------------------------------------------------- data

@dataclass
class FuncInfo:
    id: str
    file: str
    module: str
    qualname: str
    name: str
    kind: str  # function | method | nested
    is_async: bool
    lineno: int
    start: int
    end: int
    node: ast.AST
    class_id: str | None
    scope_chain: list[str]  # enclosing function ids, innermost last
    decorators: list[str]
    params: list[str]
    doc: str | None
    local_defs: dict[str, str] = field(default_factory=dict)      # nested def/class name -> id
    local_imports: dict[str, str] = field(default_factory=dict)   # name -> dotted target
    nested_spans: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class ClassInfo:
    id: str
    file: str
    module: str
    qualname: str
    name: str
    lineno: int
    end: int
    base_exprs: list[ast.expr]
    scope_chain: list[str]
    methods: dict[str, str] = field(default_factory=dict)
    bases: list[str] = field(default_factory=list)  # resolved in-repo class ids


@dataclass
class ModuleInfo:
    file: str
    name: str
    is_package: bool
    lines: list[str]
    defs: dict[str, str] = field(default_factory=dict)       # top-level function name -> id
    classes: dict[str, str] = field(default_factory=dict)    # top-level class name -> id
    bindings: dict[str, str] = field(default_factory=dict)   # imported name -> dotted target


def _expr_name(e: ast.AST) -> str:
    try:
        return ast.unparse(e)
    except Exception:  # pragma: no cover - unparse is robust on parsed trees
        return type(e).__name__


def _first_paragraph(doc: str | None, limit: int = 320) -> str | None:
    if not doc:
        return None
    para = " ".join(doc.strip().split("\n\n")[0].split())
    return para if len(para) <= limit else para[: limit - 1] + "…"


def _params(a: ast.arguments) -> list[str]:
    out = [x.arg for x in a.posonlyargs + a.args]
    if a.vararg:
        out.append("*" + a.vararg.arg)
    out += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        out.append("**" + a.kwarg.arg)
    return out


def _import_bindings(node: ast.Import | ast.ImportFrom, module: ModuleInfo) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.asname:
                out[a.asname] = a.name
            else:
                top = a.name.split(".")[0]
                out[top] = top
        return out
    base = node.module or ""
    if node.level:
        pkg_parts = module.name.split(".")
        if not module.is_package:
            pkg_parts = pkg_parts[:-1]
        up = node.level - 1
        pkg_parts = pkg_parts[: len(pkg_parts) - up] if up else pkg_parts
        base = ".".join(p for p in pkg_parts + ([node.module] if node.module else []) if p)
    for a in node.names:
        if a.name == "*":
            continue
        out[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
    return out


# ---------------------------------------------------------------- pass 1

class _Collector:
    def __init__(self, module: ModuleInfo, funcs: dict, classes: dict):
        self.m = module
        self.funcs = funcs
        self.classes = classes

    def _id(self, qual: str) -> str:
        return f"{self.m.file}::{qual}"

    def walk(self, node: ast.AST, prefix: str, cls: ClassInfo | None, chain: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, DEF_TYPES):
                self._func(child, prefix, cls, chain)
            elif isinstance(child, ast.ClassDef):
                self._class(child, prefix, chain)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                b = _import_bindings(child, self.m)
                if chain:
                    self.funcs[chain[-1]].local_imports.update(b)
                elif cls is None:
                    self.m.bindings.update(b)
            elif isinstance(child, ast.Lambda):
                continue
            else:
                self.walk(child, prefix, cls, chain)

    def _func(self, n, prefix: str, cls: ClassInfo | None, chain: list[str]) -> None:
        qual = prefix + n.name
        fid = self._id(qual)
        start = min([n.lineno] + [d.lineno for d in n.decorator_list])
        kind = "method" if cls is not None else ("nested" if chain else "function")
        info = FuncInfo(
            id=fid, file=self.m.file, module=self.m.name, qualname=qual, name=n.name,
            kind=kind, is_async=isinstance(n, ast.AsyncFunctionDef), lineno=n.lineno,
            start=start, end=n.end_lineno or n.lineno, node=n,
            class_id=cls.id if cls else None, scope_chain=list(chain),
            decorators=[_expr_name(d) for d in n.decorator_list], params=_params(n.args),
            doc=_first_paragraph(ast.get_docstring(n)),
        )
        self.funcs[fid] = info
        if cls is not None:
            cls.methods[n.name] = fid
        elif chain:
            parent = self.funcs[chain[-1]]
            parent.local_defs[n.name] = fid
        else:
            self.m.defs[n.name] = fid
        for anc in chain:
            self.funcs[anc].nested_spans.append((start, info.end))
        self.walk(n, qual + ".<locals>.", None, chain + [fid])

    def _class(self, n: ast.ClassDef, prefix: str, chain: list[str]) -> None:
        qual = prefix + n.name
        cid = self._id(qual)
        start = min([n.lineno] + [d.lineno for d in n.decorator_list])
        info = ClassInfo(
            id=cid, file=self.m.file, module=self.m.name, qualname=qual, name=n.name,
            lineno=n.lineno, end=n.end_lineno or n.lineno, base_exprs=list(n.bases), scope_chain=list(chain),
        )
        self.classes[cid] = info
        if chain:
            self.funcs[chain[-1]].local_defs[n.name] = cid
            for anc in chain:
                self.funcs[anc].nested_spans.append((start, info.end))
        else:
            self.m.classes[n.name] = cid
        self.walk(n, qual + ".", info, chain)


# ---------------------------------------------------------------- pass 2

class _Resolver:
    def __init__(self, modules: dict[str, ModuleInfo], funcs: dict[str, FuncInfo], classes: dict[str, ClassInfo]):
        self.modules = modules  # by dotted name
        self.funcs = funcs
        self.classes = classes
        self.by_file = {m.file: m for m in modules.values()}

    # dotted names ("pkg.mod.func", "pkg.mod.Class.method") -> node id
    def resolve_dotted(self, dotted: str, depth: int = 0) -> str | None:
        if depth > 6:
            return None
        parts = dotted.split(".")
        for i in range(len(parts), 0, -1):
            mod = self.modules.get(".".join(parts[:i]))
            if mod is not None:
                rest = parts[i:]
                if not rest:
                    return None  # a module, not a callable node
                return self._in_module(mod, rest, depth)
        return None

    def _in_module(self, mod: ModuleInfo, rest: list[str], depth: int) -> str | None:
        sym = rest[0]
        if sym in mod.defs and len(rest) == 1:
            return mod.defs[sym]
        if sym in mod.classes:
            return self._in_class(mod.classes[sym], rest[1:])
        if sym in mod.bindings:
            return self.resolve_dotted(".".join([mod.bindings[sym]] + rest[1:]), depth + 1)
        return None

    def _in_class(self, cid: str, rest: list[str]) -> str | None:
        if not rest:
            return cid
        if len(rest) == 1:
            return self.method_of(cid, rest[0])
        return None

    def method_of(self, cid: str, name: str, seen: set | None = None) -> str | None:
        seen = seen or set()
        if cid in seen or cid not in self.classes:
            return None
        seen.add(cid)
        c = self.classes[cid]
        if name in c.methods:
            return c.methods[name]
        for b in c.bases:
            r = self.method_of(b, name, seen)
            if r:
                return r
        return None

    def lookup_name(self, name: str, chain: list[str], mod: ModuleInfo) -> str | None:
        """Resolve a bare name to a node id (function or class) visible in this scope."""
        for fid in reversed(chain):
            f = self.funcs[fid]
            if name in f.local_defs:
                return f.local_defs[name]
            if name in f.local_imports:
                return self.resolve_dotted(f.local_imports[name])
        if name in mod.defs:
            return mod.defs[name]
        if name in mod.classes:
            return mod.classes[name]
        if name in mod.bindings:
            return self.resolve_dotted(mod.bindings[name])
        return None

    def lookup_dotted_expr(self, expr: ast.expr, chain: list[str], mod: ModuleInfo) -> str | None:
        """Resolve `a.b.c` where `a` is an imported module/class name."""
        parts: list[str] = []
        e = expr
        while isinstance(e, ast.Attribute):
            parts.insert(0, e.attr)
            e = e.value
        if not isinstance(e, ast.Name):
            return None
        head = e.id
        target = None
        for fid in reversed(chain):
            if head in self.funcs[fid].local_imports:
                target = self.funcs[fid].local_imports[head]
                break
            if head in self.funcs[fid].local_defs:
                local = self.funcs[fid].local_defs[head]
                return self._in_class(local, parts) if local in self.classes else None
        if target is None:
            if head in mod.classes:
                return self._in_class(mod.classes[head], parts)
            target = mod.bindings.get(head)
        if target is None:
            return None
        return self.resolve_dotted(".".join([target] + parts))

    def resolve_bases(self) -> None:
        for c in self.classes.values():
            mod = self.by_file[c.file]
            for b in c.base_exprs:
                r = (self.lookup_name(b.id, c.scope_chain, mod) if isinstance(b, ast.Name)
                     else self.lookup_dotted_expr(b, c.scope_chain, mod) if isinstance(b, ast.Attribute)
                     else None)
                if r and r in self.classes:
                    c.bases.append(r)

    def to_callable(self, nid: str | None) -> str | None:
        """Calling a class runs its __init__ (if defined in the repo)."""
        if nid is None:
            return None
        if nid in self.classes:
            return self.method_of(nid, "__init__")
        return nid if nid in self.funcs else None

    def calls_of(self, f: FuncInfo) -> tuple[list[tuple[str, int]], list[str]]:
        mod = self.by_file[f.file]
        resolved: list[tuple[str, int]] = []
        unresolved: list[str] = []
        self_name = None
        if f.class_id and f.params and not any(d in ("staticmethod",) for d in f.decorators):
            self_name = f.params[0]
        chain = f.scope_chain + [f.id]

        def visit(node: ast.AST) -> None:
            if isinstance(node, DEF_TYPES + (ast.ClassDef,)):
                return  # nested definitions are their own nodes
            if isinstance(node, ast.Call):
                target = self._resolve_call(node.func, f, chain, mod, self_name)
                if target:
                    resolved.append((target, node.lineno))
                else:
                    unresolved.append(_expr_name(node.func)[:60])
            for child in ast.iter_child_nodes(node):
                visit(child)

        for stmt in f.node.body:  # type: ignore[attr-defined]
            visit(stmt)
        return resolved, unresolved

    def _resolve_call(self, func: ast.expr, f: FuncInfo, chain: list[str], mod: ModuleInfo, self_name: str | None) -> str | None:
        if isinstance(func, ast.Name):
            return self.to_callable(self.lookup_name(func.id, chain, mod))
        if isinstance(func, ast.Attribute):
            v = func.value
            # self.method() / cls.method()
            if self_name and isinstance(v, ast.Name) and v.id == self_name and f.class_id:
                return self.method_of(f.class_id, func.attr)
            # super().method()
            if (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "super" and f.class_id):
                for b in self.classes[f.class_id].bases:
                    r = self.method_of(b, func.attr)
                    if r:
                        return r
                return None
            return self.to_callable(self.lookup_dotted_expr(func, chain, mod))
        return None


# ---------------------------------------------------------------- entry

def _own_lines(lines: list[str], start: int, end: int, nested: list[tuple[int, int]]) -> list[int]:
    """Non-blank line numbers in [start, end] not covered by nested definitions."""
    skip = set()
    for a, b in nested:
        skip.update(range(a, b + 1))
    return [n for n in range(start, end + 1) if n not in skip and n - 1 < len(lines) and lines[n - 1].strip()]


def scan(root: Path) -> dict:
    root = root.resolve()
    files = list_python_files(root)
    modules: dict[str, ModuleInfo] = {}
    funcs: dict[str, FuncInfo] = {}
    classes: dict[str, ClassInfo] = {}
    errors: list[dict] = []
    trees: list[tuple[ModuleInfo, ast.Module]] = []

    for rel in files:
        path = root / rel
        try:
            src = read_source(path)
            tree = ast.parse(src, filename=str(rel))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError) as e:
            errors.append({"file": str(rel), "error": f"{type(e).__name__}: {e}"[:200]})
            continue
        name = module_name_for(root, rel)
        m = ModuleInfo(file=str(rel), name=name, is_package=rel.stem == "__init__", lines=src.split("\n"))
        if name in modules:  # two files map to the same dotted name (e.g. scripts in different dirs)
            name = str(rel)
            m.name = name
        modules[name] = m
        trees.append((m, tree))

    for m, tree in trees:
        _Collector(m, funcs, classes).walk(tree, "", None, [])

    r = _Resolver(modules, funcs, classes)
    r.resolve_bases()

    edges: dict[tuple[str, str], list[int]] = {}
    out_funcs = []
    for f in funcs.values():
        resolved, unresolved = r.calls_of(f)
        for target, line in resolved:
            edges.setdefault((f.id, target), []).append(line)
        lines = r.by_file[f.file].lines
        own = _own_lines(lines, f.start, f.end, f.nested_spans)
        bindings = dict(r.by_file[f.file].bindings)
        for anc in f.scope_chain + [f.id]:
            bindings.update(funcs[anc].local_imports)
        tags = concepts.tag(f.node, f.decorators, bindings, is_method=f.kind == "method",
                            self_recursive=any(t == f.id for t, _ in resolved))
        out_funcs.append({
            "id": f.id, "file": f.file, "module": f.module, "qualname": f.qualname, "name": f.name,
            "kind": f.kind, "async": f.is_async, "class": f.class_id,
            "lineno": f.lineno, "start": f.start, "end": f.end,
            "decorators": f.decorators, "params": f.params, "doc": f.doc,
            "source": "\n".join(lines[f.start - 1: f.end]),
            "own_lines": own,
            "calls": sorted({t for t, _ in resolved}),
            "unresolved_calls": sorted(set(unresolved))[:40],
            "concepts": tags,
        })

    out_classes = [{
        "id": c.id, "file": c.file, "module": c.module, "qualname": c.qualname, "name": c.name,
        "lineno": c.lineno, "end": c.end, "bases": c.bases,
        "base_names": [_expr_name(b) for b in c.base_exprs], "methods": c.methods,
    } for c in classes.values()]

    out_modules = [{
        "file": m.file, "name": m.name,
        "lines": sum(1 for line in m.lines if line.strip()),
        "sha1": file_sha1(root / m.file),
        "imports": sorted(set(m.bindings.values())),
    } for m in modules.values()]

    return {
        "modules": sorted(out_modules, key=lambda m: m["file"]),
        "classes": sorted(out_classes, key=lambda c: c["id"]),
        "functions": sorted(out_funcs, key=lambda f: (f["file"], f["start"])),
        "edges": [{"from": a, "to": b, "lines": sorted(set(ls)), "kind": "static"} for (a, b), ls in sorted(edges.items())],
        "errors": errors,
    }
