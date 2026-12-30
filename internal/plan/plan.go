package plan

import (
	"bytes"
	"errors"
	"fmt"
	"maps"
	"slices"

	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/report"
	"github.com/aupv9/modushift/internal/rules"
)

// Plan is the checklist for one module. Fields are declared in JSON key order.
type Plan struct {
	FindingIndexes []int    `json:"finding_indexes"`
	Fingerprint    string   `json:"fingerprint"`
	Incoming       []string `json:"incoming"`
	Module         string   `json:"module"`
	Outgoing       []string `json:"outgoing"`
	Partial        bool     `json:"partial"`
	ReadTables     []string `json:"read_tables"`
	Schema         int      `json:"schema"`
	Status         string   `json:"status"`
	Steps          []string `json:"steps"`
	Tests          []string `json:"tests"`
	WriteTables    []string `json:"write_tables"`
}

type item struct{ code, text string }

// checklist holds the step and test added by each rule (TSD section 7).
var checklist = map[string]struct{ step, test item }{
	"R01": {item{"BREAK_CYCLE", "Replace one dependency in the cycle with a reviewed port or event."},
		item{"NO_CYCLE", "The call cycle is gone."}},
	"R02": {item{"ROUTE_TO_OWNER", "Route the write through the module that owns the table."},
		item{"OWNER_WRITE", "No module other than the owner writes to the table."}},
	"R03": {item{"SINGLE_WRITER", "Agree on a single place that writes to the table."},
		item{"CONCURRENT_WRITE", "Retries do not write twice."}},
	"R04": {item{"TRACE_TRANSACTION", "Check the callee, when it commits and how to compensate."},
		item{"ROLLBACK", "Fail after the second step, then compare the state of both tables."}},
	"R05": {item{"CONFIRM_DATA_ACCESS", "Confirm who owns the table and which API serves the reads."},
		item{"DATA_CONTRACT", "Reads through the API return the same results as before."}},
	"R06": {item{"RESOLVE_DYNAMIC", "Clarify the dynamic symbols or SQL."},
		item{"RESOLUTION", "The target can be resolved in a new fixture."}},
	"R07": {item{"RESTORE_COVERAGE", "Fix the broken files and the module coverage."},
		item{"FULL_SCAN", "A new scan covers every file."}},
}

var (
	confirmBoundary  = item{"CONFIRM_BOUNDARY", "Confirm the module boundary and the reason for extracting it."}
	rescan           = item{"RESCAN", "Scan again after resolving the items above."}
	designPort       = item{"DESIGN_PORT", "Propose the port signature and a way back. Do not change code yet."}
	characterization = item{"CHARACTERIZATION", "Record the current behavior on success, on failure and on retry."}
	contractTest     = item{"CONTRACT", "The API stays correct after timeouts and duplicate requests."}
)

// descriptions maps every step and test code to its explanation.
var descriptions = func() map[string]string {
	m := make(map[string]string)
	for _, i := range []item{confirmBoundary, rescan, designPort, characterization, contractTest} {
		m[i.code] = i.text
	}
	for _, c := range checklist {
		m[c.step.code], m[c.test.code] = c.step.text, c.test.text
	}
	return m
}()

// Build derives the plan for module from a validated report.
func Build(r *report.Report, module string) (*Plan, error) {
	status, ok := r.Statuses[module]
	if !ok {
		return nil, errors.New("--module is not in the report")
	}
	g := graph.New(slices.Collect(maps.Keys(r.Statuses)), r.Facts)
	p := &Plan{
		FindingIndexes: []int{},
		Fingerprint:    r.Fingerprint,
		Incoming:       g.Incoming(module),
		Module:         module,
		Outgoing:       g.Outgoing(module),
		Partial:        r.Partial,
		ReadTables:     tables(r, module, graph.Read),
		Schema:         report.Schema,
		Status:         status,
		Steps:          []string{confirmBoundary.code},
		Tests:          []string{characterization.code},
		WriteTables:    tables(r, module, graph.Write),
	}
	for i, f := range r.Findings { // sorted by rule
		if !slices.Contains(f.Modules, module) {
			continue
		}
		p.FindingIndexes = append(p.FindingIndexes, i)
		if c := checklist[f.Rule]; !slices.Contains(p.Steps, c.step.code) {
			p.Steps = append(p.Steps, c.step.code)
			p.Tests = append(p.Tests, c.test.code)
		}
	}
	if status == rules.Candidate {
		p.Steps = append(p.Steps, designPort.code)
		p.Tests = append(p.Tests, contractTest.code)
	} else {
		p.Steps = append(p.Steps, rescan.code)
	}
	return p, nil
}

func tables(r *report.Report, module string, kind graph.Kind) []string {
	result := []string{}
	for _, f := range r.Facts {
		if f.Kind == kind && f.Source == module {
			result = append(result, f.Target)
		}
	}
	slices.Sort(result)
	return slices.Compact(result)
}

// Markdown renders the plan with the evidence from its report.
func (p *Plan) Markdown(r *report.Report) []byte {
	var b bytes.Buffer
	fmt.Fprintf(&b, "# Plan for module `%s`\n\n", p.Module)
	b.WriteString("**A manual review is required before extraction.** This plan does not create a patch or change source code.\n\n")
	if p.Partial {
		b.WriteString("**Based on a partial report:** some of the code was not covered, so the dependencies below may be incomplete.\n\n")
	}
	fmt.Fprintf(&b, "- Status: %s\n", p.Status)
	fmt.Fprintf(&b, "- Called by: %s\n", report.CodeList(p.Incoming))
	fmt.Fprintf(&b, "- Calls: %s\n", report.CodeList(p.Outgoing))
	fmt.Fprintf(&b, "- Tables read: %s\n", report.CodeList(p.ReadTables))
	fmt.Fprintf(&b, "- Tables written: %s\n", report.CodeList(p.WriteTables))
	fmt.Fprintf(&b, "- Fingerprint, copied from the report and not checked against the source: `%s`\n", p.Fingerprint)

	b.WriteString("\n## Steps\n\n")
	for i, code := range p.Steps {
		fmt.Fprintf(&b, "%d. **%s:** %s\n", i+1, code, descriptions[code])
	}
	b.WriteString("\n## Tests\n\n")
	for _, code := range p.Tests {
		fmt.Fprintf(&b, "- **%s:** %s\n", code, descriptions[code])
	}

	b.WriteString("\n## Related findings\n")
	if len(p.FindingIndexes) == 0 {
		b.WriteString("\nNo findings.\n")
	}
	for _, i := range p.FindingIndexes {
		b.WriteString("\n")
		r.WriteFinding(&b, i)
	}
	b.WriteString("\n## Limitations\n\n" + report.Limitations + "\n")
	return b.Bytes()
}
