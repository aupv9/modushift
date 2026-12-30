"""Lexical scopes and name bindings of one source file.

Nothing here imports or runs the analyzed code.
"""

import ast
from dataclasses import dataclass, field, replace
from typing import NamedTuple

# Binding kinds.
IMPORT = "import"  # `target` is the dotted name that was imported
FUNCTION = "function"
CLASS = "class"
VALUE = "value"  # any other binding, `node` is the assigned expression if simple


class Block(NamedTuple):
    """Code inside a function that may be skipped, or repeated if it is a loop."""

    id: int
    loop: bool = False


Blocks = tuple[Block, ...]  # from the outermost block in


@dataclass(frozen=True, eq=False)
class Binding:
    kind: str
    seq: int  # evaluation order within the file
    target: str = ""
    node: ast.AST | None = None
    annotation: ast.expr | None = None
    blocks: Blocks | None = ()  # None if another function binds the name


@dataclass(eq=False)
class Scope:
    kind: str  # "module", "function", "class" or "comprehension"
    parent: "Scope | None" = None
    bindings: dict[str, list[Binding]] = field(default_factory=dict)
    globals: set[str] = field(default_factory=set)
    nonlocals: set[str] = field(default_factory=set)

    def bind(self, name: str, binding: Binding) -> None:
        owner = self._owner(name)
        if owner is not self:
            binding = replace(binding, blocks=None)
        owner.bindings.setdefault(name, []).append(binding)

    def _owner(self, name: str) -> "Scope":
        if name in self.globals:
            scope = self
            while scope.parent:
                scope = scope.parent
            return scope
        if name in self.nonlocals:
            functions = []
            scope = self.parent
            while scope:
                if scope.kind == "function":
                    functions.append(scope)
                scope = scope.parent
            # The outer assignment may only follow later in the file.
            nearest = functions[0] if functions else self
            return next((f for f in functions if name in f.bindings), nearest)
        return self

    def enclosing(self) -> "Scope":
        """Return the scope that runs this code, looking through comprehensions."""
        scope = self
        while scope.kind == "comprehension" and scope.parent:
            scope = scope.parent
        return scope


@dataclass(frozen=True)
class Transaction:
    """An open ``with NAME.begin()`` block."""

    session: str
    seq: int
    scope: Scope | None  # the scope that binds the session name


@dataclass(frozen=True)
class CallSite:
    node: ast.Call
    scope: Scope
    seq: int
    transactions: tuple[Transaction, ...]
    blocks: Blocks


@dataclass(frozen=True)
class ImportSite:
    """One imported name. `target` is empty for relative and star imports."""

    line: int
    target: str
    package: str  # module part of a from-import, else the imported module
    unsupported: bool = False


def visible(scope: Scope, name: str, seq: int):
    """Yield (scope, bindings that may be in effect) from the innermost scope out."""
    current: Scope | None = scope
    # Code in nested functions runs later, so there every outer binding counts.
    immediate = True
    while current:
        if current.kind != "class" or current is scope:
            found = current.bindings.get(name)
            if found:
                earlier = [b for b in found if b.seq < seq] if immediate else found
                yield current, earlier or found
        if current.kind == "function":
            immediate = False
        current = current.parent


def reaching(bindings: list[Binding], seq: int, blocks: Blocks) -> list[Binding]:
    """Return the bindings of one scope whose value may be in effect at a place."""
    local = [b for b in bindings if b.blocks is not None]
    earlier = [b for b in local if b.seq < seq]
    # The last unconditional assignment replaces everything before it.
    certain = [b for b in earlier if b.blocks == blocks[: len(b.blocks)]]
    start = certain[-1] if certain else None
    found = [b for b in earlier if not start or b.seq >= start.seq]
    for binding in local:
        # A later assignment counts if a loop leads back here without passing `start`.
        loops = {b for b in binding.blocks if b.loop} & set(blocks)
        if binding.seq > seq and loops - set(start.blocks if start else ()):
            found.append(binding)
    return found + [b for b in bindings if b.blocks is None]


