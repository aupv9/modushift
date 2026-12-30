from textwrap import dedent

import pytest

from modushift_python.analyzer import analyze

MODULES = {"inventory": "inventory", "notify": "notify", "orders": "orders"}
STOCK = """
class Stock(Base):
    __tablename__ = "stock"

class Plain:
    pass
"""
SERVICE = """
from inventory.models import Stock
limit = 3
def reserve(db): ...
async def release(db): ...
class Service:
    def reserve(self): ...
class OutOfStock(Exception):
    code = 1
"""
BASE = {"inventory/models.py": STOCK, "inventory/service.py": SERVICE}


def facts(files, path):
    """Return (kind, target, symbol, line) for one file. Leading newlines are dropped."""
    encoded = [
        (p.partition("/")[0], p, s if isinstance(s, bytes) else dedent(s).lstrip("\n").encode())
        for p, s in (BASE | files).items()
    ]
    return sorted(
        (f.kind, f.target, f.symbol, f.line) for f in analyze(MODULES, encoded) if f.path == path
    )


def orders(source):
    return facts({"orders/x.py": source}, "orders/x.py")


CALL = ("CALL", "inventory", "reserve")
TX = ("TX_PASS", "inventory", "reserve")


def unknown(symbol, line):
    return ("UNKNOWN", "", symbol, line)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # P01
        ("""
         from fastapi import APIRouter as R
         api = R(prefix="/x")
         @api.get("/secret-path")
         @api.post(path="/b")
         def f(): ...
         """, [("ENDPOINT", "GET", "f", 3), ("ENDPOINT", "POST", "f", 4)]),
        ("""
         import fastapi
         app = fastapi.FastAPI()
         @app.delete("/")
         async def f(): ...
         """, [("ENDPOINT", "DELETE", "f", 3)]),
        ("""
         from fastapi import APIRouter
         r = APIRouter()
         @r.get(PATH)
         def dynamic(): ...
         @r.head("/")
         def head(): ...
         @client.get("/")
         def other(): ...
         """, []),
        # P02
        ("from inventory.service import reserve as hold\nhold(db)", [(*CALL, 2)]),
        ("import inventory.service as inv\ninv.reserve(db)", [(*CALL, 2)]),
        ("import inventory.service\ninventory.service.reserve(db)", [(*CALL, 2)]),
        ("from inventory import service\nservice.reserve(db)", [(*CALL, 2)]),
        ("def f():\n  from inventory.service import reserve\n  reserve(1)", [(*CALL, 3)]),
        ("from inventory.service import release\nasync def f(db):\n  await release(db)",
         [("CALL", "inventory", "release", 3)]),
        # An import, a reference or an external call is not a CALL.
        ("from inventory.service import reserve\nx = reserve", []),
        ("import infra\ninfra.run()\nprint(1)", []),
        # Data classes are inert, classes with behavior are not resolved.
        ("from inventory.service import OutOfStock\nraise OutOfStock()", []),
        ("from inventory.service import Service\nService(db).reserve()", [unknown("DYNAMIC_CALL", 2)]),
        ("from inventory.service import Service\nService.reserve(db)", [unknown("DYNAMIC_CALL", 2)]),
        ("from inventory.service import limit\nlimit.bit_length()", [unknown("DYNAMIC_CALL", 2)]),
        # P06: calls and imports
        ("getattr(x, name)(db)", [unknown("DYNAMIC_CALL", 1)]),
        ("getattr(x, name)", []),
        ("from inventory.service import reserve\nreserve = fake\nreserve(db)", [unknown("SHADOWED", 3)]),
        ("from inventory.service import reserve\nreserve(db)\nreserve = fake", [(*CALL, 2)]),
        ("from inventory.service import reserve\ndef f(reserve):\n  reserve(db)", [unknown("SHADOWED", 3)]),
        ("from inventory.service import reserve\ndef f():\n  reserve(db)\nreserve = fake", [unknown("SHADOWED", 3)]),
        ("from inventory.service import reserve\ndef g():\n  global reserve\n  reserve = 1\ndef f():\n  reserve(db)",
         [unknown("SHADOWED", 6)]),
        ("from inventory.service import reserve\ndef f():\n  reserve = 1\ndef g():\n  reserve(db)", [(*CALL, 5)]),
        ("import app\nimport inventory.service as inv\nfor inv in xs: inv.reserve(db)", [unknown("SHADOWED", 3)]),
        ("from inventory.service import gone", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("import inventory.gone", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("import notify.jobs", [unknown("UNRESOLVED_IMPORT", 1)]),  # module without files
        ("from inventory.service import *", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from . import models", [unknown("UNRESOLVED_IMPORT", 1)]),  # no such file
        ("from os import *\nimport gone", []),
        # P03 and P04
        ("""
         from sqlalchemy import select, insert as ins, update, delete
         import sqlalchemy as sa
         from inventory.models import Stock
         async def f(any_name):
             await any_name.execute(select(Stock))
             any_name.execute(ins(Stock), [{}])
             any_name.execute(update(Stock))
             any_name.execute(sa.delete(Stock))
             any_name.add(
                 Stock(id=1))
         """, [("READ", "stock", "select", 5), ("WRITE", "stock", "add", 9), ("WRITE", "stock", "delete", 8),
               ("WRITE", "stock", "insert", 6), ("WRITE", "stock", "update", 7)]),
        ("""
         class Order(Base):
             __tablename__: str = "orders"
         db.add(Order())
         """, [("WRITE", "orders", "add", 3)]),
        ("from inventory.models import Stock\nselect(Stock)\nx = Stock()", []),
        # P06: SQL
        ("from sqlalchemy import text\ndb.execute(text('secret'))", [unknown("DYNAMIC_SQL", 2)]),
        ("db.execute(statement)", [unknown("DYNAMIC_SQL", 1)]),
        ("""
         from sqlalchemy import select
         from inventory.models import Stock
         db.execute(select(Stock).join(Stock.items))
         """, [("READ", "stock", "select", 3), unknown("DYNAMIC_SQL", 3)]),
        ("from sqlalchemy import select\ndb.execute(select(Missing))", [unknown("UNKNOWN_MODEL", 2)]),
        ("""
         from sqlalchemy import select
         from inventory.models import Plain
         db.execute(select(Plain))
         """, [unknown("UNKNOWN_MODEL", 3)]),
        ("class M:\n  __tablename__ = NAME\ndb.add(M())", [unknown("UNKNOWN_MODEL", 3)]),
        ("class M:\n  __tablename__ = 'Bad Name'\ndb.add(M())", [unknown("UNKNOWN_MODEL", 3)]),
        ("db.add(order)", [unknown("UNKNOWN_MODEL", 1)]),
        ("seen = set()\nseen.add(x)\ndef f(s: set[str]):\n  s.add(x)\nd['k'].add(x)\nq.add('a')", []),
        # Database access outside P04 is reported, not lost.
        ("self.db.execute(q)\ndb.scalars(q)\ndb.add_all(xs)\nresult.scalar()\nnp.scalar(1)",
         [unknown("DYNAMIC_SQL", 1), unknown("DYNAMIC_SQL", 2), unknown("UNKNOWN_MODEL", 3)]),
        ("from inventory.models import Stock\ndb.get(Stock, 1)\ncache.get(key)", [("READ", "stock", "select", 2)]),
        ("from inventory.models import Stock\ndb.query(x, max(Stock.id))\nclient.query(q, a=1)",
         [unknown("DYNAMIC_SQL", 2)]),
    ],
)
def test_patterns(source, expected):
    assert orders(source) == sorted(expected)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("with db.begin():\n  reserve(db)", [(*CALL, 4), (*TX, 4)]),
        ("with db.begin():\n  reserve(session=db)", [(*CALL, 4), (*TX, 4)]),
        ("with s() as db, db.begin():\n  reserve(db)", [(*CALL, 4), (*TX, 4)]),
        ("with db.begin():\n  if x:\n    for i in y: reserve(db)", [(*CALL, 5), (*TX, 5)]),
        # Not the session of the open transaction
        ("reserve(db)\nwith db.begin(): pass", [(*CALL, 3)]),
        ("with db.begin(): pass\nreserve(db)", [(*CALL, 4)]),
        ("with db.begin():\n  reserve(other)", [(*CALL, 4)]),
        ("with db.begin():\n  reserve(db.bind)", [(*CALL, 4)]),
        ("with db.connect():\n  reserve(db)", [(*CALL, 4)]),
        # Sessions stored on an object
        ("with other.db.begin():\n  reserve(other.db)", [(*CALL, 4), (*TX, 4)]),
        ("with other.db.begin():\n  reserve(db)\n  reserve(other)", [(*CALL, 4), (*CALL, 5)]),
        ("with other.uow.db.begin():\n  reserve(1, session=other.uow.db)", [(*CALL, 4), (*TX, 4)]),
        ("with other.db.begin():\n  other.db = 1\n  reserve(other.db)", [(*CALL, 5), unknown("SHADOWED", 5)]),
        ("with other.uow.db.begin():\n  other.uow, x = y\n  reserve(other.uow.db)",
         [(*CALL, 5), unknown("SHADOWED", 5)]),
        ("with other.db.begin():\n  other = db\n  reserve(other.db)", [(*CALL, 5), unknown("SHADOWED", 5)]),
        ("other.db = 1\nwith other.db.begin():\n  reserve(other.db)\n  other.db = 2", [(*CALL, 5), (*TX, 5)]),
        ("with other.db.begin():\n  other.cache = 1\n  reserve(other.db)", [(*CALL, 5), (*TX, 5)]),
        # Nested functions run at an unknown time
        ("with db.begin():\n  def later(): reserve(db)", [(*CALL, 4)]),
        ("with db.begin():\n  later = lambda: reserve(db)", [(*CALL, 4)]),
        ("with db.begin():\n  [reserve(db) for db in xs]", [(*CALL, 4)]),
        # Rebinding
        ("with db.begin():\n  db = other\n  reserve(db)", [(*CALL, 5), unknown("SHADOWED", 5)]),
        ("db = s()\nwith db.begin():\n  reserve(db)", [(*CALL, 5), (*TX, 5)]),
    ],
)
def test_transactions(body, expected):
    indented = "\n".join("  " + line for line in body.split("\n"))
    source = f"from inventory.service import reserve\ndef f(db, other):\n{indented}"
    assert orders(source) == sorted(expected)


