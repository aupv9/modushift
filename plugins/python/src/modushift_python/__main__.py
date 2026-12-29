"""Analyzer entry point, run by the host as ``python -I -m modushift_python``."""

import sys
from typing import BinaryIO

from google.protobuf.message import DecodeError

from modushift_python import ANALYZER_NAME, ANALYZER_VERSION, PROTOCOL
from modushift_python.analyzer import analyze
from modushift_python.analyzer_pb2 import FactKind, ScanRequest, ScanResponse

HEADER_SIZE = 4
MAX_REQUEST = 40 << 20


def read_request(stream: BinaryIO) -> ScanRequest:
    header = stream.read(HEADER_SIZE)
    size = int.from_bytes(header, "big")
    if len(header) != HEADER_SIZE or not 0 < size <= MAX_REQUEST:
        raise ValueError("bad frame")
    payload = stream.read(size)
    if len(payload) != size or stream.read(1):
        raise ValueError("bad frame")
    request = ScanRequest.FromString(payload)
    if request.protocol != PROTOCOL:
        raise ValueError("unsupported protocol")
    return request


def respond(request: ScanRequest) -> bytes:
    response = ScanResponse(
        protocol=PROTOCOL,
        analyzer_name=ANALYZER_NAME,
        analyzer_version=ANALYZER_VERSION,
        processed_paths=[f.path for f in request.files],
    )
    facts = analyze(
        {m.id: m.dir for m in request.modules},
        [(f.module, f.path, f.content) for f in request.files],
    )
    for fact in facts:
        response.facts.add(
            kind=FactKind.Value(f"FACT_KIND_{fact.kind}"),
            source=fact.source,
            target=fact.target,
            symbol=fact.symbol,
            path=fact.path,
            line=fact.line,
        )
    payload = response.SerializeToString()
    return len(payload).to_bytes(HEADER_SIZE, "big") + payload


def main() -> int:
    try:
        request = read_request(sys.stdin.buffer)
    except (ValueError, DecodeError):
        print("BAD_REQUEST", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(respond(request))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
