"""Finds the tables that a SQLAlchemy statement uses (P04).

A clause such as `.where(Order.sku == Stock.sku)` can read more tables than the
statement names. Clauses are therefore checked completely: anything that might
hide another table makes the statement unclear.
"""

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from modushift_python.project import Project
from modushift_python.scopes import VALUE, Binding, Blocks, Scope, reaching, visible

OPERATIONS = {
    f"{package}.{name}": name
    for package in ("sqlalchemy", "sqlalchemy.future", "sqlalchemy.sql", "sqlalchemy.sql.expression")
    for name in ("select", "insert", "update", "delete")
}

# Methods whose arguments decide which rows or columns are used. An argument
# without a model may be a condition that was built elsewhere.
EXPRESSION_METHODS = {
    "where", "filter", "having", "order_by", "group_by", "distinct", "returning", "select_from",
}  # fmt: skip
# Methods that take plain values.
VALUE_METHODS = {"filter_by", "limit", "offset", "values", "with_for_update"}
# Methods that name tables, with the number of tables.
JOIN_METHODS = {"join": 1, "outerjoin": 1, "join_from": 2, "outerjoin_from": 2}
CLAUSE_METHODS = EXPRESSION_METHODS | VALUE_METHODS | JOIN_METHODS.keys()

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


def is_class_name(dotted: str) -> bool:
    return bool(CLASS_NAME.fullmatch(dotted.rpartition(".")[2]))


def split_chain(statement: ast.expr) -> tuple[ast.expr, list[ast.Call]]:
    """Split `select(X).where(...)` into `select(X)` and its clause calls.

    The first part may also be a variable, as in `statement.where(...)`.
    """
    clauses: list[ast.Call] = []
    while (
        isinstance(statement, ast.Call)
        and isinstance(statement.func, ast.Attribute)
        and statement.func.attr in CLAUSE_METHODS
        and isinstance(statement.func.value, ast.Call | ast.Name)
    ):
        clauses.append(statement)
        statement = statement.func.value
    return statement, clauses


@dataclass
class Statement:
    """Collects what a statement may do, over all assignments that can reach it."""

    project: Project
    resolve: Resolve
    operations: set[tuple[str, str]] = field(default_factory=set)  # (operation, table)
    clause_tables: set[str] = field(default_factory=set)
    unknown: set[str] = field(default_factory=set)
    _recognized: bool = False
    _needs_table: bool = False
    _seen: set[Binding] = field(default_factory=set)

    def extra_tables(self) -> set[str]:
        """Return the tables that only clauses refer to.

        Without a recognized operation they might be written instead of read.
        """
        if not self._recognized:
            return set()
        return self.clause_tables - {table for _, table in self.operations}

    def add(self, expr: ast.expr, scope: Scope, seq: int, blocks: Blocks) -> None:
        # A list instead of recursion: statements can be extended many times.
        pending = [(expr, scope, seq, blocks)]
        while pending:
            expr, scope, seq, blocks = pending.pop()
            base, chain = split_chain(expr)
            if isinstance(base, ast.Name):
                pending += self._assignments(base.id, scope, seq, blocks)
            elif not self._operation(base, scope, seq):
                self.unknown.add("DYNAMIC_SQL")
                continue
            clauses = Clauses(self.project, self.resolve, scope, seq)
            for clause in chain:
                clauses.add(clause)
            self.clause_tables |= clauses.tables
            if clauses.unclear:
                self.unknown.add("DYNAMIC_SQL")
        if self._needs_table and not (self.operations or self.clause_tables or self.unknown):
            self.unknown.add("UNKNOWN_MODEL")

    def _operation(self, base: ast.expr, scope: Scope, seq: int) -> bool:
        """Record `select(Model)` and its siblings. Return False for anything else."""
        if not isinstance(base, ast.Call):
            return False
        operation = OPERATIONS.get(self.resolve(base.func, scope, seq)[0] or "")
        if not operation:
            return False
        self._recognized = True
        if operation == "select":
            tables = self._columns(base.args, scope, seq)
        else:
            tables = {self.project.table_of(self.resolve(a, scope, seq)[0]) for a in base.args}
            if not tables or "" in tables:
                self.unknown.add("UNKNOWN_MODEL")
        self.operations |= {(operation, table) for table in tables if table}
        return True

    def _columns(self, arguments: list[ast.expr], scope: Scope, seq: int) -> set[str]:
        """Return the tables of the models and columns that a select names."""
        columns = Clauses(self.project, self.resolve, scope, seq)
        for argument in arguments:
            columns.expression(argument)
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                columns.unclear = True  # raw SQL in old versions
        if columns.unclear:
            self.unknown.add("UNKNOWN_MODEL")
        # `select(1)` reads nothing, but `select(func.count())` needs a source.
        self._needs_table |= not arguments or columns.calls_database
        return columns.tables

    def _assignments(self, name: str, scope: Scope, seq: int, blocks: Blocks) -> list:
        """Return the values that a variable of the same function may hold."""
        owner, _ = next(visible(scope, name, seq), (None, []))
        found = []
        if owner is not None and owner is scope.enclosing():
            found = reaching(owner.bindings[name], seq, blocks)
        values = []
        for binding in found:
            if isinstance(binding.node, ast.Constant) and binding.node.value is None:
                continue  # a placeholder, executing it would fail
            if binding.blocks is None or not isinstance(binding.node, ast.expr):
                self.unknown.add("DYNAMIC_SQL")
            elif binding not in self._seen:
                self._seen.add(binding)
                values.append((binding.node, owner, binding.seq, binding.blocks))
        if not found:
            self.unknown.add("DYNAMIC_SQL")
        return values


