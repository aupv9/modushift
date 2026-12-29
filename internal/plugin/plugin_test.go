package plugin

import (
	"context"
	"encoding/binary"
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"

	"google.golang.org/protobuf/proto"

	"github.com/aupv9/modushift/internal/contract"
	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/workspace"
)

// The test binary doubles as the fake analyzer: "fake-analyzer MODE [ARG]".
func TestMain(m *testing.M) {
	if len(os.Args) > 2 && os.Args[1] == "fake-analyzer" {
		os.Exit(fakeAnalyzer(os.Args[2]))
	}
	os.Exit(m.Run())
}

func frame(payload []byte) []byte {
	return append(binary.BigEndian.AppendUint32(nil, uint32(len(payload))), payload...)
}

func validResponse() *contract.ScanResponse {
	return &contract.ScanResponse{
		Protocol: 1, AnalyzerName: "fake", AnalyzerVersion: "9",
		ProcessedPaths: []string{"b/y.py", "a/x.py"},
		Facts: []*contract.Fact{
			{Kind: contract.FactKind_FACT_KIND_CALL, Source: "a", Target: "b", Symbol: "f", Path: "a/x.py", Line: 2},
		},
	}
}

var responseEdits = map[string]func(*contract.ScanResponse){
	"protocol":       func(r *contract.ScanResponse) { r.Protocol = 2 },
	"name":           func(r *contract.ScanResponse) { r.AnalyzerName = "other" },
	"version":        func(r *contract.ScanResponse) { r.AnalyzerVersion = "8" },
	"missing path":   func(r *contract.ScanResponse) { r.ProcessedPaths = r.ProcessedPaths[:1] },
	"repeated path":  func(r *contract.ScanResponse) { r.ProcessedPaths[0] = "a/x.py" },
	"foreign path":   func(r *contract.ScanResponse) { r.ProcessedPaths[0] = "c/z.py" },
	"unknown enum":   func(r *contract.ScanResponse) { r.Facts[0].Kind = 99 },
	"zero enum":      func(r *contract.ScanResponse) { r.Facts[0].Kind = 0 },
	"line past end":  func(r *contract.ScanResponse) { r.Facts[0].Line = 3 },
	"line zero":      func(r *contract.ScanResponse) { r.Facts[0].Line = 0 },
	"wrong source":   func(r *contract.ScanResponse) { r.Facts[0].Source = "b" },
	"unknown target": func(r *contract.ScanResponse) { r.Facts[0].Target = "c" },
}

func fakeAnalyzer(mode string) int {
	input, _ := io.ReadAll(os.Stdin)
	response := validResponse()
	if edit, ok := responseEdits[mode]; ok {
		edit(response)
	}
	payload, _ := proto.Marshal(response)
	switch mode {
	case "check request":
		var request contract.ScanRequest
		if len(os.Environ()) != 0 || proto.Unmarshal(input[4:], &request) != nil ||
			len(request.Files) != 2 || len(request.Modules) != 2 || string(request.Files[0].Content) != "1\n2" {
			return 1
		}
	case "silent":
		return 0
	case "empty frame":
		payload = nil
	case "truncated":
		os.Stdout.Write(frame(payload)[:10])
		return 0
	case "trailing byte":
		os.Stdout.Write(append(frame(payload), 0))
		return 0
	case "two frames":
		os.Stdout.Write(append(frame(payload), frame(payload)...))
		return 0
	case "garbage":
		payload = []byte("\xff\xff\xff")
	case "exit 1":
		os.Stdout.Write(frame(payload))
		return 1
	case "crash":
		syscall.Kill(os.Getpid(), syscall.SIGKILL)
	case "too large":
		chunk := make([]byte, 1<<20)
		for { // never stops by itself
			os.Stdout.Write(chunk)
		}
	case "noisy stderr":
		os.Stderr.Write(make([]byte, 1<<20))
	case "hang":
		// The child shares our process group and must die with us.
		child := exec.Command("/bin/sleep", "60")
		child.Stdout = os.Stdout
		child.Start()
		os.WriteFile(os.Args[3], []byte(strconv.Itoa(child.Process.Pid)), 0o644)
		time.Sleep(time.Minute)
	}
	os.Stdout.Write(frame(payload))
	return 0
}

