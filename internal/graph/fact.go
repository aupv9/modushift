package graph

import (
	"cmp"
	"errors"
	"regexp"
	"slices"
	"strings"
)

// Kind is the type of an observed fact (TSD section 3).
type Kind string

const (
	Endpoint   Kind = "ENDPOINT"
	Call       Kind = "CALL"
	Read       Kind = "READ"
	Write      Kind = "WRITE"
	TxPass     Kind = "TX_PASS"
	Unknown    Kind = "UNKNOWN"
	ParseError Kind = "PARSE_ERROR"
)

// Fact is one observation with its source location. Fields are declared in
// JSON key order because artifacts require sorted keys.
type Fact struct {
	Kind   Kind   `json:"kind"`
	Line   int    `json:"line"`
	Path   string `json:"path"`
	Source string `json:"source"`
	Symbol string `json:"symbol"`
	Target string `json:"target"`
}

const (
	MaxFacts   = 100_000
	MaxFiles   = 10_000
	MaxModules = 256
	MaxOwners  = 4096
	maxPath    = 512
)

var (
	idPattern         = regexp.MustCompile(`^[a-z][a-z0-9_]{0,62}$`)
	segmentPattern    = regexp.MustCompile(`^[A-Za-z0-9_][A-Za-z0-9_.-]*$`)
	identifierPattern = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]{0,127}$`)

	verbs          = []string{"GET", "POST", "PUT", "PATCH", "DELETE"}
	writeSymbols   = []string{"insert", "update", "delete", "add"}
	unknownSymbols = []string{"DYNAMIC_SQL", "UNKNOWN_MODEL", "DYNAMIC_CALL", "SHADOWED", "UNRESOLVED_IMPORT"}
	errorSymbols   = []string{"SYNTAX", "ENCODING"}
)

// ValidID reports whether s is a valid module ID or table name.
func ValidID(s string) bool { return idPattern.MatchString(s) }

// ValidPath reports whether s is a relative POSIX path in the supported form.
func ValidPath(s string) bool {
	if len(s) > maxPath {
		return false
	}
	for segment := range strings.SplitSeq(s, "/") {
		if !segmentPattern.MatchString(segment) {
			return false
		}
	}
	return true
}

func compareFacts(a, b Fact) int {
	return cmp.Or(
		cmp.Compare(a.Path, b.Path),
		cmp.Compare(a.Line, b.Line),
		cmp.Compare(a.Kind, b.Kind),
		cmp.Compare(a.Source, b.Source),
		cmp.Compare(a.Target, b.Target),
		cmp.Compare(a.Symbol, b.Symbol),
	)
}

// ValidateFacts checks facts from an untrusted analyzer or report. files maps
// each scanned path to its module; modules is sorted.
func ValidateFacts(facts []Fact, files map[string]string, modules []string) error {
	if len(facts) > MaxFacts {
		return errors.New("too many facts")
	}
	calls := make(map[Fact]bool)
	failed := make(map[string]bool)
	for _, f := range facts {
		if !validFact(f, files, modules) {
			return errors.New("invalid fact")
		}
		switch f.Kind {
		case Call:
			calls[f] = true
		case ParseError:
			failed[f.Path] = true
		}
	}
	for _, f := range facts {
		if failed[f.Path] && f.Kind != ParseError {
			return errors.New("fact reported for a file that failed to parse")
		}
		if f.Kind == TxPass {
			f.Kind = Call
			if !calls[f] {
				return errors.New("TX_PASS without a matching CALL")
			}
		}
	}
	return nil
}

func validFact(f Fact, files map[string]string, modules []string) bool {
	module, ok := files[f.Path]
	if !ok || f.Source != module || f.Line < 1 {
		return false
	}
	switch f.Kind {
	case Endpoint:
		return slices.Contains(verbs, f.Target) && identifierPattern.MatchString(f.Symbol)
	case Call, TxPass:
		_, known := slices.BinarySearch(modules, f.Target)
		return known && f.Target != f.Source && identifierPattern.MatchString(f.Symbol)
	case Read:
		return ValidID(f.Target) && f.Symbol == "select"
	case Write:
		return ValidID(f.Target) && slices.Contains(writeSymbols, f.Symbol)
	case Unknown:
		return f.Target == "" && slices.Contains(unknownSymbols, f.Symbol)
	case ParseError:
		return f.Target == "" && slices.Contains(errorSymbols, f.Symbol)
	}
	return false
}