def test_transaction_in_async_with():
    source = (
        "from inventory.service import reserve\n"
        "async def f(db):\n  async with db.begin():\n    await reserve(db)"
    )
    assert orders(source) == [(*CALL, 4), (*TX, 4)]


REEXPORTS = {
    "inventory/__init__.py": """
        from inventory import service as svc
        from inventory.gone import lost
        from inventory.models import Stock as Item
        from inventory.release import release
        from inventory.service import reserve as hold, limit
        from inventory.ring import ring
        try:
            from inventory.service import reserve as either
        except ImportError:
            from inventory.models import Plain as either
        """,
    "inventory/release.py": "from inventory.service import release",
    "inventory/ring.py": "from inventory import ring as ring",
    "inventory/worker.py": "def run(db): ...",
    "notify/__init__.py": "from inventory import worker\nclient = Client()",
    "notify/worker.py": "def run(db): ...",
    "notify/client.py": "def send(db): ...",
    "orders/__init__.py": "from orders.compat import hold as task",
    "orders/task.py": "from inventory.worker import run",
    "notify/deep.py": "from orders.compat import reserve",
    "orders/compat.py": """
        from core.db import session
        from inventory import hold
        from sqlalchemy import select as pick
        try:
            from inventory.service import reserve
        except ImportError:
            reserve = None
        try:
            from orjson import dumps
        except ImportError:
            from json import dumps
        """,
}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from inventory import hold\nhold(db)", [(*CALL, 2)]),
        ("from inventory import hold as h\nwith db.begin():\n  h(db)", [(*CALL, 3), (*TX, 3)]),
        ("import inventory\ninventory.hold(db)\ninventory.svc.reserve(db)", [(*CALL, 2), (*CALL, 3)]),
        ("from inventory import Item\ndb.add(Item())", [("WRITE", "stock", "add", 2)]),
        # The function hides the module of the same name
        ("from inventory import release\nrelease(db)", [("CALL", "inventory", "release", 2)]),
        ("from inventory.release import release\nrelease(db)", [("CALL", "inventory", "release", 2)]),
        # The package binds the name of a submodule to something else
        ("import notify.worker as w\nw.run(db)", [unknown("DYNAMIC_CALL", 2)]),
        ("import notify.worker\nnotify.worker.run(db)", [unknown("DYNAMIC_CALL", 2)]),
        ("from orders import task\ntask.run(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from notify.worker import run\nrun(db)", [("CALL", "notify", "run", 2)]),
        ("from notify import client\nclient.send(db)", [unknown("DYNAMIC_CALL", 2)]),
        # Through a file of the same module
        ("from orders.compat import hold\nhold(db)", [(*CALL, 2)]),
        ("from orders import compat\ncompat.hold(db)", [(*CALL, 2)]),
        ("from inventory.models import Stock\nfrom orders.compat import pick, session\n"
         "session.execute(pick(Stock))", [("READ", "stock", "select", 3)]),
        ("from orders.compat import hold\nhold = 1\nhold(db)", [unknown("SHADOWED", 3)]),
        ("from orders.compat import dumps\ndumps(1)", []),
        # Unclear
        ("from inventory import limit\nlimit.bit_length()", [unknown("DYNAMIC_CALL", 2)]),
        ("from inventory import either\neither(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from orders.compat import reserve\nreserve(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from notify.deep import reserve\nreserve(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from inventory import lost", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("import inventory\ninventory.lost(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from inventory import service\nservice.gone(db)", [unknown("UNRESOLVED_IMPORT", 2)]),
        ("from inventory import ring\nring(db)", [unknown("DYNAMIC_CALL", 2)]),
    ],
)
def test_re_exports(source, expected):
    assert facts(REEXPORTS | {"orders/x.py": source}, "orders/x.py") == sorted(expected)


