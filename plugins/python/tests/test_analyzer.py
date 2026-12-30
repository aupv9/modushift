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
        ("from . import models", [unknown("UNRESOLVED_IMPORT", 1)]),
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
         db.execute(select(Stock).where(Stock.id == 1))
         """, [unknown("DYNAMIC_SQL", 3)]),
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
        ("self.db.execute(q)\ndb.scalars(q)\ndb.add_all(xs)\nresult.scalar()",
         [unknown("DYNAMIC_SQL", 1), unknown("DYNAMIC_SQL", 2), unknown("UNKNOWN_MODEL", 3)]),
        ("from inventory.models import Stock\ndb.get(Stock, 1)\ncache.get(key)", [unknown("DYNAMIC_SQL", 2)]),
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


def test_re_exports_are_not_followed():
    files = {
        "inventory/__init__.py": "from inventory.service import reserve",
        "orders/x.py": "from inventory import reserve\nreserve(db)",
    }
    assert facts(files, "orders/x.py") == [unknown("UNRESOLVED_IMPORT", 2)]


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
        ("item = Stock()\nself.db.add(item)", [unknown("UNKNOWN_MODEL", 4)]),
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
