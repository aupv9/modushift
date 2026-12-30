"""What is known about the scanned project before edges are resolved."""

from collections.abc import Iterator
from dataclasses import dataclass, field

from modushift_python.scopes import CLASS, VALUE


@dataclass(frozen=True)
class Export:
    """A top-level name as seen from other files."""

    kind: str
    table: str = ""  # for classes that are mapped models
    has_methods: bool = False
    is_enum: bool = False


@dataclass
class Project:
    dirs: dict[str, str]  # dotted directory to module ID
    files: dict[str, dict[str, Export] | None] = field(default_factory=dict)  # None if unparsed
    packages: set[str] = field(default_factory=set)

    def module_of(self, dotted: str) -> str | None:
        """Return the configured module that contains a dotted name."""
        return next((self.dirs[p] for p in prefixes(dotted) if p in self.dirs), None)

    def lookup(self, dotted: str) -> Export | None:
        """Describe an internal name, or return None if it cannot be resolved."""
        for prefix in prefixes(dotted):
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

    def table_of(self, dotted: str | None) -> str:
        """Return the table of a mapped class, or an empty string (P03)."""
        export = self.lookup(dotted) if dotted and self.module_of(dotted) else None
        return export.table if export else ""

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