def test_re_exports_that_never_end():
    files = {
        "inventory/loop.py": "from inventory.loop import a as b, b as a\nfrom inventory.loop.c import d as c",
        "orders/x.py": "from inventory.loop import a\nfrom inventory import loop\na(db)\nloop.c.x(db)",
    }
    found = facts(files, "orders/x.py")
    assert {(kind, line) for kind, _, _, line in found} == {("UNKNOWN", 3), ("UNKNOWN", 4)}


def test_calls_within_a_module_are_not_facts():
    source = "from inventory.service import reserve\nreserve(db)"
    assert facts({"inventory/api.py": source}, "inventory/api.py") == []


def test_nested_module_directories():
    files = [
        ("orders", "app/orders/x.py", b"import app.inventory.service\napp.inventory.service.reserve(1)"),
        ("inventory", "app/inventory/service.py", b"def reserve(db): ..."),
    ]
    found = analyze({"orders": "app/orders", "inventory": "app/inventory"}, files)
    assert [(f.kind, f.source, f.target, f.line) for f in found] == [("CALL", "orders", "inventory", 2)]


@pytest.mark.parametrize(
    ("content", "symbol", "line"),
    [
        (b"x = 1\ndef broken(:\n", "SYNTAX", 2),
        (b"f(\n", "SYNTAX", 1),
        (b"if x:\n", "SYNTAX", 1),
        (b"a = 1\r\nb = '\xff'\r\n", "ENCODING", 2),
        (b"# coding: latin-1\nx = '\xe9'\n", "ENCODING", 2),
        (b"x = '\0'", "SYNTAX", 1),
        (b"(" * 100_000, "SYNTAX", 1),
        (b"-" * 200_000 + b"1", "SYNTAX", 1),
    ],
)
def test_parse_errors(content, symbol, line):
    files = {"orders/bad.py": content, "orders/x.py": "from orders.bad import f"}
    assert facts(files, "orders/bad.py") == [("PARSE_ERROR", "", symbol, line)]
    assert facts(files, "orders/x.py") == [unknown("UNRESOLVED_IMPORT", 1)]


def test_accepts_empty_files_byte_order_marks_and_long_expressions():
    assert orders("") == []
    assert facts({"orders/x.py": b"\xef\xbb\xbfimport inventory.gone"}, "orders/x.py") == [
        unknown("UNRESOLVED_IMPORT", 1)
    ]
    assert orders("x = " + " + ".join(["1"] * 2000)) == []


