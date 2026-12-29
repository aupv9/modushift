package rules

import (
	"cmp"
	"maps"
	"slices"

	"github.com/aupv9/modushift/internal/graph"
)

// Version identifies the rule set in artifacts.
const Version = "0.1.0"

// Module statuses, from most to least severe.
const (
	Blocked   = "BLOCKED"
	Review    = "REVIEW"
	Candidate = "CANDIDATE"
)

// Finding is one rule result. Evidence holds indexes into the sorted facts.
// Fields are declared in JSON key order.
type Finding struct {
	Evidence []int    `json:"evidence"`
	Level    string   `json:"level"`
	Modules  []string `json:"modules"`
	Resource string   `json:"resource"`
	Rule     string   `json:"rule"`
}

// Result is the full evaluation of a graph.
type Result struct {
	Findings   []Finding
	Statuses   map[string]string
	Candidates []string // in the order they should be examined
	Partial    bool
}

// Evaluate applies R01-R07 (TSD section 5).
func Evaluate(g *graph.Graph, owners map[string]string, empty []string) Result {
	findings := []Finding{}
	add := func(rule, level, resource string, evidence []int, modules ...string) {
		slices.Sort(modules)
		if evidence == nil {
			evidence = []int{}
		}
		findings = append(findings, Finding{
			Evidence: evidence,
			Level:    level,
			Modules:  slices.Compact(modules),
			Resource: resource,
			Rule:     rule,
		})
	}

	for _, cycle := range g.Cycles() {
		evidence := where(g, func(f graph.Fact) bool {
			return f.Kind == graph.Call && slices.Contains(cycle, f.Source) && slices.Contains(cycle, f.Target)
		})
		add("R01", Blocked, "", evidence, cycle...)
	}

	reads, writes := groupBy(g, graph.Read, target), groupBy(g, graph.Write, target)
	tables := make(map[string]bool)
	for table := range reads {
		tables[table] = true
	}
	for table := range writes {
		tables[table] = true
	}
	for table := range tables {
		owner, owned := owners[table]
		foreign := func(i int) bool { return g.Facts[i].Source != owner }

		if wrong := filter(writes[table], foreign); owned && len(wrong) > 0 {
			add("R02", Blocked, table, wrong, append(sources(g, wrong), owner)...)
		}
		if writers := sources(g, writes[table]); len(writers) > 1 {
			add("R03", Blocked, table, writes[table], writers...)
		}
		if !owned {
			all := slices.Sorted(slices.Values(slices.Concat(reads[table], writes[table])))
			add("R05", Review, table, all, sources(g, all)...)
		} else if other := filter(reads[table], foreign); len(other) > 0 {
			add("R05", Review, table, other, append(sources(g, other), owner)...)
		}
	}

	pair := func(f graph.Fact) string { return f.Source + "->" + f.Target }
	for resource, evidence := range groupBy(g, graph.TxPass, pair) {
		f := g.Facts[evidence[0]]
		add("R04", Review, resource, evidence, f.Source, f.Target)
	}

	// Missing information anywhere may hide a caller of any module, so R06 and
	// R07 affect the whole repository.
	source := func(f graph.Fact) string { return f.Source }
	for module, evidence := range groupBy(g, graph.Unknown, source) {
		add("R06", Review, module, evidence, slices.Clone(g.Modules)...)
	}
	parseErrors := where(g, func(f graph.Fact) bool { return f.Kind == graph.ParseError })
	partial := len(parseErrors) > 0 || len(empty) > 0
	if partial {
		add("R07", Review, "", parseErrors, slices.Clone(g.Modules)...)
	}

	slices.SortFunc(findings, func(a, b Finding) int {
		return cmp.Or(
			cmp.Compare(a.Rule, b.Rule),
			cmp.Compare(a.Resource, b.Resource),
			slices.Compare(a.Modules, b.Modules),
		)
	})

	statuses := make(map[string]string, len(g.Modules))
	for _, m := range g.Modules {
		statuses[m] = Candidate
	}
	for _, f := range findings {
		for _, m := range f.Modules {
			if statuses[m] != Blocked {
				statuses[m] = f.Level
			}
		}
	}
	candidates := []string{}
	for _, m := range g.Modules {
		if statuses[m] == Candidate {
			candidates = append(candidates, m)
		}
	}
	slices.SortStableFunc(candidates, func(a, b string) int {
		return cmp.Compare(g.Neighbors(a), g.Neighbors(b))
	})
	return Result{Findings: findings, Statuses: statuses, Candidates: candidates, Partial: partial}
}

func target(f graph.Fact) string { return f.Target }

func where(g *graph.Graph, match func(graph.Fact) bool) []int {
	var indexes []int
	for i, f := range g.Facts {
		if match(f) {
			indexes = append(indexes, i)
		}
	}
	return indexes
}

func groupBy(g *graph.Graph, kind graph.Kind, key func(graph.Fact) string) map[string][]int {
	groups := make(map[string][]int)
	for i, f := range g.Facts {
		if f.Kind == kind {
			groups[key(f)] = append(groups[key(f)], i)
		}
	}
	return groups
}

func filter(indexes []int, keep func(int) bool) []int {
	var kept []int
	for _, i := range indexes {
		if keep(i) {
			kept = append(kept, i)
		}
	}
	return kept
}

func sources(g *graph.Graph, indexes []int) []string {
	set := make(map[string]bool)
	for _, i := range indexes {
		set[g.Facts[i].Source] = true
	}
	return slices.Sorted(maps.Keys(set))
}
