package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/aupv9/modushift/internal/plugin"
	"github.com/aupv9/modushift/internal/report"
)

var update = flag.Bool("update", false, "rewrite examples/expected")

const (
	posDir      = "../../examples/pos"
	expectedDir = "../../examples/expected"
	config      = `{"schema":1,"stack":"fastapi-sqlalchemy","modules":{"inventory":"inventory","notify":"notify","orders":"orders"},"owners":{"orders":"orders","stock":"inventory"}}`
)

// pythonAnalyzer runs the real plugin from the development environment.
func pythonAnalyzer(t *testing.T) plugin.Analyzer {
	t.Helper()
	path, err := filepath.Abs("../../plugins/python/.venv/bin/python")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); err != nil {
		t.Fatal("the Python environment is missing, run: make setup")
	}
	analyzer := plugin.PythonFastAPI("")
	analyzer.Path = path
	return analyzer
}

func tempDir(t *testing.T) string {
	t.Helper()
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	return dir
}

// copyPOS returns a copy of the POS fixture with some files replaced.
func copyPOS(t *testing.T, changes map[string]string) string {
	t.Helper()
	root := filepath.Join(tempDir(t), "pos")
	if err := os.CopyFS(root, os.DirFS(posDir)); err != nil {
		t.Fatal(err)
	}
	for name, content := range changes {
		if err := os.WriteFile(filepath.Join(root, name), []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

type result struct {
	exit           int
	stdout, stderr string
	out            string
}

func scan(t *testing.T, root string, extra ...string) result {
	t.Helper()
	out := filepath.Join(tempDir(t), "scan")
	args := append([]string{"scan", "--root", root, "--config", filepath.Join(root, "modushift.json"), "--out", out}, extra...)
	return execute(t, out, args)
}

func makePlan(t *testing.T, reportPath, module string) result {
	t.Helper()
	out := filepath.Join(tempDir(t), "plan")
	return execute(t, out, []string{"plan", "--report", reportPath, "--module", module, "--out", out})
}

func execute(t *testing.T, out string, args []string) result {
	t.Helper()
	var stdout, stderr bytes.Buffer
	exit := run(t.Context(), args, &stdout, &stderr, pythonAnalyzer(t))
	return result{exit, stdout.String(), stderr.String(), out}
}

func (r result) read(t *testing.T, name string) []byte {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(r.out, name))
	if err != nil {
		t.Fatalf("exit %d, stderr %q: %v", r.exit, r.stderr, err)
	}
	return data
}

func (r result) report(t *testing.T) *report.Report {
	t.Helper()
	var decoded report.Report
	if err := json.Unmarshal(r.read(t, "report.json"), &decoded); err != nil {
		t.Fatal(err)
	}
	return &decoded
}

func (r result) want(t *testing.T, exit int, stdout, stderrPrefix string) {
	t.Helper()
	if r.exit != exit || r.stdout != stdout || !strings.HasPrefix(r.stderr, stderrPrefix) || (stderrPrefix == "") != (r.stderr == "") {
		t.Errorf("exit = %d, stdout = %q, stderr = %q; want %d, %q, %q", r.exit, r.stdout, r.stderr, exit, stdout, stderrPrefix)
	}
	if stdout == "" {
		if _, err := os.Lstat(r.out); err == nil {
			t.Error("output was created despite the failure")
		}
	}
	if entries, _ := filepath.Glob(filepath.Join(filepath.Dir(r.out), ".modushift-*")); len(entries) > 0 {
		t.Errorf("staging was left behind: %v", entries)
	}
}

const (
	scanFiles = "report.json\nreport.md\n"
	planFiles = "plan.json\nplan.md\n"
)

func TestPOSGolden(t *testing.T) {
	s := scan(t, copyPOS(t, nil))
	s.want(t, 0, scanFiles, "")
	p := makePlan(t, filepath.Join(s.out, "report.json"), "inventory")
	p.want(t, 0, planFiles, "")

	for name, r := range map[string]result{"report.json": s, "report.md": s, "plan.json": p, "plan.md": p} {
		got := r.read(t, name)
		golden := filepath.Join(expectedDir, name)
		if *update {
			if err := os.MkdirAll(expectedDir, 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(golden, got, 0o644); err != nil {
				t.Fatal(err)
			}
		}
		want, err := os.ReadFile(golden)
		if err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(got, want) {
			t.Errorf("%s differs from %s:\n%s", name, golden, got)
		}
	}
}

// Conclusions required by PRD section 5.
func TestPOSVariants(t *testing.T) {
	const ordersWritesStock = "from sqlalchemy import update\nfrom inventory.models import Stock\ndef f(db):\n    db.execute(update(Stock))\n"
	const addVariable = "from orders.models import Order\ndef f(db):\n    order = Order()\n    order.sku = 'a'\n    db.add(order)\n"
	const addParameter = "def f(db, order):\n    db.add(order)\n"
	const statementVariable = "from sqlalchemy import select\nfrom orders.models import Order\ndef f(db, flag):\n" +
		"    stmt = select(Order)\n    if flag:\n        stmt = stmt.where(Order.id == 1)\n    return db.scalars(stmt).all()\n"
	const repository = "from sqlalchemy import select\nfrom .models import Order\nclass Repository:\n" +
		"    def __init__(self, db):\n        self.db = db\n    def all(self):\n        return self.db.scalars(select(Order))\n"
	const relativeForeignWrite = "from ..inventory.models import Stock\ndef f(uow):\n    uow.db.add(Stock())\n"
	const reExport = "from .models import Stock\n"
	const columns = "from sqlalchemy import func, select\nfrom orders.models import Order\ndef f(db):\n" +
		"    return db.execute(select(func.count(Order.id)).where(Order.id > 1))\n"
	const get = "from orders.models import Order\ndef f(db):\n    return db.get(Order, 1)\n"
	const foreignJoin = "from sqlalchemy import select\nfrom inventory.models import Stock\nfrom orders.models import Order\n" +
		"def f(db):\n    return db.scalars(select(Order).join(Stock, Order.id == Stock.id))\n"
	statuses := func(inventory, notify, orders string) map[string]string {
		return map[string]string{"inventory": inventory, "notify": notify, "orders": orders}
	}
	tests := []struct {
		name     string
		changes  map[string]string
		flags    []string
		exit     int
		stderr   string
		statuses map[string]string
	}{
		{"baseline", nil, []string{"--fail-on", "blocker"}, 0, "", statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"foreign write", map[string]string{"orders/extra.py": ordersWritesStock}, nil, 0, "",
			statuses("BLOCKED", "CANDIDATE", "BLOCKED")},
		{"foreign write with policy", map[string]string{"orders/extra.py": ordersWritesStock}, []string{"--fail-on", "blocker"},
			1, "POLICY_BLOCKER", statuses("BLOCKED", "CANDIDATE", "BLOCKED")},
		{"unused import", map[string]string{"orders/extra.py": "from inventory.models import Stock\n"}, nil, 0, "",
			statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"model in a variable", map[string]string{"orders/extra.py": addVariable}, nil, 0, "",
			statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"statement in a variable", map[string]string{"orders/extra.py": statementVariable}, nil, 0, "",
			statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"repository class", map[string]string{"orders/extra.py": repository}, nil, 0, "",
			statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"foreign write through a relative import", map[string]string{"orders/extra.py": relativeForeignWrite}, nil, 0, "",
			statuses("BLOCKED", "CANDIDATE", "BLOCKED")},
		{"foreign write through a re-export", map[string]string{"inventory/__init__.py": reExport,
			"orders/extra.py": "from inventory import Stock\ndef f(db):\n    db.add(Stock())\n"}, nil, 0, "",
			statuses("BLOCKED", "CANDIDATE", "BLOCKED")},
		{"columns", map[string]string{"orders/extra.py": columns}, nil, 0, "", statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"session get", map[string]string{"orders/extra.py": get}, nil, 0, "", statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"foreign join", map[string]string{"orders/extra.py": foreignJoin}, nil, 0, "", statuses("REVIEW", "CANDIDATE", "REVIEW")},
		{"unknown model", map[string]string{"orders/extra.py": addParameter}, nil, 0, "",
			statuses("REVIEW", "REVIEW", "REVIEW")},
		{"parse error", map[string]string{"orders/extra.py": "def ("}, nil, 4, "PARTIAL", statuses("REVIEW", "REVIEW", "REVIEW")},
		{"partial wins over policy", map[string]string{"orders/extra.py": ordersWritesStock, "notify/bad.py": "def ("},
			[]string{"--fail-on", "blocker"}, 4, "PARTIAL", statuses("BLOCKED", "REVIEW", "BLOCKED")},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()
			r := scan(t, copyPOS(t, tt.changes), tt.flags...)
			r.want(t, tt.exit, scanFiles, tt.stderr)
			if got := r.report(t).Statuses; !maps.Equal(got, tt.statuses) {
				t.Errorf("statuses = %v, want %v", got, tt.statuses)
			}
			// A plan can always be made, whatever the status.
			makePlan(t, filepath.Join(r.out, "report.json"), "orders").want(t, 0, planFiles, "")
		})
	}
}

func TestScanEmptyModules(t *testing.T) {
	root := filepath.Join(tempDir(t), "empty")
	for _, m := range []string{"inventory", "notify", "orders"} {
		if err := os.MkdirAll(filepath.Join(root, m), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(root, "modushift.json"), []byte(config), 0o644); err != nil {
		t.Fatal(err)
	}
	r := scan(t, root)
	r.want(t, 4, scanFiles, "PARTIAL")
	if got := r.report(t).Empty; !slices.Equal(got, []string{"inventory", "notify", "orders"}) {
		t.Errorf("empty = %v", got)
	}
	makePlan(t, filepath.Join(r.out, "report.json"), "notify").want(t, 0, planFiles, "")
}

// Scanning must not run project code or leak its literals and location.
func TestScanIsPrivate(t *testing.T) {
	root := copyPOS(t, nil)
	marker := filepath.Join(root, "executed")
	hostile := "import pathlib\npathlib.Path(" + `"` + marker + `"` + ").touch()\nTOKEN = 'hunter2'\nx = '\\d'\ndb.execute('select hunter2')\n"
	for _, name := range []string{"orders/evil.py", "modushift_python.py", "sitecustomize.py", "ast.py"} {
		if err := os.WriteFile(filepath.Join(root, name), []byte(hostile), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	analyzer := pythonAnalyzer(t)
	out := filepath.Join(tempDir(t), "scan")
	t.Chdir(root)
	t.Setenv("PYTHONPATH", root)
	var stdout, stderr bytes.Buffer
	exit := run(t.Context(), []string{"scan", "--root", ".", "--config", "modushift.json", "--out", out}, &stdout, &stderr, analyzer)
	r := result{exit, stdout.String(), stderr.String(), out}
	r.want(t, 0, scanFiles, "")
	if _, err := os.Stat(marker); err == nil {
		t.Error("project code was executed")
	}
	for _, name := range []string{"report.json", "report.md"} {
		for _, secret := range []string{"hunter2", root} {
			if bytes.Contains(r.read(t, name), []byte(secret)) {
				t.Errorf("%s contains %q", name, secret)
			}
		}
	}
}

func TestRunFailures(t *testing.T) {
	root := copyPOS(t, nil)
	bad := copyPOS(t, map[string]string{"modushift.json": `{"schema":1}`})
	scan(t, bad).want(t, 2, "", "INVALID_INPUT: config")
	scan(t, filepath.Join(root, "missing")).want(t, 2, "", "INVALID_INPUT")

	inside := filepath.Join(root, "out")
	execute(t, inside, []string{"scan", "--root", root, "--config", filepath.Join(root, "modushift.json"), "--out", inside}).
		want(t, 2, "", "INVALID_INPUT: --out")

	out := filepath.Join(tempDir(t), "scan")
	args := []string{"scan", "--root", root, "--config", filepath.Join(root, "modushift.json"), "--out", out}
	var stdout, stderr bytes.Buffer
	exit := run(t.Context(), args, &stdout, &stderr, plugin.PythonFastAPI("/nonexistent"))
	result{exit, stdout.String(), stderr.String(), out}.want(t, 3, "", "EXEC_ERROR")

	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	stderr.Reset()
	exit = run(ctx, args, &stdout, &stderr, pythonAnalyzer(t))
	result{exit, stdout.String(), stderr.String(), out}.want(t, 3, "", "EXEC_ERROR")
}

func TestPlanRejectsTamperedReports(t *testing.T) {
	data, err := os.ReadFile(filepath.Join(expectedDir, "report.json"))
	if err != nil {
		t.Fatal(err)
	}
	valid := string(data)
	write := func(t *testing.T, content string) string {
		p := filepath.Join(tempDir(t), "report.json")
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
		return p
	}
	var compact bytes.Buffer
	if err := json.Compact(&compact, data); err != nil {
		t.Fatal(err)
	}
	makePlan(t, write(t, compact.String()), "notify").want(t, 0, planFiles, "") // layout is free
	makePlan(t, write(t, valid), "missing").want(t, 2, "", "INVALID_INPUT: --module")

	replace := func(old, new string) string {
		if !strings.Contains(valid, old) {
			t.Fatalf("report does not contain %q", old)
		}
		return strings.Replace(valid, old, new, 1)
	}
	for name, content := range map[string]string{
		"not JSON":        "report",
		"schema":          replace(`"schema": 1`, `"schema": 2`),
		"protocol":        replace(`"protocol": 1`, `"protocol": 2`),
		"analyzer":        replace(`"python-fastapi"`, `"other"`),
		"extra field":     replace(`"schema": 1`, `"schema": 1, "x": 1`),
		"renamed field":   replace(`"partial"`, `"Partial"`),
		"null":            replace(`"empty": []`, `"empty": null`),
		"status":          replace(`"notify": "CANDIDATE"`, `"notify": "BLOCKED"`),
		"level":           replace(`"level": "REVIEW"`, `"level": "BLOCKED"`),
		"partial":         replace(`"partial": false`, `"partial": true`),
		"candidates":      replace("\"candidates\": [\n    \"notify\"\n  ]", `"candidates": []`),
		"evidence":        replace("\"evidence\": [\n        5", "\"evidence\": [\n        99"),
		"fact kind":       replace(`"kind": "CALL"`, `"kind": "IMPORT"`),
		"fact path":       replace(`"path": "orders/router.py"`, `"path": "../router.py"`),
		"owner":           replace(`"stock": "inventory"`, `"stock": "nobody"`),
		"owner changed":   replace(`"stock": "inventory"`, `"stock": "notify"`),
		"fingerprint":     replace(`"fingerprint": "`, `"fingerprint": "x`),
		"markup in files": replace(`"notify/router.py": "notify"`, `"<b>.py": "notify"`),
	} {
		t.Run(name, func(t *testing.T) {
			makePlan(t, write(t, content), "notify").want(t, 2, "", "INVALID_INPUT: report")
		})
	}
}