WRITE = ("WRITE", "stock", "add")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("item = Stock(id=1)\nitem.id = 2\ndb.add(item)", [(*WRITE, 5)]),
        ("item: Stock = Stock()\ndb.add(instance=item)", [(*WRITE, 4)]),
        ("item: Stock\nitem = Stock()\ndb.add(item)", [(*WRITE, 5)]),
        ("for x in xs:\n  item = Stock(id=x)\n  db.add(item)", [(*WRITE, 5)]),
        ("if (item := Stock()): db.add(item)", [(*WRITE, 3)]),
        ("item = Stock()\ndb.add(item)\nseen = set()\nseen.add(item)", [(*WRITE, 4)]),
        ("item = Stock()\nself.db.add(item)", [(*WRITE, 4)]),
        ("item = Stock()\nitem = load()\nself.db.add(item)", [unknown("UNKNOWN_MODEL", 5)]),
        ("self.db.add(other)", [unknown("UNKNOWN_MODEL", 3)]),
        ("groups[1].add(other)\ngroups.setdefault(1, set()).add(other)", []),
        ("item = Stock()\ngroups[1].add(item)", [unknown("UNKNOWN_MODEL", 4)]),
        # Assigned more than once, wherever the other assignment is
        ("item = Stock()\nitem = load()\ndb.add(item)", [unknown("UNKNOWN_MODEL", 5)]),
        ("item = Stock()\ndb.add(item)\nitem = load()", [unknown("UNKNOWN_MODEL", 4)]),
        ("if x: item = Stock()\nelse: item = load()\ndb.add(item)", [unknown("UNKNOWN_MODEL", 5)]),
        ("item = Stock()\ndef g():\n  nonlocal item\n  item = 1\ndb.add(item)", [unknown("UNKNOWN_MODEL", 7)]),
        ("def g():\n  nonlocal item\n  item = 1\nitem = Stock()\ndb.add(item)", [unknown("UNKNOWN_MODEL", 7)]),
        ("xs = Stock()\ndb.add(xs)", [unknown("UNKNOWN_MODEL", 4)]),  # also a parameter
        # Not a direct construction in the same function
        ("db.add(item)\nitem = Stock()", [unknown("UNKNOWN_MODEL", 3)]),
        ("item = Stock.build()\ndb.add(item)", [unknown("DYNAMIC_CALL", 3), unknown("UNKNOWN_MODEL", 4)]),
        ("item, other = Stock(), 1\ndb.add(item)", [unknown("UNKNOWN_MODEL", 4)]),
        ("item = Plain()\ndb.add(item)", [unknown("UNKNOWN_MODEL", 4)]),
        ("item = Stock()\ndef g(): db.add(item)", [unknown("UNKNOWN_MODEL", 4)]),
        ("copy = Stock()\nitem = copy\ndb.add(item)", [unknown("UNKNOWN_MODEL", 5)]),
    ],
)
def test_add_variable(body, expected):
    indented = "\n".join("  " + line for line in body.split("\n"))
    source = f"from inventory.models import Plain, Stock\ndef f(self, db, xs):\n{indented}"
    assert orders(source) == sorted(expected)


def test_add_variable_uses_the_class_visible_at_the_assignment():
    source = (
        "from inventory.models import Stock\nitem = Stock()\nStock = other\ndb.add(item)\n"
        "def f(db):\n  db.add(item)"
    )
    assert orders(source) == [unknown("UNKNOWN_MODEL", 6), (*WRITE, 4)]


def test_add_to_a_set_is_not_a_write():
    assert orders("from inventory.models import Stock\nseen = set()\nseen.add(Stock())") == []


ORDER = ("READ", "orders", "select")
READ_STOCK = ("READ", "stock", "select")
DYNAMIC = unknown("DYNAMIC_SQL", 1)
CHAIN_FILES = {
    "orders/models.py": """
        import enum
        from config import Base
        class Order(Base):
            __tablename__ = "orders"
        class Vip(Order):
            pass
        class Status(enum.StrEnum):
            PAID = "paid"
        LIMIT = 10
        table = Table("raw")
        """,
}
CHAIN_HEADER = """
import datetime
import sqlalchemy as sa
from config import settings
from core.models import User
from sqlalchemy import and_, delete, desc, exists, func, insert, or_, select, text, update
from sqlalchemy.orm import aliased, selectinload
from inventory.models import Stock
from orders.models import LIMIT, Order, Status, Vip, table
"""


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("select(Order).where(Order.id == order_id)", [ORDER]),
        ("select(Order).where(Order.id == payload.id, Order.open).where(~Order.hidden)", [ORDER]),
        ("select(Order).filter(or_(Order.a.is_(None), and_(Order.b > 1, Order.c < LIMIT)))", [ORDER]),
        ("select(Order).where((Order.a == 1) | (Order.b == str(x)) & sa.not_(Order.c))", [ORDER]),
        ("select(Order).where(Order.id.in_(ids), Order.b.not_in([1, *more]))", [ORDER]),
        ("select(Order).where(Order.id.in_([i.id for i in items]))", [ORDER]),
        ("select(Order).where(Order.status == Status.PAID, Order.c == settings.region)", [ORDER]),
        ("select(Order).where(func.lower(Order.name).like(f'{q}%'))", [ORDER]),
        ("select(Order).where(Order.at < datetime.datetime.now())", [ORDER]),
        ("select(Order).filter_by(id=order_id).order_by(Order.at.desc(), 'id').limit(n).offset(n * 2)", [ORDER]),
        ("select(Order).group_by(Order.a).having(func.count() > 1).order_by(func.count().desc())", [ORDER]),
        ("select(Order).distinct().with_for_update(skip_locked=True)", [ORDER]),
        # Columns
        ("select(Order.id)", [ORDER]),
        ("select(Order.id, Order.a.label('x'), sa.func.max(Order.b) + 1).where(Order.c == 1)", [ORDER]),
        ("select(Order, Stock.sku).where(Order.sku == Stock.sku)", [ORDER, READ_STOCK]),
        ("select(func.coalesce(Order.a, Stock.a, n))", [ORDER, READ_STOCK]),
        ("select(sa.case((Order.a == 1, Stock.b), else_=None), 1)", [ORDER, READ_STOCK]),
        ("select(func.count()).select_from(Order).where(Order.a == 1)", [ORDER]),
        ("select(func.count()).where(Order.a == 1)", [ORDER]),
        ("select(1)", []),
        ("select(sa.literal(1), sa.true())", []),
        ("select(Order).where(Order.id == existing.id)", [ORDER]),
        ("select(Order).where(Order.id == made.id, Order.x == row.x)", [ORDER]),
        ("update(Order).where(Order.id == 1).values(status=Status.PAID, **changes)",
         [("WRITE", "orders", "update")]),
        ("delete(Order).where(Order.id == 1)", [("WRITE", "orders", "delete")]),
        ("insert(Order).values(id=1).returning(Order.id)", [("WRITE", "orders", "insert")]),
        # Other tables in the clauses are read
        ("select(Order).where(Order.sku == Stock.sku)", [ORDER, READ_STOCK]),
        ("select(Order).where(Stock.sku.in_(skus), Stock.id == Order.id)", [ORDER, READ_STOCK]),
        ("select(Order).order_by(Stock.id)", [ORDER, READ_STOCK]),
        ("update(Order).values(sku=Stock.sku)", [("WRITE", "orders", "update"), READ_STOCK]),
    ],
)
def test_statement_clauses(statement, expected):
    assert clauses(statement) == sorted(expected)


