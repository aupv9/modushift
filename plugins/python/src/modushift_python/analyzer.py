"""Turns Python sources into facts (TSD section 4, patterns P01-P07).

The analyzer only reports what it sees. Ownership and risk belong to the core.
Whatever it cannot resolve becomes an UNKNOWN fact instead of a guessed edge.
"""

import ast
import re
import sys
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from modushift_python.project import Export, Project, prefixes
from modushift_python.relationships import find_relationships
from modushift_python.scopes import (
    CLASS,
    FUNCTION,
    IMPORT,
    VALUE,
    Binding,
    CallSite,
    FileScopes,
    Scope,
    class_of_self,
    dotted_name,
    visible,
)
from modushift_python.statements import Statement, is_class_name

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}", re.ASCII)
TABLE = re.compile(r"[a-z][a-z0-9_]{0,62}")

HTTP_VERBS = {"get", "post", "put", "patch", "delete"}
ROUTERS = {
    "fastapi.APIRouter",
    "fastapi.FastAPI",
    "fastapi.applications.FastAPI",
    "fastapi.routing.APIRouter",
}
STATEMENT_METHODS = {"execute", "scalar", "scalars", "stream", "stream_scalars"}
# Session methods outside P04 that still reach the database. They are reported
# as UNKNOWN so that the access is not silently lost.
MODEL_METHODS = {"get", "get_one", "merge", "query", "delete"}
SESSION_METHODS = {"add", "add_all"} | STATEMENT_METHODS | MODEL_METHODS
# Methods that show that an object is a session, so that `db.get(model, id)` can
# be told apart from `cache.get(key, default)`.
SESSION_EVIDENCE = STATEMENT_METHODS | {"begin", "commit", "flush", "refresh", "rollback"}

SET_TYPES = {"set", "frozenset", "Set", "MutableSet"}
DICT_TYPES = {"dict", "defaultdict", "Dict", "Mapping", "MutableMapping"}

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


def analyze(modules: dict[str, str], files: list[tuple[str, str, bytes]]) -> list[Fact]:
    """Analyze (module ID, path, content) files. `modules` maps IDs to directories."""
    sys.setrecursionlimit(RECURSION_LIMIT)
    warnings.simplefilter("ignore")  # warnings would quote source code

    project = Project({directory.replace("/", "."): id for id, directory in modules.items()})
    facts: dict[Fact, None] = {}  # ordered set
    # Trees are parsed twice rather than kept, which bounds memory use.
    for module, path, content in files:
        name = _module_name(path)
        project.packages.update(prefixes(name.rpartition(".")[0]))
        try:
            project.files[name] = _exports(_parse(path, content), name)
        except _ParseFailure as failure:
            project.files[name] = None
            facts[Fact("PARSE_ERROR", module, "", failure.symbol, path, failure.line)] = None

    failed = {fact.path for fact in facts}
    for module, path, content in files:
        if path not in failed:
            analyzer = _FileAnalyzer(project, module, path, _parse(path, content))
            facts.update(dict.fromkeys(analyzer.run()))
    return list(facts)


def _module_name(path: str) -> str:
    return path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


class _ParseFailure(Exception):
    def __init__(self, symbol: str, line: int) -> None:
        self.symbol = symbol
        self.line = line


def _parse(path: str, content: bytes) -> FileScopes:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise _ParseFailure("ENCODING", _count_newlines(content[: error.start]) + 1) from None
    package = path.rpartition("/")[0].replace("/", ".")
    try:
        return FileScopes(ast.parse(text), package)
    except SyntaxError as error:
        last = _count_newlines(content) + (not content.endswith((b"\n", b"\r")))
        raise _ParseFailure("SYNTAX", min(max(error.lineno or 1, 1), last)) from None
    except (ValueError, RecursionError, MemoryError):
        raise _ParseFailure("SYNTAX", 1) from None


def _count_newlines(data: bytes) -> int:
    return data.count(b"\n") + data.count(b"\r") - data.count(b"\r\n")


def _exports(scopes: FileScopes, file: str) -> dict[str, Export]:
    return {
        name: _export(bindings, scopes, file) for name, bindings in scopes.module.bindings.items()
    }


def _export(bindings: list[Binding], scopes: FileScopes, file: str) -> Export:
    kinds = {b.kind for b in bindings}
    if kinds == {CLASS} and len(bindings) == 1:
        body = bindings[0].node.body
        methods = any(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) for n in body)
        table = _table_name(body)
        relationships = find_relationships(bindings[0].node, scopes, file) if table else {}
        return Export(CLASS, table, methods, _is_enum(bindings[0].node), relationships)
    # Several definitions of one function are overloads or platform variants.
    kind = kinds.pop() if len(kinds) == 1 and kinds != {CLASS} else VALUE
    return Export(kind, targets=frozenset(b.target for b in bindings if b.kind == IMPORT))


