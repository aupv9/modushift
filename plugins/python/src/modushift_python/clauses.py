"""Finds the tables that the clauses of a SQLAlchemy statement refer to (P04).

A clause such as `.where(Order.sku == Stock.sku)` can read more tables than the
statement names. Clauses are therefore checked completely: anything that might
hide another table makes the statement unclear.
"""

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from modushift_python.project import Project
from modushift_python.scopes import IMPORT, VALUE, Scope, visible

# Methods whose arguments decide which rows or columns are used. An argument
# without a model may be a condition that was built elsewhere.
EXPRESSION_METHODS = {
    "where", "filter", "having", "order_by", "group_by", "distinct", "returning",
}  # fmt: skip
# Methods that take plain values.
VALUE_METHODS = {"filter_by", "limit", "offset", "values", "with_for_update"}
CLAUSE_METHODS = EXPRESSION_METHODS | VALUE_METHODS

CONNECTIVES = {"sqlalchemy.and_", "sqlalchemy.or_", "sqlalchemy.not_"}
# Everything else in SQLAlchemy may introduce a table, for example `aliased`,
# `exists`, `select`, `table` and `text`.
SAFE_FUNCTIONS = CONNECTIVES | {
    f"sqlalchemy.{name}"
    for name in (
        "asc", "between", "case", "cast", "desc", "distinct", "extract", "false", "literal",
        "null", "nulls_first", "nulls_last", "nullsfirst", "nullslast", "true", "tuple_",
    )
}  # fmt: skip
SQL_PACKAGE = re.compile(r"^sqlalchemy\.sql\.(expression\.)?")
SQL_TYPE = re.compile(r"sqlalchemy\.(types\.)?[A-Z]\w*")
CLASS_NAME = re.compile(r"[A-Z]\w*[a-z]\w*")

MEMBERSHIP = {"in_", "not_in", "notin_"}
COLLECTIONS = {"list", "tuple", "set", "sorted", "frozenset"}

Resolve = Callable[[ast.expr, Scope, int], tuple[str | None, bool]]


def split_chain(statement: ast.expr) -> tuple[ast.expr, list[ast.Call]]:
    """Split `select(X).where(...)` into `select(X)` and its clause calls."""
    clauses: list[ast.Call] = []
    while (
        isinstance(statement, ast.Call)
        and isinstance(statement.func, ast.Attribute)
        and statement.func.attr in CLAUSE_METHODS
        and isinstance(statement.func.value, ast.Call)
    ):
        clauses.append(statement)
        statement = statement.func.value
    return statement, clauses