@pytest.mark.parametrize(
    "statement",
    [
        # Subqueries, aliases and raw SQL
        "select(Order).where(Order.id.in_(select(Order.id)))",
        "select(Order).where(exists().where(Order.id == 1))",
        "select(Order).where(Order.id.in_(subquery))",
        "select(Order).where(Order.id == alias.id)",
        "select(Order).where(Order.id == column)",
        "select(Order).where(text('secret'))",
        "select(Order).where(Order.id == sa.literal_column('secret'))",
        "select(Order).where(Order.id == cte.c.id)",
        "select(Order).where(Order.id == table.c.id)",
        "update(Order).values(total=select(func.sum(Order.id)).scalar_subquery())",
        # Conditions built elsewhere
        "select(Order).where(condition)",
        "select(Order).where(*conditions)",
        "select(Order).where(visible_to(user))",
        "select(Order).where(Order.id == 1, or_(*conditions))",
        "select(Order).where(Order.id.in_(find_ids()))",
        "select(Order).where(Order.a == 1 if flag else condition)",
        "select(Order).order_by(sort)",
        # Relationships and classes that may be mapped
        "select(Order).where(Order.items.any())",
        "select(Order).where(Order.customer.has(name='x'))",
        "select(Order).where(Order.id == Vip.id)",
        "select(Order).where(Order.user_id == User.id)",
    ],
)
def test_unclear_clauses_keep_the_table_and_add_an_unknown(statement):
    kind = ("WRITE", "orders", "update") if statement.startswith("update") else ORDER
    assert clauses(statement) == sorted([kind, DYNAMIC[:3]])


@pytest.mark.parametrize(
    "statement",
    [
        "select(Order).union_all(other).where(Order.id == 1)",
        "select(Order).options(selectinload(Order.items))",
        "select(Order).union(other)",
        "build().where(Order.id == 1)",
        "statement.where(Order.id == 1)",
    ],
)
def test_other_chains_stay_unknown(statement):
    assert clauses(statement) == [DYNAMIC[:3]]


def clauses(statement):
    """Return the facts of the line that executes the statement, without line numbers."""
    setup = [
        "existing = db.first()",
        "made = Order()",
        "row = (db.fetch(select(Stock.id))).one()",
        "subquery = select(Stock.id).subquery()",
        "alias = aliased(Stock)",
        "column = Stock.id",
    ]
    lines = [*CHAIN_HEADER.strip().split("\n"), "async def f(db, order_id, ids, payload, q, n):"]
    lines += [f"    {line}" for line in (*setup, f"await db.execute({statement})")]
    found = facts(CHAIN_FILES | {"orders/x.py": "\n".join(lines)}, "orders/x.py")
    return [f[:3] for f in found if f[3] == len(lines)]


def test_methods_of_another_model_are_still_unknown():
    source = "from inventory.models import Stock\nStock.build()\nStock.query.all()\nStock.id.in_(ids)"
    assert orders(source) == [unknown("DYNAMIC_CALL", 2), unknown("DYNAMIC_CALL", 3)]


def test_a_column_named_c_is_not_a_table():
    assert clauses("select(Order).where(Order.c.is_(None), Order.id == payload.c)") == [ORDER]


def last_line(body):
    """Return the facts of the last line of a function, without line numbers."""
    lines = [*CHAIN_HEADER.strip().split("\n"), "async def f(db, flag, xs, given):"]
    lines += [f"    {line}" for line in dedent(body).strip().split("\n")]
    found = facts(CHAIN_FILES | {"orders/x.py": "\n".join(lines)}, "orders/x.py")
    return [f[:3] for f in found if f[3] == len(lines)]


