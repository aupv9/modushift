import ast
import json
import subprocess
import sys
from pathlib import Path

from google.protobuf import text_format

from modushift_python import analyzer_pb2

REPO = Path(__file__).resolve().parents[3]
TESTDATA = REPO / "contracts" / "testdata"
POS = REPO / "examples" / "pos"


def test_scan_response_wire_format():
    want = text_format.Parse(
        (TESTDATA / "scan_response.txtpb").read_text(), analyzer_pb2.ScanResponse()
    )
    wire = (TESTDATA / "scan_response.binpb").read_bytes()
    assert analyzer_pb2.ScanResponse.FromString(wire) == want
    assert want.SerializeToString(deterministic=True) == wire


def test_runs_in_isolated_mode_with_clean_stdout():
    result = subprocess.run(
        [sys.executable, "-I", "-m", "modushift_python"], input=b"", capture_output=True
    )
    assert result.returncode == 1
    assert result.stdout == b""


def test_pos_fixture_is_consistent():
    config = json.loads((POS / "modushift.json").read_text())
    assert set(config) == {"schema", "stack", "modules", "owners"}
    assert set(config["owners"].values()) <= set(config["modules"])
    for directory in config["modules"].values():
        sources = list((POS / directory).glob("*.py"))
        assert sources
        for source in sources:
            ast.parse(source.read_bytes())  # parsed only, never imported
