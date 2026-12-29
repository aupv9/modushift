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


def run_plugin(stdin: bytes) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", "-m", "modushift_python"], input=stdin, capture_output=True
    )


def framed(request: analyzer_pb2.ScanRequest) -> bytes:
    payload = request.SerializeToString()
    return len(payload).to_bytes(4, "big") + payload


def test_empty_request_gets_one_empty_response():
    result = run_plugin(framed(analyzer_pb2.ScanRequest(protocol=1)))
    assert (result.returncode, result.stderr) == (0, b"")
    assert int.from_bytes(result.stdout[:4], "big") == len(result.stdout) - 4
    assert analyzer_pb2.ScanResponse.FromString(result.stdout[4:]) == analyzer_pb2.ScanResponse(
        protocol=1, analyzer_name="python-fastapi", analyzer_version="0.1.0"
    )


def test_bad_requests_leave_stdout_empty():
    good = framed(analyzer_pb2.ScanRequest(protocol=1))
    wrong_protocol = framed(analyzer_pb2.ScanRequest(protocol=2))
    for stdin in (b"", b"\0\0", b"\0\0\0\0", good[:-1], good + b"\0", wrong_protocol):
        result = run_plugin(stdin)
        assert (result.returncode, result.stdout) == (1, b"")


def test_pos_fixture_is_consistent():
    config = json.loads((POS / "modushift.json").read_text())
    assert set(config) == {"schema", "stack", "modules", "owners"}
    assert set(config["owners"].values()) <= set(config["modules"])
    for directory in config["modules"].values():
        sources = list((POS / directory).glob("*.py"))
        assert sources
        for source in sources:
            ast.parse(source.read_bytes())  # parsed only, never imported