@pytest.mark.parametrize("method", ["execute", "scalar", "scalars", "stream", "stream_scalars"])
def test_every_statement_method(method):
    assert last_line(f"await db.{method}(select(Order).where(Order.id == 1))") == [ORDER]
    for session in ("self.db", "request.state.db", "Session()", "(await self.session())"):
        assert last_line(f"{session}.{method}(select(Order))") == [ORDER]
        assert last_line(f"{session}.{method}(query)") == [DYNAMIC[:3]]
    assert last_line(f"(await db.{method}(select(Order).order_by(Stock.id))).all()") == [ORDER, READ_STOCK]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("stmt = select(Order).where(Order.id == 1)\ndb.execute(stmt)", [ORDER]),
        ("stmt = select(Order)\ndb.scalars(stmt.where(Order.id == 1).limit(1))", [ORDER]),
        ("stmt = select(Order)\nstmt = stmt.where(Order.id == 1)\ndb.execute(stmt)", [ORDER]),
        ("base = select(Order)\nstmt = base.limit(1)\ndb.execute(stmt)", [ORDER]),
        ("db.execute(stmt := select(Order))\ndb.execute(stmt)", [ORDER]),
        ("stmt = update(Order).values(a=1)\ndb.execute(stmt)", [("WRITE", "orders", "update")]),
        # Optional filters are included
        ("""
         stmt = select(Order)
         if flag:
             stmt = stmt.where(Order.sku == Stock.sku)
         db.execute(stmt)
         """, [ORDER, READ_STOCK]),
        ("""
         if flag:
             stmt = select(Order)
         else:
             stmt = select(Stock)
         db.execute(stmt)
         """, [ORDER, READ_STOCK]),
        ("""
         stmt = select(Order)
         for x in xs:
             stmt = stmt.where(Order.id != x)
         db.execute(stmt)
         """, [ORDER]),
        # A new statement replaces the earlier one
        ("stmt = select(Stock)\ndb.execute(stmt)\nstmt = select(Order)\ndb.execute(stmt)", [ORDER]),
        ("stmt = given\nstmt = select(Order)\ndb.execute(stmt)", [ORDER]),
        ("if flag:\n  stmt = select(Stock)\n  db.execute(stmt)\nstmt = select(Order)\ndb.execute(stmt)", [ORDER]),
        ("""
         if flag:
             db.execute(select(Stock))
         else:
             stmt = select(Order)
             db.execute(stmt)
         """, [ORDER]),
        ("stmt = None\nif flag:\n  stmt = select(Order)\ndb.execute(stmt)", [ORDER]),
        ("""
         stmt = select(Order)
         with suppress(ValueError):
             stmt = select(Stock)
         db.execute(stmt)
         """, [ORDER, READ_STOCK]),
        ("""
         async with db.begin():
             stmt = select(Order)
             db.execute(stmt)
         """, [ORDER]),
        # A later assignment reaches the call through the loop
        ("""
         stmt = select(Order)
         while flag:
             flag = db.execute(stmt); stmt = select(Stock)
         """, [ORDER, READ_STOCK]),
        ("""
         for x in xs:
             stmt = select(Order); db.execute(stmt); stmt = select(Stock)
         """, [ORDER]),
        ("""
         try:
             stmt = select(Order)
         except ValueError:
             stmt = select(Stock)
         db.execute(stmt)
         """, [ORDER, READ_STOCK]),
        ("""
         stmt = select(Order)
         match flag:
             case 1:
                 stmt = select(Stock)
         db.execute(stmt)
         """, [ORDER, READ_STOCK]),
    ],
)
def test_statement_variables(body, expected):
    assert last_line(body) == sorted(expected)


@pytest.mark.parametrize(
    ("body", "known"),
    [
        ("db.execute(given)", []),
        ("given = given.where(Order.id == 1)\ndb.execute(given)", []),
        ("stmt = build()\ndb.execute(stmt)", []),
        ("stmt = None\ndb.execute(stmt)\ndb.execute('secret')", []),
        ("db.execute(stmt)\nstmt = select(Order)\ndb.execute(undefined)", []),
        ("stmt = select(Order)\ndef g():\n  db.execute(stmt)", []),
        ("stmt = select(Order).union(given)\ndb.execute(stmt)", []),
        ("stmt = select(Order).where(*given)\ndb.execute(stmt)", [ORDER]),
        ("stmt = select(Order)\nif flag:\n  stmt = add_filters(stmt)\ndb.execute(stmt)", [ORDER]),
        ("stmt = select(Order)\nif flag: stmt += 1\ndb.execute(stmt)", [ORDER]),
        ("stmt = select(Order)\ndef g():\n  nonlocal stmt\n  stmt = 1\ndb.execute(stmt)", [ORDER]),
        ("if flag and (stmt := given): pass\nelse: stmt = select(Order)\ndb.execute(stmt)", [ORDER]),
    ],
)
def test_unclear_statement_variables(body, known):
    assert last_line(body) == sorted([*known, DYNAMIC[:3]])


def test_long_chains_of_assignments():
    body = "stmt = select(Order)\n" + "stmt = stmt.where(Order.id != 1)\n" * 1000 + "db.execute(stmt)"
    assert last_line(body) == [ORDER]


def test_repository_class():
    source = """
        from sqlalchemy import select
        from inventory.models import Stock
        class Repository:
            def __init__(self, db):
                self.db = db
            async def get(self, id):
                stmt = select(Stock).where(Stock.id == id)
                return (await self.db.scalars(stmt)).one()
            def create(self):
                self.db.add(Stock())
            def save(self, stock):
                self.db.add(stock)
        """
    assert orders(source) == sorted(
        [(*READ_STOCK, 8), (*WRITE, 10), unknown("UNKNOWN_MODEL", 12)]
    )


@pytest.mark.parametrize(
    ("body", "is_set"),
    [
        ("def __init__(self): self.x = set()", True),
        ("def __init__(self): self.x: set[int] = load()", True),
        ("def __init__(self):\n  self.x = None\n  self.x = {1}", True),
        ("x: set[int]", True),
        ("x: set[int] = field(default_factory=set)", True),
        ("x = frozenset()", True),
        ("def __init__(self, x): self.x = x", False),
        ("def __init__(self):\n  self.x = set()\n  self.x = db", False),
        ("def __init__(self, other): other.x = set()", False),
        ("def __init__(self, other):\n  self = other\n  self.x = set()", False),
        ("x = None", False),
        ("pass", False),
    ],
)
def test_sets_stored_on_the_object(body, is_set):
    lines = [f"  {line}" for line in body.split("\n")]
    method = "  def f(this, item):\n    this.x.add(item)\n    [this.x.add(Stock()) for _ in item]"
    source = "\n".join(["from inventory.models import Stock", "class A:", *lines, method])
    line = len(lines) + 4
    expected = [] if is_set else [unknown("UNKNOWN_MODEL", line), (*WRITE, line + 1)]
    assert orders(source) == expected


