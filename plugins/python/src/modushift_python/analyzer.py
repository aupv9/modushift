"""Turns Python sources into facts (TSD section 4, patterns P01-P07).

The analyzer only reports what it sees. Ownership and risk belong to the core.
Whatever it cannot resolve becomes an UNKNOWN fact instead of a guessed edge.
"""

import ast
import re
import sys
import warnings
from dataclasses import dataclass, field

from modushift_python.scopes import (
    CLASS,
    FUNCTION,
    IMPORT,
    VALUE,
    Binding,
    CallSite,
    FileScopes,
    Scope,
    visible,
)

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}", re.ASCII)
TABLE = re.compile(r"[a-z][a-z0-9_]{0,62}")

HTTP_VERBS = {"get", "post", "put", "patch", "delete"}
ROUTERS = {
    "fastapi.APIRouter",
    "fastapi.FastAPI",
    "fastapi.applications.FastAPI",
    "fastapi.routing.APIRouter",
}
STATEMENTS = {
    f"{package}.{name}": name
    for package in ("sqlalchemy", "sqlalchemy.future", "sqlalchemy.sql", "sqlalchemy.sql.expression")
    for name in ("select", "insert", "update", "delete")
}
# Session methods outside P04 that still reach the database. They are reported
# as UNKNOWN so that the access is not silently lost.
STATEMENT_METHODS = {"scalar", "scalars", "stream", "stream_scalars"}
MODEL_METHODS = {"get", "get_one", "merge", "query"}
SESSION_METHODS = {"execute", "add", "add_all"} | STATEMENT_METHODS | MODEL_METHODS

SET_TYPES = {"set", "frozenset", "Set", "MutableSet"}

# Attribute chains and `a + b + ...` expressions can nest deeply.
RECURSION_LIMIT = 20_000


@dataclass(frozen=True)
class Fact:
    kind: str
    source: str
    target: str
    symbol: str
    path: str
    line: int


@dataclass(frozen=True)
class Export:
    """A top-level name as seen from other files."""

    kind: str
    table: str = ""  # for classes that are mapped models
    has_methods: bool = False


@dataclass
class Project:
    """What is known about every file before edges are resolved."""

    dirs: dict[str, str]  # dotted directory to module ID
    files: dict[str, dict[str, Export] | None] = field(default_factory=dict)  # None if unparsed
    packages: set[str] = field(default_factory=set)

    def module_of(self, dotted: str) -> str | None:
        """Return the configured module that contains a dotted name."""
        return next((self.dirs[p] for p in _prefixes(dotted) if p in self.dirs), None)

    def lookup(self, dotted: str) -> Export | None:
        """Describe an internal name, or return None if it cannot be resolved."""
        for prefix in _prefixes(dotted):
            rest = dotted[len(prefix) + 1 :].split(".") if prefix != dotted else []
            if prefix in self.files:
                exports = self.files[prefix]
                if exports is None:
                    return None
                if not rest:
                    return Export("module")
                export = exports.get(rest[0])
                return Export(VALUE) if export and len(rest) > 1 else export
            if prefix in self.packages:
                return None if rest else Export("module")
        return None


def _prefixes(dotted: str):
    """Yield the name itself, then each parent package."""
    while dotted:
        yield dotted
        dotted = dotted.rpartition(".")[0]


def analyze(modules: dict[str, str], files: list[tuple[str, str, bytes]]) -> list[Fact]:
    """Analyze (module ID, path, content) files. `modules` maps IDs to directories."""
    sys.setrecursionlimit(RECURSION_LIMIT)
    warnings.simplefilter("ignore")  # warnings would quote source code

    project = Project({directory.replace("/", "."): id for id, directory in modules.items()})
    facts: dict[Fact, None] = {}  # ordered set
    # Trees are parsed twice rather than kept, which bounds memory use.
    for module, path, content in files:
        name = _module_name(path)
        project.packages.update(_prefixes(name.rpartition(".")[0]))
        try:
            project.files[name] = _exports(_parse(content))
        except _ParseFailure as failure:
            project.files[name] = None
            facts[Fact("PARSE_ERROR", module, "", failure.symbol, path, failure.line)] = None

    failed = {fact.path for fact in facts}
    for module, path, content in files:
        if path not in failed:
            facts.update(dict.fromkeys(_FileAnalyzer(project, module, path, _parse(content)).run()))
    return list(facts)


