package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestRun(t *testing.T) {
	scan := func(extra ...string) []string {
		return append([]string{"scan", "--root", "r", "--config", "c", "--out", "o"}, extra...)
	}
	tests := []struct {
		name       string
		args       []string
		wantExit   int
		wantStdout string // prefix
		wantStderr string // prefix
	}{
		{"version", []string{"version"}, 0, "modushift 0.1.0 protocol 1 schema 1\n", ""},
		{"root help", []string{"--help"}, 0, "Usage:", ""},
		{"version help", []string{"version", "--help"}, 0, "Usage:", ""},
		{"scan help", []string{"scan", "--help"}, 0, "Usage:", ""},
		{"plan help", []string{"plan", "--help"}, 0, "Usage:", ""},

		{"no command", nil, 2, "", "INVALID_INPUT"},
		{"unknown command", []string{"apply"}, 2, "", "INVALID_INPUT"},
		{"version extra arg", []string{"version", "x"}, 2, "", "INVALID_INPUT"},
		{"scan missing flag", []string{"scan", "--root", "r", "--config", "c"}, 2, "", "INVALID_INPUT: --out is required"},
		{"scan missing value", []string{"scan", "--root", "--config", "c", "--out", "o"}, 2, "", "INVALID_INPUT: --root needs a value"},
		{"scan empty value", []string{"scan", "--root", "", "--config", "c", "--out", "o"}, 2, "", "INVALID_INPUT: --root needs a value"},
		{"scan repeated flag", scan("--root", "r"), 2, "", "INVALID_INPUT: --root was given more than once"},
		{"scan repeated optional flag", scan("--timeout", "1", "--timeout", "1"), 2, "", "INVALID_INPUT: --timeout was given more than once"},
		{"scan unknown flag", scan("--verbose", "1"), 2, "", "INVALID_INPUT"},
		{"scan extra arg", scan("x"), 2, "", "INVALID_INPUT"},
		{"scan bad fail-on", scan("--fail-on", "review"), 2, "", "INVALID_INPUT: --fail-on"},
		{"plan missing flag", []string{"plan", "--report", "r", "--out", "o"}, 2, "", "INVALID_INPUT: --module is required"},
		{"plan bad module", []string{"plan", "--report", "r", "--module", "Bad", "--out", "o"}, 2, "", "INVALID_INPUT: --module"},

		{"scan not implemented", scan(), 3, "", "EXEC_ERROR"},
		{"plan not implemented", []string{"plan", "--report", "r", "--module", "m", "--out", "o"}, 3, "", "EXEC_ERROR"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var stdout, stderr bytes.Buffer
			if got := run(tt.args, &stdout, &stderr); got != tt.wantExit {
				t.Errorf("exit = %d, want %d (stderr %q)", got, tt.wantExit, stderr.String())
			}
			checkOutput(t, "stdout", stdout.String(), tt.wantStdout)
			checkOutput(t, "stderr", stderr.String(), tt.wantStderr)
		})
	}
}

func checkOutput(t *testing.T, name, got, wantPrefix string) {
	t.Helper()
	if wantPrefix == "" && got != "" {
		t.Errorf("%s = %q, want empty", name, got)
	}
	if !strings.HasPrefix(got, wantPrefix) {
		t.Errorf("%s = %q, want prefix %q", name, got, wantPrefix)
	}
}

func TestParseScanTimeout(t *testing.T) {
	base := []string{"--root", "r", "--config", "c", "--out", "o"}
	if opts, _, err := parseScan(base); err != nil || opts.timeoutSeconds != 120 || opts.failOnBlocker {
		t.Errorf("defaults = %+v, %v", opts, err)
	}
	for value, want := range map[string]int{"1": 1, "600": 600} {
		opts, _, err := parseScan(append(base[:6:6], "--timeout", value))
		if err != nil || opts.timeoutSeconds != want {
			t.Errorf("--timeout %s = %d, %v", value, opts.timeoutSeconds, err)
		}
	}
	for _, value := range []string{"0", "601", "-1", "+5", "1.5", "10s", "99999999999999999999"} {
		if _, _, err := parseScan(append(base[:6:6], "--timeout", value)); err == nil {
			t.Errorf("--timeout %s was accepted", value)
		}
	}
}
