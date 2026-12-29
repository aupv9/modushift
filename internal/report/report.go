package report

import (
	"bytes"
	"encoding/json"
	"errors"
	"maps"
	"reflect"
	"regexp"
	"slices"

	"github.com/aupv9/modushift/internal/artifact"
	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/rules"
	"github.com/aupv9/modushift/internal/strictjson"
)

const (
	// Schema is the artifact schema version.
	Schema = 1
	// CoreVersion identifies the core in artifacts.
	CoreVersion = "0.1.0"
)

var fingerprintPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

// Analyzer identifies the plugin that produced the facts.
type Analyzer struct {
	Name    string `json:"name"`
	Version string `json:"version"`
}

// Report is the scan artifact. Fields are declared in JSON key order.
type Report struct {
	Analyzer    Analyzer          `json:"analyzer"`
	Candidates  []string          `json:"candidates"`
	Core        string            `json:"core"`
	Empty       []string          `json:"empty"`
	Facts       []graph.Fact      `json:"facts"`
	Files       map[string]string `json:"files"`
	Findings    []rules.Finding   `json:"findings"`
	Fingerprint string            `json:"fingerprint"`
	Owners      map[string]string `json:"owners"`
	Partial     bool              `json:"partial"`
	Protocol    int               `json:"protocol"`
	Rules       string            `json:"rules"`
	Schema      int               `json:"schema"`
	Statuses    map[string]string `json:"statuses"`
}

// Input is everything a report is derived from.
type Input struct {
	Analyzer    Analyzer
	Protocol    int
	Fingerprint string
	Modules     []string
	Files       map[string]string
	Owners      map[string]string
	Facts       []graph.Fact
}

// Build evaluates the facts. The same input always gives the same report.
func Build(in Input) *Report {
	g := graph.New(in.Modules, in.Facts)
	used := make(map[string]bool)
	for _, module := range in.Files {
		used[module] = true
	}
	empty := []string{}
	for _, m := range g.Modules {
		if !used[m] {
			empty = append(empty, m)
		}
	}
	result := rules.Evaluate(g, in.Owners, empty)
	return &Report{
		Analyzer:    in.Analyzer,
		Candidates:  result.Candidates,
		Core:        CoreVersion,
		Empty:       empty,
		Facts:       g.Facts,
		Files:       in.Files,
		Findings:    result.Findings,
		Fingerprint: in.Fingerprint,
		Owners:      in.Owners,
		Partial:     result.Partial,
		Protocol:    in.Protocol,
		Rules:       rules.Version,
		Schema:      Schema,
		Statuses:    result.Statuses,
	}
}

// Encode writes an artifact as canonical JSON (TSD section 6).
func Encode(v any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(v); err != nil {
		return nil, errors.New("cannot encode the artifact")
	}
	if buf.Len() > artifact.MaxJSONSize {
		return nil, errors.New("the JSON artifact is too large")
	}
	return buf.Bytes(), nil
}

// Decode reads an untrusted report. It validates the inputs, recomputes every
// conclusion and rejects the report if anything differs. This proves internal
// consistency only, not that the report came from a particular source tree.
func Decode(data []byte, analyzer Analyzer, protocol int) (*Report, error) {
	tree, err := strictjson.Parse(data)
	if err != nil {
		return nil, err
	}
	var r Report
	if json.Unmarshal(data, &r) != nil {
		return nil, errors.New("does not match the schema")
	}
	if r.Schema != Schema || r.Protocol != protocol || r.Core != CoreVersion ||
		r.Rules != rules.Version || r.Analyzer != analyzer {
		return nil, errors.New("was written by an unsupported version")
	}
	if err := validate(&r); err != nil {
		return nil, err
	}
	rebuilt := Build(Input{
		Analyzer:    r.Analyzer,
		Protocol:    r.Protocol,
		Fingerprint: r.Fingerprint,
		Modules:     slices.Collect(maps.Keys(r.Statuses)),
		Files:       r.Files,
		Owners:      r.Owners,
		Facts:       r.Facts,
	})
	encoded, err := Encode(rebuilt)
	if err != nil {
		return nil, err
	}
	// Comparing generic trees also catches unknown, missing and misspelled
	// fields, which encoding/json tolerates.
	want, err := strictjson.Parse(encoded)
	if err != nil || !reflect.DeepEqual(tree, want) {
		return nil, errors.New("is inconsistent with its own facts")
	}
	return rebuilt, nil
}

func validate(r *Report) error {
	invalid := errors.New("has invalid content")
	if !fingerprintPattern.MatchString(r.Fingerprint) || r.Files == nil || r.Owners == nil {
		return invalid
	}
	modules := slices.Sorted(maps.Keys(r.Statuses))
	if len(modules) < 1 || len(modules) > graph.MaxModules ||
		len(r.Files) > graph.MaxFiles || len(r.Owners) > graph.MaxOwners {
		return invalid
	}
	for _, m := range modules {
		if !graph.ValidID(m) {
			return invalid
		}
	}
	for path, module := range r.Files {
		if _, ok := r.Statuses[module]; !ok || !graph.ValidPath(path) {
			return invalid
		}
	}
	for table, owner := range r.Owners {
		if _, ok := r.Statuses[owner]; !ok || !graph.ValidID(table) {
			return invalid
		}
	}
	if graph.ValidateFacts(r.Facts, r.Files, modules) != nil {
		return invalid
	}
	return nil
}