@dataclass
class Clauses:
    """Collects tables from clause arguments, evaluated at one place in a file."""

    project: Project
    resolve: Resolve
    scope: Scope
    seq: int
    tables: set[str] = field(default_factory=set)
    unclear: bool = False
    calls_database: bool = False  # with a function of the database, such as `count`

    def add(self, clause: ast.Call) -> None:
        if clause.func.attr in JOIN_METHODS:
            self._join(clause)
            return
        checked = clause.func.attr in EXPRESSION_METHODS
        for argument in (*clause.args, *(k.value for k in clause.keywords)):
            if checked:
                self.expression(argument)
            else:
                self._visit(argument)

    def _join(self, clause: ast.Call) -> None:
        count = JOIN_METHODS[clause.func.attr]
        sources, conditions = clause.args[:count], clause.args[count:]
        for keyword in clause.keywords:
            if keyword.arg in ("from_", "target"):
                sources.append(keyword.value)
            elif keyword.arg == "onclause":
                conditions.append(keyword.value)
            else:
                self.unclear |= keyword.arg is None  # `**options`
                self._visit(keyword.value)
        self.unclear |= len(sources) != count
        for source in sources:
            if not self._is_relationship(source):
                self.unclear |= not self.project.table_of(self._dotted(source))
                self._visit(source)
        for condition in conditions:
            if not self._is_relationship(condition):
                # A model attribute alone is a relationship of an unknown kind.
                self.unclear |= self._is_model(self._dotted(condition))
                self.expression(condition)

    def _is_relationship(self, expr: ast.expr) -> bool:
        """Record both tables of a relationship such as `Order.items`, if it is one."""
        dotted = self._dotted(expr)
        table = self.project.related_table(dotted)
        if table:
            owner, _ = self.project.class_of(dotted)
            self.tables |= {owner.table, table}
        return bool(table)

    def expression(self, expr: ast.expr) -> None:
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
            self.expression(operand)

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
            is_function = dotted.startswith("sqlalchemy.func.")
            self.calls_database |= is_function
            self.unclear |= not (
                dotted in SAFE_FUNCTIONS
                or is_function
                or SQL_TYPE.fullmatch(dotted)
            )
        elif not self.project.module_of(dotted):
            # A class outside the scan may be a mapped model.
            names = dotted.split(".")[1:]
            self.unclear |= not called and any(CLASS_NAME.fullmatch(n) for n in names)
        elif found := self.project.class_of(dotted):
            export, attributes = found
            if export.table:
                self.tables.add(export.table)
                # `Order.items == None` queries the table behind the relationship.
                self.unclear |= bool(attributes) and attributes[0] in export.relationships
            else:
                self.unclear |= not export.is_enum
        else:
            export = self.project.lookup(dotted)
            self.unclear |= export is None or export.ambiguous or bool(export.targets)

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