func fake(t *testing.T, mode string, args ...string) Analyzer {
	t.Helper()
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	return Analyzer{Path: exe, Args: append([]string{"fake-analyzer", mode}, args...), Name: "fake", Version: "9"}
}

func snapshot() *workspace.Snapshot {
	return &workspace.Snapshot{
		Config: &workspace.Config{Modules: map[string]string{"a": "a", "b": "b"}},
		Files:  []workspace.File{{Module: "a", Path: "a/x.py", Content: []byte("1\n2")}, {Module: "b", Path: "b/y.py"}},
	}
}

func TestScanAccepts(t *testing.T) {
	for _, mode := range []string{"ok", "check request", "noisy stderr"} {
		facts, err := fake(t, mode).Scan(t.Context(), snapshot(), 20*time.Second)
		want := graph.Fact{Kind: graph.Call, Line: 2, Path: "a/x.py", Source: "a", Symbol: "f", Target: "b"}
		if err != nil || len(facts) != 1 || facts[0] != want {
			t.Errorf("%s: facts = %v, error = %v", mode, facts, err)
		}
	}
}

func TestScanRejects(t *testing.T) {
	modes := []string{"silent", "empty frame", "truncated", "trailing byte", "two frames", "garbage", "exit 1", "crash", "too large"}
	for mode := range responseEdits {
		modes = append(modes, mode)
	}
	for _, mode := range modes {
		t.Run(mode, func(t *testing.T) {
			t.Parallel()
			if _, err := fake(t, mode).Scan(t.Context(), snapshot(), 20*time.Second); err == nil {
				t.Error("accepted")
			} else if strings.Contains(err.Error(), "timed out") {
				t.Errorf("error = %v", err)
			}
		})
	}
	if _, err := (Analyzer{Path: "/nonexistent"}).Scan(t.Context(), snapshot(), time.Second); err == nil {
		t.Error("missing analyzer accepted")
	}
}

func TestScanStopsTheProcessGroup(t *testing.T) {
	stop := map[string]func(pidFile string) (context.Context, time.Duration){
		"timed out": func(string) (context.Context, time.Duration) { return context.Background(), time.Second },
		"canceled": func(pidFile string) (context.Context, time.Duration) {
			ctx, cancel := context.WithCancel(context.Background())
			go func() {
				for { // cancel once the grandchild is running
					if data, _ := os.ReadFile(pidFile); len(data) > 0 {
						cancel()
						return
					}
					time.Sleep(10 * time.Millisecond)
				}
			}()
			return ctx, 20 * time.Second
		},
	}
	for want, setup := range stop {
		t.Run(want, func(t *testing.T) {
			t.Parallel()
			pidFile := t.TempDir() + "/pid"
			ctx, timeout := setup(pidFile)
			_, err := fake(t, "hang", pidFile).Scan(ctx, snapshot(), timeout)
			if err == nil || !strings.Contains(err.Error(), want) {
				t.Fatalf("error = %v, want %q", err, want)
			}
			data, err := os.ReadFile(pidFile)
			if err != nil {
				t.Fatal(err)
			}
			pid, _ := strconv.Atoi(string(data))
			for deadline := time.Now().Add(5 * time.Second); running(pid); time.Sleep(10 * time.Millisecond) {
				if time.Now().After(deadline) {
					t.Fatal("grandchild is still running")
				}
			}
		})
	}
}

// running ignores zombies, which nobody may reap inside a container.
func running(pid int) bool {
	out, err := exec.Command("ps", "-o", "stat=", "-p", strconv.Itoa(pid)).Output()
	state := strings.TrimSpace(string(out))
	return err == nil && state != "" && !strings.HasPrefix(state, "Z")
}

func TestCountLines(t *testing.T) {
	for content, want := range map[string]int{"": 1, "a": 1, "a\n": 1, "a\nb": 2, "a\r\nb\r\n": 2, "a\rb": 2, "\n\n": 2} {
		if got := countLines([]byte(content)); got != want {
			t.Errorf("countLines(%q) = %d, want %d", content, got, want)
		}
	}
}
