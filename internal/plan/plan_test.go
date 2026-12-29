package plan

import (
	"reflect"
	"testing"

	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/report"
)

func fact(kind graph.Kind, source, target, symbol string) graph.Fact {
	return graph.Fact{Kind: kind, Line: 1, Path: source + ".py", Source: source, Symbol: symbol, Target: target}
}

func TestBuild(t *testing.T) {
	r := report.Build(report.Input{
		Fingerprint: "f",
		Modules:     []string{"a", "b", "c", "d"},
		Files:       map[string]string{"a.py": "a", "b.py": "b", "c.py": "c", "d.py": "d"},
		Owners:      map[string]string{"t": "a", "u": "a"},
		Facts: []graph.Fact{
			fact(graph.Call, "a", "b", "f"), fact(graph.Call, "b", "a", "f"), fact(graph.TxPass, "a", "b", "f"),
			fact(graph.Call, "d", "a", "f"),
			fact(graph.Write, "a", "t", "add"), fact(graph.Write, "b", "t", "add"),
			fact(graph.Write, "a", "u", "add"), fact(graph.Write, "b", "u", "add"),
			fact(graph.Read, "b", "t", "select"),
		},
	})
	p, err := Build(r, "a")
	if err != nil {
		t.Fatal(err)
	}
	// R02 and R03 match two tables each but add their steps once.
	want := &Plan{
		FindingIndexes: []int{0, 1, 2, 3, 4, 5, 6}, Fingerprint: "f", Module: "a", Schema: 1, Status: "BLOCKED",
		Incoming: []string{"b", "d"}, Outgoing: []string{"b"}, ReadTables: []string{}, WriteTables: []string{"t", "u"},
		Steps: []string{"CONFIRM_BOUNDARY", "BREAK_CYCLE", "ROUTE_TO_OWNER", "SINGLE_WRITER", "TRACE_TRANSACTION", "CONFIRM_DATA_ACCESS", "RESCAN"},
		Tests: []string{"CHARACTERIZATION", "NO_CYCLE", "OWNER_WRITE", "CONCURRENT_WRITE", "ROLLBACK", "DATA_CONTRACT"},
	}
	if !reflect.DeepEqual(p, want) {
		t.Errorf("plan = %+v\nwant %+v", p, want)
	}

	p, err = Build(r, "c")
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(p.Steps, []string{"CONFIRM_BOUNDARY", "DESIGN_PORT"}) ||
		!reflect.DeepEqual(p.Tests, []string{"CHARACTERIZATION", "CONTRACT"}) || len(p.FindingIndexes) != 0 {
		t.Errorf("candidate plan = %+v", p)
	}
	if _, err := Build(r, "z"); err == nil {
		t.Error("unknown module accepted")
	}
}

func TestEveryCodeIsDescribed(t *testing.T) {
	if len(descriptions) != 19 {
		t.Errorf("%d descriptions, want 19 distinct codes", len(descriptions))
	}
}
