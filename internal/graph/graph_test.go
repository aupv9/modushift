package graph

import (
	"reflect"
	"strings"
	"testing"
)

func call(from, to string) Fact {
	return Fact{Kind: Call, Line: 1, Path: from + "/a.py", Source: from, Symbol: "f", Target: to}
}

func TestNewSortsByNumericLineAndRemovesDuplicates(t *testing.T) {
	at := func(line int) Fact { f := call("a", "b"); f.Line = line; return f }
	g := New([]string{"b", "a"}, []Fact{at(10), at(9), at(10)})
	if want := []Fact{at(9), at(10)}; !reflect.DeepEqual(g.Facts, want) {
		t.Errorf("Facts = %v, want %v", g.Facts, want)
	}
}

func TestCycles(t *testing.T) {
	facts := []Fact{
		call("a", "b"), call("b", "c"), call("c", "a"), // cycle
		call("c", "d"),                 // leaves the cycle
		call("e", "f"), call("f", "e"), // second cycle
	}
	g := New([]string{"a", "b", "c", "d", "e", "f"}, facts)
	want := map[string]bool{"a,b,c": true, "e,f": true}
	got := map[string]bool{}
	for _, c := range g.Cycles() {
		got[strings.Join(c, ",")] = true
	}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("Cycles = %v, want %v", got, want)
	}
	if n := g.Neighbors("c"); n != 3 {
		t.Errorf("Neighbors(c) = %d, want 3", n)
	}
	if n := g.Neighbors("e"); n != 1 {
		t.Errorf("Neighbors(e) = %d, want 1 for calls both ways", n)
	}
}

func TestValidateFacts(t *testing.T) {
	files := map[string]string{"a/a.py": "a", "b/b.py": "b"}
	modules := []string{"a", "b"}
	fact := func(kind Kind, target, symbol string) Fact {
		return Fact{Kind: kind, Line: 1, Path: "a/a.py", Source: "a", Symbol: symbol, Target: target}
	}
	c := fact(Call, "b", "f")
	valid := [][]Fact{
		nil,
		{fact(Endpoint, "GET", "f"), c, fact(TxPass, "b", "f"), fact(Read, "t", "select"), fact(Write, "t", "add"), fact(Unknown, "", "SHADOWED")},
		{fact(ParseError, "", "SYNTAX")},
	}
	for i, facts := range valid {
		if err := ValidateFacts(facts, files, modules); err != nil {
			t.Errorf("valid[%d]: %v", i, err)
		}
	}
	edit := func(change func(*Fact)) []Fact { f := c; change(&f); return []Fact{f} }
	invalid := map[string][]Fact{
		"unknown kind":            {fact("IMPORT", "b", "f")},
		"unknown path":            edit(func(f *Fact) { f.Path = "x.py" }),
		"source does not own":     edit(func(f *Fact) { f.Path = "b/b.py" }),
		"line zero":               edit(func(f *Fact) { f.Line = 0 }),
		"unknown target":          {fact(Call, "z", "f")},
		"self call":               {fact(Call, "a", "f")},
		"bad symbol":              {fact(Call, "b", "f()")},
		"long symbol":             {fact(Call, "b", strings.Repeat("x", 129))},
		"bad verb":                {fact(Endpoint, "HEAD", "f")},
		"read with write symbol":  {fact(Read, "t", "insert")},
		"write with read symbol":  {fact(Write, "t", "select")},
		"bad table":               {fact(Write, "T; DROP", "add")},
		"unknown with target":     {fact(Unknown, "b", "SHADOWED")},
		"unknown with free text":  {fact(Unknown, "", "password")},
		"TX_PASS without CALL":    {fact(TxPass, "b", "f")},
		"TX_PASS symbol mismatch": {c, fact(TxPass, "b", "g")},
		"fact in failed file":     {c, fact(ParseError, "", "SYNTAX")},
	}
	for name, facts := range invalid {
		if ValidateFacts(facts, files, modules) == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestValidPath(t *testing.T) {
	for _, p := range []string{"a", "a/b.py", "_a/B-1.x/c.py", strings.Repeat("a", 512)} {
		if !ValidPath(p) {
			t.Errorf("%.20q rejected", p)
		}
	}
	for _, p := range []string{"", ".", "..", "/a", "a/", "a//b", "a/../b", "a/.b", "-a", "a b", "a\\b", "a`b", "é", strings.Repeat("a", 513)} {
		if ValidPath(p) {
			t.Errorf("%.20q accepted", p)
		}
	}
}
