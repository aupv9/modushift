package graph

import (
	"maps"
	"slices"
)

// Graph holds normalized facts and the module call graph derived from them.
type Graph struct {
	Modules []string // sorted
	Facts   []Fact   // sorted, without exact duplicates

	out, in map[string]map[string]bool
}

// New normalizes facts and indexes CALL edges in both directions.
func New(modules []string, facts []Fact) *Graph {
	g := &Graph{
		Modules: slices.Sorted(slices.Values(modules)),
		Facts:   append([]Fact{}, facts...),
		out:     make(map[string]map[string]bool),
		in:      make(map[string]map[string]bool),
	}
	slices.SortFunc(g.Facts, compareFacts)
	g.Facts = slices.Compact(g.Facts)
	for _, f := range g.Facts {
		if f.Kind == Call {
			link(g.out, f.Source, f.Target)
			link(g.in, f.Target, f.Source)
		}
	}
	return g
}

func link(index map[string]map[string]bool, from, to string) {
	if index[from] == nil {
		index[from] = make(map[string]bool)
	}
	index[from][to] = true
}

// Outgoing returns the sorted modules that id calls directly.
func (g *Graph) Outgoing(id string) []string { return sortedKeys(g.out[id]) }

// Incoming returns the sorted modules that call id directly.
func (g *Graph) Incoming(id string) []string { return sortedKeys(g.in[id]) }

// Neighbors counts distinct modules connected to id by a CALL in any direction.
func (g *Graph) Neighbors(id string) int {
	n := len(g.out[id])
	for other := range g.in[id] {
		if !g.out[id][other] {
			n++
		}
	}
	return n
}

// Cycles returns every strongly connected component with at least two modules,
// using Tarjan's algorithm. Each component is sorted. Recursion depth is
// bounded by MaxModules.
func (g *Graph) Cycles() [][]string {
	var (
		cycles  [][]string
		stack   []string
		index   = make(map[string]int)
		low     = make(map[string]int)
		onStack = make(map[string]bool)
		visit   func(string)
	)
	visit = func(v string) {
		index[v] = len(index) + 1
		low[v] = index[v]
		stack = append(stack, v)
		onStack[v] = true
		for _, w := range g.Outgoing(v) {
			if index[w] == 0 {
				visit(w)
				low[v] = min(low[v], low[w])
			} else if onStack[w] {
				low[v] = min(low[v], index[w])
			}
		}
		if low[v] != index[v] {
			return
		}
		start := slices.Index(stack, v)
		component := slices.Sorted(slices.Values(stack[start:]))
		stack = stack[:start]
		for _, w := range component {
			onStack[w] = false
		}
		if len(component) > 1 {
			cycles = append(cycles, component)
		}
	}
	for _, m := range g.Modules {
		if index[m] == 0 {
			visit(m)
		}
	}
	return cycles
}

func sortedKeys(set map[string]bool) []string {
	return slices.AppendSeq([]string{}, slices.Values(slices.Sorted(maps.Keys(set))))
}