def _module_name(path: str) -> str:
    return path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


class _ParseFailure(Exception):
    def __init__(self, symbol: str, line: int) -> None:
        self.symbol = symbol
        self.line = line


def _parse(content: bytes) -> FileScopes:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise _ParseFailure("ENCODING", _count_newlines(content[: error.start]) + 1) from None
    try:
        return FileScopes(ast.parse(text))
    except SyntaxError as error:
        last = _count_newlines(content) + (not content.endswith((b"\n", b"\r")))
        raise _ParseFailure("SYNTAX", min(max(error.lineno or 1, 1), last)) from None
    except (ValueError, RecursionError, MemoryError):
        raise _ParseFailure("SYNTAX", 1) from None


def _count_newlines(data: bytes) -> int:
    return data.count(b"\n") + data.count(b"\r") - data.count(b"\r\n")


def _exports(scopes: FileScopes) -> dict[str, Export]:
    return {name: _export(bindings) for name, bindings in scopes.module.bindings.items()}


def _export(bindings: list[Binding]) -> Export:
    kinds = {b.kind for b in bindings}
    if kinds == {CLASS} and len(bindings) == 1:
        body = bindings[0].node.body
        methods = any(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) for n in body)
        return Export(CLASS, _table_name(body), methods)
    # Several definitions of one function are overloads or platform variants.
    return Export(kinds.pop() if len(kinds) == 1 and kinds != {CLASS} else VALUE)


def _table_name(body: list[ast.stmt]) -> str:
    table = ""
    for statement in body:
        match statement:
            case (
                ast.Assign(targets=[ast.Name(id="__tablename__")], value=value)
                | ast.AnnAssign(target=ast.Name(id="__tablename__"), value=value)
            ):
                literal = value.value if isinstance(value, ast.Constant) else None
                table = literal if isinstance(literal, str) and TABLE.fullmatch(literal) else ""
    return table


