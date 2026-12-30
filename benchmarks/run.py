"""Measures `modushift scan` on a generated project of 100,000 lines.

See README.md in this directory for the procedure. Needs only the standard library.
"""

import argparse
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

LINES = 100_000
MODULES = 20
MAX_P95_SECONDS = 60
MAX_RSS_MIB = 1024
ARTIFACTS = ("report.json", "report.md")

MODELS = """\
from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.db import Base


class Record(Base):
    __tablename__ = "{module}"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    total: Mapped[int]
    lines: Mapped[list["{line}"]] = relationship(back_populates="record")


class {line}(Base):
    __tablename__ = "{module}_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey("{module}.id"))
    record: Mapped[Record] = relationship(back_populates="lines")
"""

HEADER = """\
\"\"\"Generated service {file} of {module}.\"\"\"

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update

from core.db import get_session
from {next} import reserve as reserve_next

from .models import {line}, Record

router = APIRouter()


class Repository:
    def __init__(self, db):
        self.db = db
        self.seen = set()
"""

# One unit mixes supported patterns, unknowns and plain code.
UNIT = """\

    async def find_{i}(self, name, limit, only_large=False):
        stmt = select(Record).where(Record.name == name).order_by(Record.id)
        if only_large:
            stmt = stmt.where(Record.total > {i})
        rows = (await self.db.scalars(stmt.limit(limit))).all()
        self.seen.add(name)
        return [row for row in rows if row.total >= limit]

    async def count_{i}(self, name):
        stmt = select(func.count({line}.id)).join({line}.record).where(Record.name == name)
        return await self.db.scalar(stmt)

    async def load_{i}(self, record_id, conditions):
        record = await self.db.get(Record, record_id)
        other = await self.db.execute(select(Record).where(*conditions))
        return record or other.scalar()


def summarize_{i}(rows, rate=1.5, currency="VND"):
    totals = {{}}
    for index, row in enumerate(rows):
        key = (row.name.strip().lower(), index % {i} if index else 0)
        amount = row.total * rate - (index / 2 if row.total > 100 else 0)
        totals[key] = totals.get(key, 0) + max(amount, 0)
        if totals[key] > 1_000_000:
            raise ValueError(f"total of {{key[0]}} is too large: {{totals[key]:.2f}} {{currency}}")
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return [{{"name": name, "slot": slot, "total": total}} for (name, slot), total in ordered]


@router.post("/{module}/{file}/{i}")
async def create_{i}(payload: dict, db=Depends(get_session)):
    async with db.begin():
        record = Record(name=payload["name"], total=payload["total"])
        db.add(record)
        await db.execute(update(Record).where(Record.id == payload["id"]).values(total={i}))
        await reserve_next(db, payload["id"])
    return summarize_{i}([record])


class Repository{i}(Repository):
    \"\"\"Groups the queries of the next unit.\"\"\"
"""

FOOTER = """\

    limit = 10
"""


def generate(root: Path) -> int:
    """Write the project and its configuration. Return the number of lines."""
    names = [f"module_{i:02}" for i in range(MODULES)]
    written = 0

    def write(path: Path, text: str) -> None:
        nonlocal written
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written += text.count("\n")

    for number, module in enumerate(names):
        budget = LINES * (number + 1) // MODULES
        values = {
            "module": module,
            "next": names[(number + 1) % MODULES],
            "line": f"Line{number:02}",
        }
        write(root / module / "__init__.py", "from .service import reserve\n")
        write(root / module / "models.py", MODELS.format(**values))
        reserve = "async def reserve(db, record_id):\n    return await db.get(Record, record_id)\n"
        write(root / module / "service.py", f"from .models import Record\n\n\n{reserve}")
        file = 0
        while written < budget:
            header = HEADER.format(file=file, **values)
            units = [UNIT.format(i=i, file=file, **values) for i in range(1, 6)]
            text = "".join((header, *units, FOOTER))
            missing = budget - written - text.count("\n")
            if missing < 0:  # fill the module up to its exact size
                text = "".join(f"VALUE_{n} = {n}\n" for n in range(budget - written))
            write(root / module / f"service_{file:03}.py", text)
            file += 1

    config = {
        "schema": 1,
        "stack": "fastapi-sqlalchemy",
        "modules": {name: name for name in names},
        "owners": {t: name for name in names for t in (name, f"{name}_lines")},
    }
    (root / "modushift.json").write_text(json.dumps(config), encoding="utf-8")
    return written