@dataclass
class Clauses:
    """Collects tables from clause arguments, evaluated at one place in a file."""

    project: Project
    resolve: Resolve
    scope: Scope
    seq: int
    tables: set[str] = field(default_factory=set)
    unclear: bool = False

    def add(self, clause: ast.Call) -> None:
        checked = clause.func.attr in EXPRESSION_METHODS
        for argument in (*clause.args, *(k.value for k in clause.keywords)):
            if checked:
                self._expression(argument)
            else:
                self._visit(argument)

    def _expression(self, expr: ast.expr) -> None:
        """Check each operand of AND, OR and NOT on its own."""
        match expr:
            case ast.BinOp(left=left, op=ast.BitAnd() | ast.BitOr(), right=right):
                operands = [left, right]
            case ast.UnaryOp(operand=operand):
                operands = [operand]
            case ast.IfExp(test=test, body=body, orelse=orelse):
                self._visit(test)
                operands = [body, orelse]
            case ast.Call(func=func, args=args) if self._dotted(func) in CONNECTIVES:
                operands = args
            case _:
                operands = []
                if not self._is_recognizable(expr):
                    self.unclear = True
                self._visit(expr)
        for operand in operands:
            self._expression(operand)

    def _is_recognizable(self, expr: ast.expr) -> bool:
        """A condition must mention a model, or contain no local names at all."""
        nodes = [n for n in ast.walk(expr) if isinstance(n, ast.Name | ast.Attribute)]
        if any(self._is_model(self._dotted(n)) for n in nodes):
            return True
        names = [self._dotted(n) or "" for n in nodes if isinstance(n, ast.Name)]
        return all(name.partition(".")[0] == "sqlalchemy" for name in names)

    def _is_model(self, dotted: str | None) -> bool:
        found = self.project.class_of(dotted) if dotted else None
        return bool(found and found[0].table)

    def _visit(self, node: ast.AST) -> None:
        match node:
            case ast.Await():
                return  # a separate query, whose result is a plain value here
            case ast.Lambda():
                self.unclear = True
            case ast.Name() | ast.Attribute():
                self._reference(node, called=False)
            case ast.Call(func=func):
                self._call(node, func)
            case _:
                for child in ast.iter_child_nodes(node):
                    self._visit(child)

    def _call(self, node: ast.Call, func: ast.expr) -> None:
        if isinstance(func, ast.Attribute):
            # `any` and `has` query the table behind a relationship.
            self.unclear |= func.attr in ("any", "has")
            if func.attr in MEMBERSHIP:
                self.unclear |= any(self._may_be_subquery(a) for a in node.args)
        if isinstance(func, ast.Name | ast.Attribute):
            self._reference(func, called=True)
        else:
            self._visit(func)
        for argument in (*node.args, *(k.value for k in node.keywords)):
            self._visit(argument)

    def _may_be_subquery(self, expr: ast.expr) -> bool:
        match expr:
            case ast.Call(func=ast.Name(id=name)) if name in COLLECTIONS:
                return False
        return isinstance(expr, ast.Call)

    def _reference(self, expr: ast.Name | ast.Attribute, called: bool) -> None:
        root: ast.expr = expr
        inner: list[str] = []  # attributes that are followed by another one
        while isinstance(root, ast.Attribute):
            root = root.value
            if isinstance(root, ast.Attribute):
                inner.append(root.attr)
        if not isinstance(root, ast.Name):
            self._visit(root)
            return
        dotted, shadowed = self.resolve(expr, self.scope, self.seq)
        self.unclear |= shadowed
        if not self._is_model(dotted):
            # `x.c.id` is a column of a table, alias or subquery.
            self.unclear |= "c" in inner or "columns" in inner
        if dotted is None:
            self.unclear |= self._may_hold_sql(root.id)
        elif dotted.startswith("sqlalchemy."):
            dotted = SQL_PACKAGE.sub("sqlalchemy.", dotted)
            self.unclear |= not (
                dotted in SAFE_FUNCTIONS
                or dotted.startswith("sqlalchemy.func.")
                or SQL_TYPE.fullmatch(dotted)
            )
        elif not self.project.module_of(dotted):
            # A class outside the scan may be a mapped model.
            names = dotted.split(".")[1:]
            self.unclear |= not called and any(CLASS_NAME.fullmatch(n) for n in names)
        elif found := self.project.class_of(dotted):
            export, _ = found
            if export.table:
                self.tables.add(export.table)
            else:
                self.unclear |= not export.is_enum
        else:
            export = self.project.lookup(dotted)
            self.unclear |= export is None or export.kind == IMPORT

    def _may_hold_sql(self, name: str) -> bool:
        """Whether a variable may hold a statement, alias or column."""
        owner, bindings = next(visible(self.scope, name, self.seq), (self.scope, []))
        return any(
            b.kind != VALUE
            or (isinstance(b.node, ast.expr) and self._is_sql(b.node, owner, b.seq))
            for b in bindings
        )

    def _is_sql(self, value: ast.expr, scope: Scope, seq: int) -> bool:
        # Find the attribute chain that the value starts with: `Order.id` in
        # `Order.id.label("x")`, or `select` in `select(Order).subquery()`.
        start = node = value
        while not isinstance(node, ast.Name):
            if isinstance(node, ast.Call):
                start = node = node.func
            elif isinstance(node, ast.Attribute):
                node = node.value
            else:
                return False
        dotted = self.resolve(start, scope, seq)[0] or ""
        if dotted.partition(".")[0] == "sqlalchemy":
            return True
        found = self.project.class_of(dotted)
        # `Order(...)` is a plain instance, unlike `Order` and `Order.id`.
        return bool(found and found[0].table and (found[1] or start is value))

    def _dotted(self, expr: ast.expr) -> str | None:
        return self.resolve(expr, self.scope, self.seq)[0]