class FileScopes(ast.NodeVisitor):
    """Collects bindings, calls, imports and decorated functions."""

    def __init__(self, tree: ast.Module) -> None:
        self.module = Scope("module")
        self.calls: list[CallSite] = []
        self.imports: list[ImportSite] = []
        self.functions: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, Scope, int]] = []
        self._scope = self.module
        self._seq = 0
        self._transactions: tuple[Transaction, ...] = ()
        self._blocks: Blocks = ()
        self.visit(tree)

    def _next(self) -> int:
        self._seq += 1
        return self._seq

    def _bind(self, name: str, kind: str = VALUE, **data) -> None:
        self._scope.bind(name, Binding(kind, self._next(), blocks=self._blocks, **data))

    def _block(self, nodes, loop: bool = False) -> None:
        """Visit nodes that may be skipped or repeated."""
        outer = self._blocks
        self._blocks += (Block(self._next(), loop),)
        self._visit_all(nodes)
        self._blocks = outer

    def _visit_all(self, nodes) -> None:
        for node in nodes:
            if node is not None:
                self.visit(node)

    # Names

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load):
            self._bind(node.id)

    def visit_Global(self, node: ast.Global) -> None:
        if self._scope.kind == "function":
            self._scope.globals.update(node.names)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self._scope.nonlocals.update(node.names)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.partition(".")[0]
            self.imports.append(ImportSite(node.lineno, alias.name, alias.name))
            self._bind(alias.asname or root, IMPORT, target=alias.name if alias.asname else root)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            if node.level or alias.name == "*":
                package = "" if node.level else node.module
                self.imports.append(ImportSite(node.lineno, "", package, unsupported=True))
                if alias.name != "*":
                    self._bind(name)
            else:
                target = f"{node.module}.{alias.name}"
                self.imports.append(ImportSite(node.lineno, target, node.module))
                self._bind(name, IMPORT, target=target)

    # Assignments: the value is evaluated before the target is bound.

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._bind(target.id, node=node.value)
            else:
                self.visit(target)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is None:
            return  # declares a type without binding a value
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            self._bind(node.target.id, node=node.value, annotation=node.annotation)
        else:
            self.visit(node.target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._visit_all((node.value, node.target))

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        # The expression around it may skip the assignment, as in `a and (b := c)`.
        blocks = (*self._blocks, Block(self._next()))
        binding = Binding(VALUE, self._next(), node=node.value, blocks=blocks)
        self._scope.enclosing().bind(node.target.id, binding)

    def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
        self.visit(node.iter)
        self._block((node.target, *node.body), loop=True)
        self._block(node.orelse)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self._block((node.test, *node.body), loop=True)
        self._block(node.orelse)

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        self._block(node.body)
        self._block(node.orelse)

    def visit_Try(self, node: ast.Try | ast.TryStar) -> None:
        for nodes in (node.body, *([handler] for handler in node.handlers), node.orelse):
            self._block(nodes)
        self._visit_all(node.finalbody)

    visit_TryStar = visit_Try

    def visit_Match(self, node: ast.Match) -> None:
        self.visit(node.subject)
        for case in node.cases:
            self._block((case,))

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self._visit_all((node.type,))
        if node.name:
            self._bind(node.name)
        self._visit_all(node.body)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        self._visit_all((node.pattern,))
        if node.name:
            self._bind(node.name)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self._bind(node.name)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        self.generic_visit(node)
        if node.rest:
            self._bind(node.rest)

    # Transactions

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        outer = self._transactions
        for item in node.items:
            self._visit_all((item.context_expr, item.optional_vars))
            match item.context_expr:
                case ast.Call(func=ast.Attribute(value=ast.Name(id=session), attr="begin")):
                    seq = self._next()
                    owner = next((s for s, _ in visible(self._scope, session, seq)), None)
                    self._transactions += (Transaction(session, seq, owner),)
        self._block(node.body)  # a context manager may swallow an exception halfway
        self._transactions = outer

    visit_AsyncWith = visit_With

    # Nested scopes

    def _nested(self, kind: str, nodes, arguments: ast.arguments | None = None) -> None:
        """Visit nodes in a new scope. Its transactions do not leak in or out."""
        outer, transactions, blocks = self._scope, self._transactions, self._blocks
        self._scope = Scope(kind, outer)
        if kind != "comprehension":
            self._transactions = ()
            self._blocks = ()
        if arguments:
            a = arguments
            for arg in (*a.posonlyargs, *a.args, a.vararg, *a.kwonlyargs, a.kwarg):
                if arg:
                    self._bind(arg.arg, annotation=arg.annotation)
        self._visit_all(nodes)
        self._scope, self._transactions, self._blocks = outer, transactions, blocks

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._visit_all(node.decorator_list)
        self.functions.append((node, self._scope, self._next()))
        self._visit_all((*node.args.defaults, *node.args.kw_defaults))
        self._bind(node.name, FUNCTION, node=node)
        self._nested("function", node.body, node.args)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._visit_all((*node.args.defaults, *node.args.kw_defaults))
        self._nested("function", (node.body,), node.args)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_all((*node.decorator_list, *node.bases, *node.keywords))
        self._nested("class", node.body)
        self._bind(node.name, CLASS, node=node)

    def _comprehension(self, node) -> None:
        parts = [p for g in node.generators for p in (g.iter, g.target, *g.ifs)]
        if isinstance(node, ast.DictComp):
            parts += [node.key, node.value]
        else:
            parts.append(node.elt)
        self._nested("comprehension", parts)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comprehension

    # Calls

    def visit_Call(self, node: ast.Call) -> None:
        self.generic_visit(node)
        self.calls.append(
            CallSite(node, self._scope, self._next(), self._transactions, self._blocks)
        )