class _FileAnalyzer:
    def __init__(self, project: Project, module: str, path: str, scopes: FileScopes) -> None:
        self.project = project
        self.module = module
        self.path = path
        self.name = _module_name(path)
        self.scopes = scopes
        self.facts: list[Fact] = []

    def run(self) -> list[Fact]:
        self._imports()
        self._endpoints()
        for site in self.scopes.calls:
            self._call(site)
        return self.facts

    def _emit(self, kind: str, target: str, symbol: str, line: int) -> None:
        self.facts.append(Fact(kind, self.module, target, symbol, self.path, line))

    def _unknown(self, symbol: str, line: int) -> None:
        self._emit("UNKNOWN", "", symbol, line)

    # Name resolution

    def _resolve(self, expr: ast.expr, scope: Scope, seq: int) -> tuple[str | None, bool]:
        """Return the dotted name of an expression, and whether an alias of
        another module may have been rebound so that the name is uncertain."""
        attributes: list[str] = []
        while isinstance(expr, ast.Attribute):
            attributes.append(expr.attr)
            expr = expr.value
        if not isinstance(expr, ast.Name):
            return None, False
        suffix = "".join(f".{a}" for a in reversed(attributes))
        layers = list(visible(scope, expr.id, seq))
        if not layers:
            return None, False

        owner, bindings = layers[0]
        targets = {self._binding_target(expr.id, owner, b) for b in bindings}
        if len(targets) == 1 and (target := targets.pop()):
            return target + suffix, False
        shadowed = any(
            b.kind == IMPORT and self.project.module_of(b.target + suffix) not in (None, self.module)
            for _, layer in layers
            for b in layer
        )
        return None, shadowed

    def _binding_target(self, name: str, owner: Scope, binding: Binding) -> str | None:
        if binding.kind == IMPORT:
            return binding.target
        if binding.kind in (FUNCTION, CLASS) and owner is self.scopes.module:
            return f"{self.name}.{name}"
        return None

    def _table(self, expr: ast.expr, scope: Scope, seq: int) -> str:
        """Return the table of a mapped class, or an empty string (P03)."""
        dotted, _ = self._resolve(expr, scope, seq)
        if not dotted or not self.project.module_of(dotted):
            return ""
        export = self.project.lookup(dotted)
        return export.table if export else ""

    # Imports

    def _imports(self) -> None:
        for site in self.scopes.imports:
            if site.unsupported:
                relative = not site.package
                unresolved = relative or self.project.module_of(site.package)
            else:
                internal = self.project.module_of(site.target)
                unresolved = internal and self.project.lookup(site.target) is None
            if unresolved:
                self._unknown("UNRESOLVED_IMPORT", site.line)

    # P01

    def _endpoints(self) -> None:
        for function, scope, seq in self.scopes.functions:
            for decorator in function.decorator_list:
                match decorator:
                    case ast.Call(func=ast.Attribute(value=ast.Name(id=router), attr=verb)) if (
                        verb in HTTP_VERBS
                        and self._is_router(router, scope, seq)
                        and _has_literal_path(decorator)
                    ):
                        if IDENTIFIER.fullmatch(function.name):
                            self._emit("ENDPOINT", verb.upper(), function.name, decorator.lineno)
                        else:
                            self._unknown("DYNAMIC_CALL", decorator.lineno)

    def _is_router(self, name: str, scope: Scope, seq: int) -> bool:
        owner, bindings = next(visible(scope, name, seq), (None, []))
        if owner is not self.scopes.module or len(bindings) != 1:
            return False
        value = bindings[0].node
        if bindings[0].kind != VALUE or not isinstance(value, ast.Call):
            return False
        dotted, _ = self._resolve(value.func, owner, bindings[0].seq)
        return dotted in ROUTERS

    # P02, P04, P05, P06

    def _call(self, site: CallSite) -> None:
        func, line = site.node.func, site.node.lineno
        match func:
            case ast.Call(func=ast.Name(id="getattr")) if not any(
                visible(site.scope, "getattr", site.seq)
            ):
                self._unknown("DYNAMIC_CALL", line)
                return

        dotted, shadowed = self._resolve(func, site.scope, site.seq)
        if shadowed:
            self._unknown("SHADOWED", line)
            return
        target = self.project.module_of(dotted) if dotted else None
        export = self.project.lookup(dotted) if target else None
        is_session = isinstance(func, ast.Attribute) and func.attr in SESSION_METHODS
        if is_session and (not target or (export and export.kind == VALUE)):
            self._session_call(site, func)
        elif target and target != self.module and export:  # None was reported at the import
            self._module_call(site, target, dotted.rpartition(".")[2], export)

    def _module_call(self, site: CallSite, target: str, symbol: str, export: Export) -> None:
        line = site.node.lineno
        if export.kind == IMPORT:
            self._unknown("UNRESOLVED_IMPORT", line)  # re-exports are not followed
        elif export.kind == CLASS and (export.table or not export.has_methods):
            pass  # building a model, DTO or exception runs no logic of the module
        elif export.kind != FUNCTION or not IDENTIFIER.fullmatch(symbol):
            self._unknown("DYNAMIC_CALL", line)
        else:
            self._emit("CALL", target, symbol, line)
            self._transaction(site, target, symbol)

    def _transaction(self, site: CallSite, target: str, symbol: str) -> None:
        arguments = [*site.node.args, *(k.value for k in site.node.keywords)]
        names = {a.id for a in arguments if isinstance(a, ast.Name)}
        for transaction in site.transactions:
            name = transaction.session
            owner = next((s for s, _ in visible(site.scope, name, site.seq)), None)
            if name not in names or owner is not transaction.scope:
                continue
            rebound = owner is not None and any(
                transaction.seq < b.seq < site.seq for b in owner.bindings[name]
            )
            if rebound:
                self._unknown("SHADOWED", site.node.lineno)
            else:
                self._emit("TX_PASS", target, symbol, site.node.lineno)

    def _session_call(self, site: CallSite, func: ast.Attribute) -> None:
        node, line = site.node, site.node.lineno
        argument = node.args[0] if node.args else next((k.value for k in node.keywords), None)
        if argument is None:
            return
        by_name = isinstance(func.value, ast.Name)
        if func.attr == "execute":
            if by_name:
                self._execute(site, argument)
            else:
                self._unknown("DYNAMIC_SQL", line)
        elif func.attr == "add":
            if by_name and self._is_set(func.value, site):
                return
            table = self._instance_table(argument, site)
            if table and by_name:
                self._emit("WRITE", table, "add", line)
            elif table or (
                by_name and not isinstance(argument, ast.Constant | ast.Tuple | ast.JoinedStr)
            ):
                self._unknown("UNKNOWN_MODEL", line)
        elif func.attr == "add_all":
            self._unknown("UNKNOWN_MODEL", line)
        elif func.attr in STATEMENT_METHODS:
            if not isinstance(argument, ast.Constant):
                self._unknown("DYNAMIC_SQL", line)
        else:
            model = argument.func if isinstance(argument, ast.Call) else argument
            if self._table(model, site.scope, site.seq):
                self._unknown("DYNAMIC_SQL", line)

    def _execute(self, site: CallSite, statement: ast.expr) -> None:
        line = site.node.lineno
        operation = None
        if isinstance(statement, ast.Call):
            dotted, _ = self._resolve(statement.func, site.scope, site.seq)
            operation = STATEMENTS.get(dotted or "")
        if not operation:
            self._unknown("DYNAMIC_SQL", line)
            return
        tables = [self._table(argument, site.scope, site.seq) for argument in statement.args]
        if not tables or not all(tables):
            self._unknown("UNKNOWN_MODEL", line)
        for table in filter(None, tables):
            self._emit("READ" if operation == "select" else "WRITE", table, operation, line)

    def _is_set(self, receiver: ast.Name, site: CallSite) -> bool:
        """Tell `seen.add(item)` on a set apart from `session.add(item)`."""
        _, bindings = next(visible(site.scope, receiver.id, site.seq), (None, []))
        return bool(bindings) and all(_is_set(b) for b in bindings)

    def _instance_table(self, expr: ast.expr, site: CallSite) -> str:
        """Return the table of `Model(...)`, or of a variable that holds one.

        A variable counts only if the same function assigns it exactly once,
        directly from the constructor and before the call.
        """
        if isinstance(expr, ast.Call):
            return self._table(expr.func, site.scope, site.seq)
        if not isinstance(expr, ast.Name):
            return ""
        owner, _ = next(visible(site.scope, expr.id, site.seq), (None, []))
        if owner is None or owner is not site.scope.enclosing():
            return ""
        bindings = owner.bindings[expr.id]
        value = bindings[0].node
        if len(bindings) != 1 or bindings[0].seq > site.seq or not isinstance(value, ast.Call):
            return ""
        return self._table(value.func, owner, bindings[0].seq)


def _has_literal_path(decorator: ast.Call) -> bool:
    path = decorator.args[0] if decorator.args else None
    for keyword in decorator.keywords:
        if keyword.arg == "path":
            path = keyword.value
    return isinstance(path, ast.Constant) and isinstance(path.value, str)


def _is_set(binding: Binding) -> bool:
    match binding.node:
        case ast.Set() | ast.SetComp() | ast.Call(func=ast.Name(id="set" | "frozenset")):
            return True
    annotation = binding.annotation
    if isinstance(annotation, ast.Subscript):
        annotation = annotation.value
    name = getattr(annotation, "attr", None) or getattr(annotation, "id", None)
    return name in SET_TYPES
