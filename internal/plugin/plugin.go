package plugin

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"

	"google.golang.org/protobuf/proto"

	"github.com/aupv9/modushift/internal/contract"
	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/workspace"
)

const (
	// Protocol is the wire protocol version (TSD section 3).
	Protocol = 1

	headerSize  = 4
	maxRequest  = 40 << 20
	maxResponse = 16 << 20
	// How long to wait for pipes that a killed analyzer left open.
	pipeGrace = 2 * time.Second
)

// Analyzer describes the subprocess to run and the identity it must report.
type Analyzer struct {
	Path    string // absolute path of the executable
	Args    []string
	Name    string
	Version string
}

// PythonFastAPI returns the analyzer bundled in dir. The interpreter always
// comes from the bundle, never from PATH or the scanned project.
func PythonFastAPI(dir string) Analyzer {
	return Analyzer{
		Path:    filepath.Join(dir, "venv", "bin", "python"),
		Args:    []string{"-I", "-m", "modushift_python"},
		Name:    "python-fastapi",
		Version: "0.1.0",
	}
}

// Scan runs the analyzer once and returns its validated facts. The subprocess
// has been reaped when Scan returns.
func (a Analyzer) Scan(ctx context.Context, snapshot *workspace.Snapshot, timeout time.Duration) ([]graph.Fact, error) {
	request, err := encodeRequest(snapshot)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	cmd := exec.CommandContext(ctx, a.Path, a.Args...)
	cmd.Dir = filepath.Dir(a.Path)
	cmd.Env = []string{} // the analyzer must not see the caller's environment
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	cmd.WaitDelay = pipeGrace
	cmd.Stdin = bytes.NewReader(request)
	stdout := &limitedBuffer{limit: headerSize + maxResponse, onOverflow: cancel}
	cmd.Stdout = stdout
	// A nil Stderr goes to the null device, so it can neither block the
	// analyzer nor leak source code into our output.

	runErr := cmd.Run()
	switch {
	case stdout.overflow:
		return nil, errors.New("analyzer response is too large")
	case errors.Is(ctx.Err(), context.DeadlineExceeded):
		return nil, errors.New("analyzer timed out")
	case ctx.Err() != nil:
		return nil, errors.New("scan was canceled")
	case runErr != nil:
		return nil, errors.New("analyzer failed")
	}
	return a.decodeResponse(stdout.buf.Bytes(), snapshot)
}

func encodeRequest(snapshot *workspace.Snapshot) ([]byte, error) {
	request := &contract.ScanRequest{Protocol: Protocol}
	for id, dir := range snapshot.Config.Modules {
		request.Modules = append(request.Modules, &contract.Module{Id: id, Dir: dir})
	}
	for _, f := range snapshot.Files {
		request.Files = append(request.Files, &contract.SourceFile{Module: f.Module, Path: f.Path, Content: f.Content})
	}
	size := proto.Size(request)
	if size > maxRequest {
		return nil, errors.New("analyzer request is too large")
	}
	frame := binary.BigEndian.AppendUint32(make([]byte, 0, headerSize+size), uint32(size))
	frame, err := proto.MarshalOptions{}.MarshalAppend(frame, request)
	if err != nil {
		return nil, errors.New("cannot encode the analyzer request")
	}
	return frame, nil
}

var kinds = map[contract.FactKind]graph.Kind{
	contract.FactKind_FACT_KIND_ENDPOINT:    graph.Endpoint,
	contract.FactKind_FACT_KIND_CALL:        graph.Call,
	contract.FactKind_FACT_KIND_READ:        graph.Read,
	contract.FactKind_FACT_KIND_WRITE:       graph.Write,
	contract.FactKind_FACT_KIND_TX_PASS:     graph.TxPass,
	contract.FactKind_FACT_KIND_UNKNOWN:     graph.Unknown,
	contract.FactKind_FACT_KIND_PARSE_ERROR: graph.ParseError,
}

func (a Analyzer) decodeResponse(frame []byte, snapshot *workspace.Snapshot) ([]graph.Fact, error) {
	invalid := errors.New("analyzer sent an invalid response")
	if len(frame) <= headerSize || uint64(binary.BigEndian.Uint32(frame)) != uint64(len(frame)-headerSize) {
		return nil, invalid
	}
	var response contract.ScanResponse
	if proto.Unmarshal(frame[headerSize:], &response) != nil {
		return nil, invalid
	}
	if response.Protocol != Protocol || response.AnalyzerName != a.Name || response.AnalyzerVersion != a.Version {
		return nil, errors.New("analyzer version does not match this build")
	}

	lines := make(map[string]int, len(snapshot.Files))
	for _, f := range snapshot.Files {
		lines[f.Path] = countLines(f.Content)
	}
	if len(response.ProcessedPaths) != len(lines) {
		return nil, invalid
	}
	seen := make(map[string]bool, len(lines))
	for _, p := range response.ProcessedPaths {
		if _, ok := lines[p]; !ok || seen[p] {
			return nil, invalid
		}
		seen[p] = true
	}

	if len(response.Facts) > graph.MaxFacts {
		return nil, invalid
	}
	facts := make([]graph.Fact, 0, len(response.Facts))
	for _, f := range response.Facts {
		kind, ok := kinds[f.GetKind()]
		if !ok || int64(f.GetLine()) > int64(lines[f.GetPath()]) {
			return nil, invalid
		}
		facts = append(facts, graph.Fact{
			Kind: kind, Line: int(f.GetLine()), Path: f.GetPath(),
			Source: f.GetSource(), Symbol: f.GetSymbol(), Target: f.GetTarget(),
		})
	}
	modules := snapshot.Config.ModuleIDs()
	if graph.ValidateFacts(facts, snapshot.Paths(), modules) != nil {
		return nil, invalid
	}
	return facts, nil
}

// countLines counts lines the way Python does: LF, CRLF and CR end a line. An
// empty file counts as one line, so that line 1 always exists.
func countLines(content []byte) int {
	n := bytes.Count(content, []byte("\n")) + bytes.Count(content, []byte("\r")) - bytes.Count(content, []byte("\r\n"))
	if len(content) == 0 || (content[len(content)-1] != '\n' && content[len(content)-1] != '\r') {
		n++
	}
	return n
}

// limitedBuffer collects output and stops the process when it exceeds limit.
// The buffer is not embedded: io.Copy would use its ReadFrom method and bypass
// the limit in Write.
type limitedBuffer struct {
	buf        bytes.Buffer
	limit      int
	overflow   bool
	onOverflow func()
}

func (b *limitedBuffer) Write(p []byte) (int, error) {
	if b.buf.Len()+len(p) > b.limit {
		b.overflow = true
		b.onOverflow()
		return 0, errors.New("output limit exceeded")
	}
	return b.buf.Write(p)
}
