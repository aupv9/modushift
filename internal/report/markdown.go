package report

import (
	"bytes"
	"fmt"
	"maps"
	"slices"
	"strings"

	"github.com/aupv9/modushift/internal/graph"
)

// Limitations is repeated in every Markdown artifact.
const Limitations = "These results come from static analysis. The tool does not follow callbacks, re-exports, " +
	"ORM relationships, raw SQL, joins, subqueries, sessions stored on objects, relative imports or " +
	"run-time dependency injection. `CANDIDATE` only means that no obstacle was found within the supported patterns."

type explanation struct{ reason, action string }

var explanations = map[string]explanation{
	"R01": {"These modules call each other in a cycle, so they cannot be deployed independently.",
		"Replace one dependency in the cycle with a reviewed port or event."},
	"R02": {"The table is written by a module that is not its declared owner.",
		"Route the write through the owning module."},
	"R03": {"Several modules write to the same table.",
		"Agree on a single module that writes to this table."},
	"R04": {"A session is passed to another module inside a transaction block. Whether both sides commit together has not been verified.",
		"Check whether the callee uses that session or commits on its own, then decide how to undo the work."},
	"R05": {"The table has no declared owner, or is read by a module that does not own it.",
		"Confirm who owns the table and which API should serve the reads."},
	"R06": {"The target of a call, model, import or SQL statement could not be resolved. It may hide a dependency on any module.",
		"Clarify the locations below, then scan again."},
	"R07": {"A file could not be parsed, or a module has no Python files. The missing part may contain calls to any module.",
		"Fix the files, check the module directories in the configuration, then scan again."},
}

// Markdown renders the report. Every dynamic value has a restricted alphabet
// (see graph.ValidID and graph.ValidPath) and is put in a code span, so none of
// them can produce markup.
func (r *Report) Markdown() []byte {
	var b bytes.Buffer
	counts := make(map[graph.Kind]int)
	for _, f := range r.Facts {
		counts[f.Kind]++
	}
	modules := slices.Sorted(maps.Keys(r.Statuses))

	b.WriteString("# ModuShift report\n\n")
	if r.Partial {
		b.WriteString("**Partial report:** some of the code was not covered. Do not use it to conclude that a module is safe.\n\n")
	}
	fmt.Fprintf(&b, "- Files: %d\n", len(r.Files))
	fmt.Fprintf(&b, "- Files with errors: %d\n", counts[graph.ParseError])
	fmt.Fprintf(&b, "- Modules: %d\n", len(modules))
	fmt.Fprintf(&b, "- Endpoints: %d\n", counts[graph.Endpoint])
	fmt.Fprintf(&b, "- Empty modules: %s\n", CodeList(r.Empty))
	fmt.Fprintf(&b, "- Versions: core %s, rules %s, analyzer `%s` %s\n", r.Core, r.Rules, r.Analyzer.Name, r.Analyzer.Version)
	fmt.Fprintf(&b, "- Fingerprint: `%s`\n", r.Fingerprint)

	b.WriteString("\n## Order of examination\n\n")
	if len(r.Candidates) == 0 {
		b.WriteString("No candidates.\n")
	}
	for i, m := range r.Candidates {
		fmt.Fprintf(&b, "%d. `%s`\n", i+1, m)
	}

	b.WriteString("\n## Module statuses\n\n| Module | Status |\n|---|---|\n")
	for _, m := range modules {
		fmt.Fprintf(&b, "| `%s` | %s |\n", m, r.Statuses[m])
	}

	b.WriteString("\n## Findings\n")
	if len(r.Findings) == 0 {
		b.WriteString("\nNo findings.\n")
	}
	for i := range r.Findings {
		b.WriteString("\n")
		r.WriteFinding(&b, i)
	}

	b.WriteString("\n## Facts\n\n")
	if len(r.Facts) == 0 {
		b.WriteString("No facts.\n")
	}
	for _, f := range r.Facts {
		writeFact(&b, f)
	}

	b.WriteString("\n## Limitations\n\n" + Limitations + "\n")
	return b.Bytes()
}

// WriteFinding renders one finding with its reason, action and evidence.
func (r *Report) WriteFinding(b *bytes.Buffer, index int) {
	f := r.Findings[index]
	fmt.Fprintf(b, "### %s · %s", f.Rule, f.Level)
	if f.Resource != "" {
		fmt.Fprintf(b, " · `%s`", f.Resource)
	}
	fmt.Fprintf(b, "\n\n- Modules: %s\n- Reason: %s\n- Action: %s\n",
		CodeList(f.Modules), explanations[f.Rule].reason, explanations[f.Rule].action)
	if len(f.Evidence) == 0 {
		return
	}
	b.WriteString("- Evidence:\n")
	for _, i := range f.Evidence {
		b.WriteString("  ")
		writeFact(b, r.Facts[i])
	}
}

func writeFact(b *bytes.Buffer, f graph.Fact) {
	fmt.Fprintf(b, "- `%s:%d` %s `%s`", f.Path, f.Line, f.Kind, f.Source)
	if f.Target != "" {
		fmt.Fprintf(b, " → `%s`", f.Target)
	}
	fmt.Fprintf(b, " (`%s`)\n", f.Symbol)
}

// CodeList joins values as code spans.
func CodeList(values []string) string {
	if len(values) == 0 {
		return "none"
	}
	return "`" + strings.Join(values, "`, `") + "`"
}