def scan(binary: Path, root: Path, out: Path, sample_memory: bool = False) -> tuple[float, float]:
    """Run one scan. Return the seconds and, if sampled, the peak total RSS in MiB."""
    command = [binary, "scan", "--root", root, "--config", root / "modushift.json", "--out", out]
    start = time.perf_counter()
    process = subprocess.Popen(
        [str(part) for part in command],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    peak = [0.0]
    done = threading.Event()

    def sample() -> None:
        while not done.is_set():
            peak[0] = max(peak[0], tree_rss(process.pid))
            time.sleep(0.02)

    sampler = threading.Thread(target=sample)
    if sample_memory:
        sampler.start()
    _, errors = process.communicate()
    seconds = time.perf_counter() - start
    done.set()
    if sample_memory:
        sampler.join()
    if process.returncode != 0:
        sys.exit(f"scan failed with exit code {process.returncode}: {errors.strip()}")
    return seconds, peak[0]


def tree_rss(pid: int) -> float:
    """Return the memory of a process and all its descendants in MiB."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True, check=True
    ).stdout
    children: dict[int, list[int]] = {}
    memory: dict[int, int] = {}
    for line in listing.splitlines():
        process, parent, kib = map(int, line.split())
        children.setdefault(parent, []).append(process)
        memory[process] = kib
    total, pending = 0, [pid]
    while pending:
        process = pending.pop()
        total += memory.get(process, 0)
        pending += children.get(process, [])
    return total / 1024


def percentile(values: list[float], percent: int) -> float:
    """Return the nearest-rank percentile, which is always a measured value."""
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def cpu_name() -> str:
    if sys.platform == "darwin":
        command = ["sysctl", "-n", "machdep.cpu.brand_string"]
        return subprocess.run(command, capture_output=True, text=True).stdout.strip()
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.processor() or "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--binary", type=Path, default=Path("bin/modushift"))
    parser.add_argument("--runs", type=int, default=20, help="timed runs, 20 or more for a P95")
    parser.add_argument("--memory-runs", type=int, default=3)
    options = parser.parse_args()
    if options.runs < 2 or options.memory_runs < 1:
        parser.error("at least 2 timed runs and 1 memory run are needed")
    binary = options.binary.resolve()

    # `scan` rejects paths with symlinks, and the default on macOS has one.
    work = Path(tempfile.mkdtemp(prefix="modushift-benchmark-")).resolve()
    try:
        # Two locations show that results do not depend on the absolute path.
        roots = [work / "first" / "project", work / "a-much-longer-second-location" / "project"]
        lines = [generate(root) for root in roots][0]
        reference: list[bytes] = []

        def run(number: int, sample_memory: bool = False) -> tuple[float, float]:
            out = work / f"out-{number}"
            result = scan(binary, roots[number % 2], out, sample_memory)
            artifacts = [(out / name).read_bytes() for name in ARTIFACTS]
            shutil.rmtree(out)
            if not reference:
                reference.extend(artifacts)
            elif artifacts != reference:
                sys.exit(f"run {number} produced a different report")
            return result

        run(0)  # not measured: fills the file cache
        times = [run(n)[0] for n in range(1, options.runs + 1)]
        first = options.runs + 1
        memory = [run(n, True)[1] for n in range(first, first + options.memory_runs)]
        facts = json.loads(reference[0])["facts"]
    finally:
        shutil.rmtree(work)

    p95, rss = percentile(times, 95), max(memory)
    label = "P95" if options.runs >= 20 else f"P95 (only {options.runs} runs)"
    rows = [
        ("System", f"{platform.system()} {platform.machine()}, {cpu_name()}, {os.cpu_count()} CPUs"),
        ("Project", f"{lines:,} lines, {MODULES} modules, {len(facts):,} facts"),
        ("Time, median", f"{percentile(times, 50):.2f} s"),
        (f"Time, {label}", f"{p95:.2f} s (limit {MAX_P95_SECONDS} s)"),
        ("Time, range", f"{min(times):.2f} to {max(times):.2f} s in {options.runs} runs"),
        ("Peak memory, all processes", f"{rss:.0f} MiB (limit {MAX_RSS_MIB} MiB)"),
        ("Reports", f"identical in {options.runs + options.memory_runs + 1} runs, 2 locations"),
    ]
    print("| Measure | Result |\n|---|---|")
    for name, value in rows:
        print(f"| {name} | {value} |")
    if p95 > MAX_P95_SECONDS or rss > MAX_RSS_MIB:
        sys.exit("the result exceeds a limit")


if __name__ == "__main__":
    main()
