"""What is known about the scanned project before edges are resolved."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from modushift_python.relationships import Target
from modushift_python.scopes import CLASS, IMPORT, VALUE

MAX_RE_EXPORTS = 20
AMBIGUOUS = "?"  # part of a dotted name that can mean two things


@dataclass(frozen=True)
class Export:
    """A top-level name as seen from other files."""

    kind: str
    table: str = ""  # for classes that are mapped models
    has_methods: bool = False
    is_enum: bool = False
    relationships: dict[str, Target | None] = field(default_factory=dict)
    targets: frozenset[str] = frozenset()  # what the name, or its first part, may import
    ambiguous: bool = False

    @property
    def target(self) -> str:
        """The dotted name behind a re-export, if there is exactly one."""
        return next(iter(self.targets)) if self.kind == IMPORT and len(self.targets) == 1 else ""


@dataclass
class Project:
    dirs: dict[str, str]  # dotted directory to module ID
    files: dict[str, dict[str, Export] | None] = field(default_factory=dict)  # None if unparsed
    packages: set[str] = field(default_factory=set)
    _registry: dict[str, list[str]] | None = None  # class name to tables

    def module_of(self, dotted: str) -> str | None:
        """Return the configured module that contains a dotted name."""
        return next((self.dirs[p] for p in prefixes(dotted) if p in self.dirs), None)

    def resolve(self, target: str, attributes: Iterable[str] = ()) -> str:
        """Return the defining name of an import target and attributes read from it."""
        name = self._origin(target)
        for attribute in attributes:
            name = self._origin(f"{name}.{attribute}")
        return name

    def _origin(self, dotted: str) -> str:
        """Follow re-exports to the place that defines a name."""
        for _ in range(MAX_RE_EXPORTS):
            target = self._imported_from(dotted)
            if not target or target == dotted:
                break
            dotted = target
        return dotted

    def _imported_from(self, dotted: str) -> str:
        """Follow one re-export. Return an empty string if there is none."""
        package, _, name = dotted.rpartition(".")
        export = (self.files.get(package) or {}).get(name)
        if not export or export.target == dotted:
            return ""
        if dotted in self.files and not export.target.startswith(f"{dotted}."):
            # The package binds the name of a submodule. Which one is in effect
            # depends on what was imported first. Only `from .name import name`
            # is certain to load the submodule before it binds the name.
            return f"{package}.{AMBIGUOUS}.{name}"
        return export.target

    def modules_behind(self, target: str, attributes: Iterable[str] = ()) -> set[str]:
        """Return every configured module that may define a name.

        The result contains an empty string if it could be any module.
        """
        found, seen = set(), set()
        pending = [self.resolve(target, attributes)]
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            if module := self.module_of(name):
                found.add(module)
                export = self.lookup(name)
                if export and export.ambiguous:
                    found.add("")
                pending += [self.resolve(t) for t in export.targets] if export else []
        return found

    def lookup(self, dotted: str) -> Export | None:
        """Describe an internal name, or return None if it cannot be resolved."""
        if AMBIGUOUS in dotted:
            return Export(VALUE, ambiguous=True)
        for prefix in prefixes(dotted):
            rest = dotted[len(prefix) + 1 :].split(".") if prefix != dotted else []
            if prefix in self.files:
                exports = self.files[prefix]
                if exports is None:
                    return None
                if not rest:
                    return Export("module")
                export = exports.get(rest[0])
                return Export(VALUE, targets=export.targets) if export and len(rest) > 1 else export
            if prefix in self.packages:
                return None if rest else Export("module")
        return None

    def table_of(self, dotted: str | None) -> str:
        """Return the table of a mapped class, or an empty string (P03)."""
        export = self.lookup(dotted) if dotted and self.module_of(dotted) else None
        return export.table if export else ""

    def related_table(self, dotted: str | None) -> str:
        """Return the table behind a relationship such as `module.Order.items`."""
        found = self.class_of(dotted) if dotted else None
        if not found or len(found[1]) != 1:
            return ""
        target = found[0].relationships.get(found[1][0])
        if not target:
            return ""
        if target.module:
            return self.table_of(self.resolve(target.module, target.attributes))
        # SQLAlchemy finds classes by name too, and rejects ambiguous names.
        if self._registry is None:
            self._registry = {}
            for exports in self.files.values():
                for name, export in (exports or {}).items():
                    if export.table:
                        self._registry.setdefault(name, []).append(export.table)
        tables = self._registry.get(target.class_name, [])
        return tables[0] if len(tables) == 1 else ""

    def class_of(self, dotted: str) -> tuple[Export, list[str]] | None:
        """Split `module.Class.a.b` into the class and its attributes."""
        for prefix in prefixes(dotted):
            export = self.lookup(prefix)
            if export and export.kind == CLASS:
                return export, dotted[len(prefix) + 1 :].split(".") if prefix != dotted else []
        return None


def prefixes(dotted: str) -> Iterator[str]:
    """Yield the name itself, then each parent package."""
    while dotted:
        yield dotted
        dotted = dotted.rpartition(".")[0]