NESTED = {
    "app/__init__.py": "from .inventory.service import reserve",
    "app/inventory/__init__.py": "from .service import reserve\ndef top(db): ...",
    "app/inventory/models.py": STOCK,
    "app/inventory/service.py": SERVICE,
    "app/orders/models.py": 'class Order(Base):\n    __tablename__ = "orders"',
    "app/orders/sub/__init__.py": "",
    "app/orders/sub/deep.py": "def g(): ...",
}


def nested(source, path="app/orders/x.py"):
    files = [
        ("inventory" if p.startswith("app/inventory") else "orders", p, dedent(s).lstrip("\n").encode())
        for p, s in (NESTED | {path: source}).items()
    ]
    found = analyze({"orders": "app/orders", "inventory": "app/inventory"}, files)
    return sorted((f.kind, f.target, f.symbol, f.line) for f in found if f.path == path)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("from .models import Order\ndb.add(Order())", [("WRITE", "orders", "add", 2)]),
        ("from . import models as m\ndb.add(m.Order())", [("WRITE", "orders", "add", 2)]),
        ("from .sub.deep import g\ng()", []),
        ("from ..inventory.models import Stock\ndb.add(Stock())", [(*WRITE, 2)]),
        ("from ..inventory.service import reserve as r\nr(db)", [(*CALL, 2)]),
        ("from ..inventory import service\nservice.reserve(db)", [(*CALL, 2)]),
        ("from .. import inventory\ninventory.service.reserve(db)", [(*CALL, 2)]),
        ("from ...app.inventory.service import reserve\nreserve(db)", [(*CALL, 2)]),
        ("from ..inventory import top\ntop(db)", [("CALL", "inventory", "top", 2)]),
        ("from ..inventory.service import reserve\nreserve = 1\nreserve(db)", [unknown("SHADOWED", 3)]),
        # Outside the configured modules
        ("from ..core.db import session\nfrom ... import other\nsession(other)", []),
        # Unresolved
        ("from .gone import x", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from . import gone", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from ..inventory.service import gone", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from ..inventory.service import *", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from .models import *", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from ..core import *", []),
        ("from ..inventory import reserve\nreserve(db)", [(*CALL, 2)]),
        # Above the scan root, where the same modules may have another name
        ("from ....app.inventory.service import reserve\nreserve(db)", [unknown("UNRESOLVED_IMPORT", 1)]),
        ("from .... import *", [unknown("UNRESOLVED_IMPORT", 1)]),
    ],
)
def test_relative_imports(source, expected):
    assert nested(source) == sorted(expected)


def test_relative_imports_in_a_package_file():
    source = "from .models import Order\nfrom ..inventory.service import reserve\ndb.add(Order())\nreserve(db)"
    path = "app/orders/__init__.py"
    assert nested(source, path) == [(*CALL, 4), ("WRITE", "orders", "add", 3)]


UNCLEAR = ("UNKNOWN", "", "UNKNOWN_MODEL")


@pytest.mark.parametrize(
    ("columns", "known"),
    [
        ("", []),
        ("func.now()", []),
        ("'secret'", []),
        ("column", []),
        ("alias", []),
        ("alias.id", []),
        ("Vip.id", []),
        ("User.id", []),
        ("text('secret')", []),
        ("table.c.id", []),
        ("subquery", []),
        ("subquery.c.id", []),
        ("*given", []),
        ("Order.id, *given", [ORDER]),
        ("Order.id, given", [ORDER]),
        ("Order.id, select(Stock.id).scalar_subquery()", [ORDER, READ_STOCK]),
        ("aliased(Order)", [ORDER]),
    ],
)
def test_unclear_columns(columns, known):
    assert clauses(f"select({columns})") == sorted([*known, UNCLEAR])


def test_unclear_source_of_a_count():
    for source in ("subquery", "select(Order).subquery()", "given", "sa.join(Order, Stock)"):
        assert DYNAMIC[:3] in clauses(f"select(func.count()).select_from({source})")


def test_write_statements_take_no_columns():
    assert clauses("update(Order.id)") == [UNCLEAR]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("await db.get(Stock, id)", [READ_STOCK]),
        ("self.db.get_one(Stock, (1, 2), with_for_update=True)", [READ_STOCK]),
        ("db.get(ident=id, entity=Stock)", [READ_STOCK]),
        ("db.get(Stock, id, options=[load])", [READ_STOCK, DYNAMIC[:3]]),
        ("db.get(Stock, id, **options)", [READ_STOCK, DYNAMIC[:3]]),
        # Not a session
        ("db.get(Stock)", []),
        ("db.get(key, None)", []),
        ("db.get('key', 1)", []),
        ("handlers = {}\nhandlers.get(Stock, None)", []),
        ("self.handlers.get(Stock, None)", []),
        ("db.delete(url)", []),
        # Unknown models
        ("db.get(User, id)", [UNKNOWN_MODEL := ("UNKNOWN", "", "UNKNOWN_MODEL")]),
        ("db.get(Plain, id)", [UNKNOWN_MODEL]),
        ("db.commit(); db.get(model, id)", [UNKNOWN_MODEL]),
        ("db.commit(); db.get('key', 1)", []),
        ("db.commit(); self.db.get(model, id)", []),
        # Other methods
        ("db.commit(); db.delete(item)", [UNKNOWN_MODEL]),
        ("db.commit(); db.merge(item)", [UNKNOWN_MODEL]),
        ("new = Stock()\ndb.merge(new)", [DYNAMIC[:3]]),
    ],
)
def test_session_get(body, expected):
    lines = [
        "from core.models import User",
        "from inventory.models import Plain, Stock",
        "class A:",
        "  handlers: dict[type, str] = {}",
        "  async def f(self, db, id, item, key, load, model, options, url):",
        *(f"    {line}" for line in body.split("\n")),
    ]
    assert [f[:3] for f in orders("\n".join(lines))] == sorted(expected)


