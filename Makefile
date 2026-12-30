# Always use the pinned toolchain, even when a newer Go is installed.
export GOTOOLCHAIN := go1.25.14

UV := uv --project plugins/python
PROTOC := $(UV) run --locked python -I -m grpc_tools.protoc
GO_PKG := github.com/aupv9/modushift/internal/contract
SAMPLE := contracts/testdata/scan_response
# The binary looks for its analyzer in this directory next to itself.
BUNDLE := $(CURDIR)/bin/python-fastapi/venv

.PHONY: setup build generate golden lint test check benchmark

setup:
	go mod download
	$(UV) sync --locked

build:
	go build -trimpath -o bin/modushift ./cmd/modushift
	UV_PROJECT_ENVIRONMENT=$(BUNDLE) $(UV) sync --locked --no-dev --no-editable \
		--compile-bytecode --reinstall-package modushift-python

generate:
	go build -o bin/protoc-gen-go google.golang.org/protobuf/cmd/protoc-gen-go
	$(PROTOC) -I contracts --plugin=bin/protoc-gen-go \
		--go_out=internal/contract --go_opt=paths=source_relative --go_opt=Manalyzer.proto=$(GO_PKG) \
		--python_out=plugins/python/src/modushift_python analyzer.proto
	$(PROTOC) -I contracts --deterministic_output \
		--encode=modushift.analyzer.v1.ScanResponse analyzer.proto < $(SAMPLE).txtpb > $(SAMPLE).binpb

# Review the diff of examples/expected before committing it.
golden:
	go test ./cmd/modushift -run TestPOSGolden -update

lint:
	@test -z "$$(gofmt -l cmd internal)" || { gofmt -l cmd internal; exit 1; }
	go vet ./...

test:
	go test ./...
	$(UV) run --locked pytest -q plugins/python/tests

check: lint build test

benchmark: build
	$(UV) run --locked python -I benchmarks/run.py
