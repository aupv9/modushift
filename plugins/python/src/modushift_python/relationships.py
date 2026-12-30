"""Finds which class a relationship of a mapped class leads to.

Only `name = relationship(...)` in a class body counts, with a class, a class
name or a `Mapped[...]` annotation as its target.
"""

import ast
from dataclasses import dataclass

from modushift_python.scopes import CLASS, IMPORT, FileScopes, dotted_name

FUNCTIONS = {"sqlalchemy.orm.relationship", "sqlalchemy.orm.relationships.relationship"}
# These bring in an association table.
ASSOCIATION = {"secondary", "secondaryjoin", None}  # None stands for `**options`
WRAPPERS = {
    "Mapped", "DynamicMapped", "WriteOnlyMapped", "Optional", "Union",
    "list", "List", "set", "Set", "Sequence", "Collection",
}  # fmt: skip


@dataclass(frozen=True)
class Target:
    """A class, given by its import or else by the name it is registered with."""

    class_name: str
    module: str = ""  # dotted name that is imported or defined in the file
    attributes: tuple[str, ...] = ()


def find_relationships(
    node: ast.ClassDef, scopes: FileScopes, file: str
) -> dict[str, Target | None]:
    """Map every relationship to its target, or to None if that is unclear."""
    found: dict[str, Target | None] = {}
    for statement in node.body:
        match statement:
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                annotation = None
            case ast.AnnAssign(target=ast.Name(id=name), value=value, annotation=annotation):
                pass
            case _:
                continue
        if name in found:
            found[name] = None
        elif isinstance(value, ast.Call) and _is_relationship(value, scopes, file):
            found[name] = _target(value, annotation, scopes, file)
    return found


def _is_relationship(call: ast.Call, scopes: FileScopes, file: str) -> bool:
    function = _lookup(call.func, scopes, file)
    return bool(function) and ".".join((function.module, *function.attributes)) in FUNCTIONS


def _target(
    call: ast.Call, annotation: ast.expr | None, scopes: FileScopes, file: str
) -> Target | None:
    if len(call.args) > 1 or any(k.arg in ASSOCIATION for k in call.keywords):
        return None
    options = {k.arg: k.value for k in call.keywords}
    argument = call.args[0] if call.args else options.get("argument")
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return Target(argument.value.rpartition(".")[2])
    if argument:
        return _lookup(argument, scopes, file)
    names = _classes(annotation) if annotation else []
    if len(names) != 1:
        return None
    return _lookup(names[0], scopes, file) or Target(dotted_name(names[0]).rpartition(".")[2])


def _lookup(expr: ast.expr, scopes: FileScopes, file: str) -> Target | None:
    """Resolve a name or attribute chain in the scope of the file."""
    first, *attributes = dotted_name(expr).split(".")
    bindings = scopes.module.bindings.get(first, [])
    sources = {
        b.target if b.kind == IMPORT else f"{file}.{first}" if b.kind == CLASS else ""
        for b in bindings
    }
    source = sources.pop() if len(sources) == 1 else ""
    return Target([first, *attributes][-1], source, tuple(attributes)) if source else None


def _classes(annotation: ast.expr) -> list[ast.expr]:
    """Return the names in `Mapped[list["Item"]]` that are not wrappers."""
    match annotation:
        case ast.Constant(value=str() as text):
            try:
                return _classes(ast.parse(text, mode="eval").body)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                return []
        case ast.Name() | ast.Attribute():
            is_wrapper = dotted_name(annotation).rpartition(".")[2] in WRAPPERS
            return [] if is_wrapper else [annotation]
    return [name for child in ast.iter_child_nodes(annotation) for name in _classes(child)]