def test_objects_of_other_modules_are_not_mistaken_for_sessions():
    files = {"notify/client.py": "client = Client()", "orders/x.py": "from notify.client import client\n"}
    files["orders/x.py"] += "client.get(url)\nclient.delete(url)"
    assert facts(files, "orders/x.py") == [unknown("DYNAMIC_CALL", 2), unknown("DYNAMIC_CALL", 3)]


ITEM = ("READ", "items", "select")
JOIN_FILES = {
    "orders/models.py": """
        from __future__ import annotations
        from typing import TYPE_CHECKING, Optional
        import inventory.models as stock_models
        from core.models import User
        from sqlalchemy import orm
        from sqlalchemy.orm import Mapped, mapped_column, relationship
        from inventory.models import Stock
        if TYPE_CHECKING:
            from orders.item import Item
        class Order(Base):
            __tablename__ = "orders"
            by_class = relationship(Stock, back_populates="orders")
            by_module = orm.relationship(stock_models.Stock)
            by_keyword = relationship(argument=Stock)
            by_name = relationship("Item")
            by_path = relationship("orders.item.Item", lazy="selectin")
            hinted: Mapped[list[Item]] = relationship(cascade="all")
            quoted: Mapped["list['Item']"] = relationship()
            optional: Mapped[Optional["Line"]] = relationship()
            union: Mapped[Line | None] = relationship()
            many = relationship("Item", secondary="order_items")
            many_too = relationship("Item", order_items)
            options = relationship("Item", **options)
            keyed: Mapped[dict[str, Item]] = relationship()
            late = relationship(lambda: Item)
            outside = relationship(User)
            missing = relationship("Missing")
            twice = relationship("Twice")
            custom = make_relationship("Item")
            plain: Mapped[Item]
            again = relationship("Item")
            again = other
        """,
    "orders/item.py": """
        class Item(Base):
            __tablename__ = "items"
        class Line(Base):
            __tablename__ = "lines"
        class Twice(Base):
            __tablename__ = "twice"
        """,
    "notify/models.py": "class Twice(Base):\n    __tablename__ = 'other'",
}


def joined(statement):
    source = (
        "from sqlalchemy import func, select\nfrom inventory.models import Plain, Stock\n"
        "from orders.item import Item\nfrom orders.models import Order\n"
        f"def f(db, given, flag): db.execute({statement})"
    )
    return [f[:3] for f in facts(JOIN_FILES | {"orders/x.py": source}, "orders/x.py")]


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("select(Order).join(Stock)", [ORDER, READ_STOCK]),
        ("select(Order.id).join(Stock, Order.sku == Stock.sku).where(Stock.a > 1)", [ORDER, READ_STOCK]),
        ("select(Order).outerjoin(target=Stock, onclause=Order.a == Stock.a)", [ORDER, READ_STOCK]),
        ("select(Order).join(Stock, isouter=flag, full=True).join(Item)", [ITEM, ORDER, READ_STOCK]),
        ("select(func.count()).join_from(Order, Stock, Order.a == Stock.a)", [ORDER, READ_STOCK]),
        ("select(func.count()).outerjoin_from(Order, Stock)", [ORDER, READ_STOCK]),
        ("select(func.count()).select_from(Order).join(Stock)", [ORDER, READ_STOCK]),
        ("select(Order).join(Item, Order.by_name)", [ITEM, ORDER]),
        ("select(Stock).join(Stock)", [READ_STOCK]),
    ],
)
def test_joins(statement, expected):
    assert joined(statement) == expected


@pytest.mark.parametrize(
    ("name", "table"),
    [
        ("by_class", "stock"), ("by_module", "stock"), ("by_keyword", "stock"), ("by_name", "items"),
        ("by_path", "items"), ("hinted", "items"), ("quoted", "items"), ("optional", "lines"),
        ("union", "lines"), ("many", ""), ("many_too", ""), ("options", ""), ("keyed", ""),
        ("late", ""), ("outside", ""), ("missing", ""), ("twice", ""), ("custom", ""), ("plain", ""),
        ("again", ""), ("undefined", ""),
    ],
)  # fmt: skip
def test_joins_along_relationships(name, table):
    related = ("READ", table, "select") if table else DYNAMIC[:3]
    assert joined(f"select(Order).join(Order.{name})") == sorted([ORDER, related])


@pytest.mark.parametrize(
    "arguments",
    [
        "", "given", "*given", "**given", "Plain", "Order.id == 1", "select(Order).subquery()",
        "Order, given", "Order, Order.many", "Order.by_name.and_(Order.a == 1)", "Order.by_name.of_type(given)",
    ],
)  # fmt: skip
def test_unclear_joins(arguments):
    assert joined(f"select(Order).join({arguments})") == [ORDER, DYNAMIC[:3]]


@pytest.mark.parametrize("name", ["by_name", "many", "missing"])
def test_relationships_in_conditions(name):
    assert joined(f"select(Order).where(Order.{name} == None)") == [ORDER, DYNAMIC[:3]]
    assert joined(f"select(Order.{name})") == [ORDER, UNCLEAR]
