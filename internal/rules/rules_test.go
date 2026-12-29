package rules

import (
	"reflect"
	"testing"

	"github.com/aupv9/modushift/internal/graph"
)

var modules = []string{"a", "b", "c"}

func fact(kind graph.Kind, source, target string, line int) graph.Fact {
	symbol := map[graph.Kind]string{
		graph.Call: "f", graph.TxPass: "f", graph.Read: "select", graph.Write: "add",
		graph.Unknown: "DYNAMIC_SQL", graph.ParseError: "SYNTAX",
	}[kind]
	return graph.Fact{Kind: kind, Line: line, Path: source + "/x.py", Source: source, Symbol: symbol, Target: target}
}

func TestEvaluate(t *testing.T) {
	const c, r, b = Candidate, Review, Blocked
	owners := map[string]string{"t": "a"}
	tests := []struct {
		name     string
		facts    []graph.Fact
		empty    []string
		findings []Finding
		statuses [3]string // a, b, c
	}{
		{"nothing", nil, nil, []Finding{}, [3]string{c, c, c}},
		{"one-way call", []graph.Fact{fact(graph.Call, "a", "b", 1)}, nil, []Finding{}, [3]string{c, c, c}},
		{"R01 cycle excludes outside calls",
			[]graph.Fact{fact(graph.Call, "a", "b", 1), fact(graph.Call, "a", "c", 2), fact(graph.Call, "b", "a", 1)}, nil,
			[]Finding{{[]int{0, 2}, b, []string{"a", "b"}, "", "R01"}}, [3]string{b, b, c}},
		{"owner writes", []graph.Fact{fact(graph.Write, "a", "t", 1)}, nil, []Finding{}, [3]string{c, c, c}},
		{"R02 wrong writer", []graph.Fact{fact(graph.Write, "b", "t", 1)}, nil,
			[]Finding{{[]int{0}, b, []string{"a", "b"}, "t", "R02"}}, [3]string{b, b, c}},
		{"R02 and R03 together", []graph.Fact{fact(graph.Write, "a", "t", 1), fact(graph.Write, "b", "t", 1)}, nil,
			[]Finding{{[]int{1}, b, []string{"a", "b"}, "t", "R02"}, {[]int{0, 1}, b, []string{"a", "b"}, "t", "R03"}},
			[3]string{b, b, c}},
		{"R03 without owner also gives R05", []graph.Fact{fact(graph.Write, "b", "u", 1), fact(graph.Write, "c", "u", 1)}, nil,
			[]Finding{{[]int{0, 1}, b, []string{"b", "c"}, "u", "R03"}, {[]int{0, 1}, r, []string{"b", "c"}, "u", "R05"}},
			[3]string{c, b, b}},
		{"R04 groups by directed pair",
			[]graph.Fact{fact(graph.Call, "a", "b", 1), fact(graph.TxPass, "a", "b", 1), fact(graph.Call, "a", "b", 2), fact(graph.TxPass, "a", "b", 2)}, nil,
			[]Finding{{[]int{1, 3}, r, []string{"a", "b"}, "a->b", "R04"}}, [3]string{r, r, c}},
		{"R05 foreign read", []graph.Fact{fact(graph.Read, "a", "t", 1), fact(graph.Read, "b", "t", 1)}, nil,
			[]Finding{{[]int{1}, r, []string{"a", "b"}, "t", "R05"}}, [3]string{r, r, c}},
		{"R05 undeclared table", []graph.Fact{fact(graph.Read, "c", "u", 1)}, nil,
			[]Finding{{[]int{0}, r, []string{"c"}, "u", "R05"}}, [3]string{c, c, r}},
		{"R06 affects every module", []graph.Fact{fact(graph.Unknown, "b", "", 1)}, nil,
			[]Finding{{[]int{0}, r, modules, "b", "R06"}}, [3]string{r, r, r}},
		{"R07 parse error", []graph.Fact{fact(graph.ParseError, "b", "", 1)}, nil,
			[]Finding{{[]int{0}, r, modules, "", "R07"}}, [3]string{r, r, r}},
		{"R07 empty module", nil, []string{"c"},
			[]Finding{{[]int{}, r, modules, "", "R07"}}, [3]string{r, r, r}},
		{"R07 does not lower a blocker", []graph.Fact{fact(graph.Write, "b", "t", 1)}, []string{"c"},
			[]Finding{{[]int{0}, b, []string{"a", "b"}, "t", "R02"}, {[]int{}, r, modules, "", "R07"}},
			[3]string{b, b, r}},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := Evaluate(graph.New(modules, tt.facts), owners, tt.empty)
			if !reflect.DeepEqual(got.Findings, tt.findings) {
				t.Errorf("findings = %+v\nwant %+v", got.Findings, tt.findings)
			}
			statuses := [3]string{got.Statuses["a"], got.Statuses["b"], got.Statuses["c"]}
			if statuses != tt.statuses {
				t.Errorf("statuses = %v, want %v", statuses, tt.statuses)
			}
			wantPartial := len(tt.findings) > 0 && tt.findings[len(tt.findings)-1].Rule == "R07"
			if got.Partial != wantPartial {
				t.Errorf("partial = %v, want %v", got.Partial, wantPartial)
			}
		})
	}
}

func TestCandidatesByNeighborsThenID(t *testing.T) {
	g := graph.New([]string{"a", "b", "c", "d"}, []graph.Fact{fact(graph.Call, "a", "b", 1), fact(graph.Call, "a", "c", 2)})
	got := Evaluate(g, nil, nil).Candidates
	if want := []string{"d", "b", "c", "a"}; !reflect.DeepEqual(got, want) {
		t.Errorf("candidates = %v, want %v", got, want)
	}
}