def _is_enum(node: ast.ClassDef) -> bool:
    names = [getattr(base, "attr", None) or getattr(base, "id", "") for base in node.bases]
    return any(name.endswith(("Enum", "Flag")) for name in names)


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
        functions = [site.node.func for site in scopes.calls]
        self.sessions = {
            dotted_name(f.value)
            for f in functions
            if isinstance(f, ast.Attribute) and f.attr in SESSION_EVIDENCE
        } - {""}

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
        another module may have been rebound so that the name is uncertain.

        The name is the one that the defining file uses, behind any re-exports.
        """
        attributes: list[str] = []
        while isinstance(expr, ast.Attribute):
            attributes.append(expr.attr)
            expr = expr.value
        if not isinstance(expr, ast.Name):
            return None, False
        attributes.reverse()
        layers = list(visible(scope, expr.id, seq))
        if not layers:
            return None, False

        owner, bindings = layers[0]
        targets = {self._binding_target(expr.id, owner, b) for b in bindings}
        if len(targets) == 1 and (target := targets.pop()):
            return self.project.resolve(target, attributes), False
        shadowed = any(
            b.kind == IMPORT and self._may_be_foreign(b.target, attributes)
            for _, layer in layers
            for b in layer
        )
        return None, shadowed

    def _may_be_foreign(self, target: str, attributes: Iterable[str] = ()) -> bool:
        """Whether another configured module may define a name."""
        return bool(self.project.modules_behind(target, attributes) - {self.module})

    def _binding_target(self, name: str, owner: Scope, binding: Binding) -> str | None:
        if binding.kind == IMPORT:
            return binding.target
        if binding.kind in (FUNCTION, CLASS) and owner is self.scopes.module:
            return f"{self.name}.{name}"
        return None

    def _table(self, expr: ast.expr, scope: Scope, seq: int) -> str:
        """Return the table of a mapped class, or an empty string (P03)."""
        return self.project.table_of(self._resolve(expr, scope, seq)[0])

    # Imports

    def _imports(self) -> None:
        for site in self.scopes.imports:
            if site.unsupported:
                unresolved = not site.package or self.project.module_of(site.package)
            else:
                origin = self.project.resolve(site.target)
                unresolved = self.project.module_of(origin) and not self.project.lookup(origin)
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
            before = len(self.facts)
            self._session_call(site, func)
            if len(self.facts) > before:
                return
        if target and target != self.module:
            if export is None:
                self._unknown("UNRESOLVED_IMPORT", line)
            elif not self._is_column_method(dotted):
                self._module_call(site, target, dotted.rpartition(".")[2], export)
        elif export and self._may_be_foreign(dotted):
            self._unknown("UNRESOLVED_IMPORT", line)

    def _is_column_method(self, dotted: str) -> bool:
        """Whether a call like `Stock.id.in_(...)` only builds an expression."""
        found = self.project.class_of(dotted)
        # `Stock.query` is a session in disguise, not a column.
        return bool(found and found[0].table and len(found[1]) == 2 and found[1][0] != "query")

    def _module_call(self, site: CallSite, target: str, symbol: str, export: Export) -> None:
        line = site.node.lineno
        if export.kind == IMPORT:
            self._unknown("UNRESOLVED_IMPORT", line)  # one of several imports
        elif export.kind == CLASS and (export.table or not export.has_methods):
            pass  # building a model, DTO or exception runs no logic of the module
        elif export.kind != FUNCTION or not IDENTIFIER.fullmatch(symbol):
            self._unknown("DYNAMIC_CALL", line)
        else:
            self._emit("CALL", target, symbol, line)
            self._transaction(site, target, symbol)

    def _transaction(self, site: CallSite, target: str, symbol: str) -> None:
        arguments = [*site.node.args, *(k.value for k in site.node.keywords)]
        names = {dotted_name(a) for a in arguments}
        for transaction in site.transactions:
            name = transaction.session
            first = name.partition(".")[0]
            owner = next((s for s, _ in visible(site.scope, first, site.seq)), None)
            if name not in names or owner is not transaction.scope:
                continue
            writes = [b.seq for b in owner.bindings[first]] if owner else []
            for part in prefixes(name):
                writes += self.scopes.attribute_writes.get(part, [])
            if any(transaction.seq < seq < site.seq for seq in writes):
                self._unknown("SHADOWED", site.node.lineno)
            else:
                self._emit("TX_PASS", target, symbol, site.node.lineno)

    def _session_call(self, site: CallSite, func: ast.Attribute) -> None:
        node, line = site.node, site.node.lineno
        argument = node.args[0] if node.args else next((k.value for k in node.keywords), None)
        if argument is None:
            return
        if func.attr in STATEMENT_METHODS:
            if func.attr != "execute" and isinstance(argument, ast.Constant):
                return  # not a session, as in `np.scalar(1)`
            self._execute(site, argument)
        elif func.attr == "add":
            # `groups[key].add(item)` is almost always a set, unlike `self.db.add(item)`.
            named = bool(dotted_name(func.value))
            if named and self._holds(func.value, site, _is_set):
                return
            table = self._instance_table(argument, site)
            if table and named:
                self._emit("WRITE", table, "add", line)
            elif table or (
                named and not isinstance(argument, ast.Constant | ast.Tuple | ast.JoinedStr)
            ):
                self._unknown("UNKNOWN_MODEL", line)
        elif func.attr == "add_all":
            self._unknown("UNKNOWN_MODEL", line)
        elif func.attr == "query":
            names = [n for a in node.args for n in ast.walk(a) if isinstance(n, ast.Name)]
            if any(self._table(n, site.scope, site.seq) for n in names):
                self._unknown("DYNAMIC_SQL", line)
        elif func.attr in ("get", "get_one"):
            self._get(site, func)
        elif self._instance_table(argument, site):
            self._unknown("DYNAMIC_SQL", line)
        elif dotted_name(func.value) in self.sessions:
            self._unknown("UNKNOWN_MODEL", line)

    def _get(self, site: CallSite, func: ast.Attribute) -> None:
        node, line = site.node, site.node.lineno
        options = {k.arg: k.value for k in node.keywords}
        model = node.args[0] if node.args else options.get("entity")
        if model is None or len(node.args) + len(options) < 2:
            return  # a session needs a class and a key
        if self._holds(func.value, site, _is_dict):
            return
        dotted, _ = self._resolve(model, site.scope, site.seq)
        found = self.project.class_of(dotted) if dotted else None
        if table := self.project.table_of(dotted):
            self._emit("READ", table, "select", line)
            if "options" in options or None in options:
                self._unknown("DYNAMIC_SQL", line)  # may load related tables
        elif isinstance(model, ast.Constant):
            return
        elif (
            dotted_name(func.value) in self.sessions
            or (found and not found[1] and not found[0].is_enum)
            or (dotted and not self.project.module_of(dotted) and is_class_name(dotted))
        ):
            self._unknown("UNKNOWN_MODEL", line)

    def _execute(self, site: CallSite, argument: ast.expr) -> None:
        line = site.node.lineno
        statement = Statement(self.project, self._resolve)
        statement.add(argument, site.scope, site.seq, site.blocks)
        for operation, table in sorted(statement.operations):
            self._emit("READ" if operation == "select" else "WRITE", table, operation, line)
        for table in sorted(statement.extra_tables()):
            self._emit("READ", table, "select", line)
        for symbol in sorted(statement.unknown):
            self._unknown(symbol, line)

    def _holds(
        self, receiver: ast.expr, site: CallSite, matches: Callable[[Binding], bool]
    ) -> bool:
        """Tell `seen.add(item)` on a set apart from `session.add(item)`."""
        if isinstance(receiver, ast.Name):
            _, bindings = next(visible(site.scope, receiver.id, site.seq), (None, []))
        elif isinstance(receiver, ast.Attribute) and (
            owner := class_of_self(receiver, site.scope, site.seq)
        ):
            name = receiver.attr
            bindings = owner.attributes.get(name, []) + owner.bindings.get(name, [])
        else:
            return False
        values = [b for b in bindings if b.annotation or not _is_none(b.node)]
        return bool(values) and all(matches(b) for b in values)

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


def _is_none(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_set(binding: Binding) -> bool:
    match binding.node:
        case ast.Set() | ast.SetComp() | ast.Call(func=ast.Name(id="set" | "frozenset")):
            return True
    return _is_annotated(binding, SET_TYPES)


def _is_dict(binding: Binding) -> bool:
    match binding.node:
        case ast.Dict() | ast.DictComp() | ast.Call(func=ast.Name(id="dict" | "defaultdict")):
            return True
    return _is_annotated(binding, DICT_TYPES)


def _is_annotated(binding: Binding, types: set[str]) -> bool:
    annotation = binding.annotation
    if isinstance(annotation, ast.Subscript):
        annotation = annotation.value
    name = getattr(annotation, "attr", None) or getattr(annotation, "id", None)
    return name in types
