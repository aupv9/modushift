// Command modushift is the ModuShift CLI (TSD section 1).
package main

import (
	"fmt"
	"io"
	"os"
)

const (
	version         = "0.1.0"
	protocolVersion = 1
	schemaVersion   = 1
)

// Exit codes from TSD section 1. POLICY_BLOCKER (1) and PARTIAL (4) are added
// together with the scan pipeline that produces them.
const (
	exitOK           = 0
	exitInvalidInput = 2
	exitExecError    = 3
)

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		return invalidInput(stderr, "missing command")
	}
	switch args[0] {
	case "--help":
		if len(args) > 1 {
			return invalidInput(stderr, "unexpected argument")
		}
		fmt.Fprint(stdout, rootUsage)
		return exitOK
	case "version":
		if len(args) == 2 && args[1] == "--help" {
			fmt.Fprint(stdout, versionUsage)
			return exitOK
		}
		if len(args) > 1 {
			return invalidInput(stderr, "unexpected argument")
		}
		fmt.Fprintf(stdout, "modushift %s protocol %d schema %d\n", version, protocolVersion, schemaVersion)
		return exitOK
	case "scan":
		opts, help, err := parseScan(args[1:])
		if help {
			fmt.Fprint(stdout, scanUsage)
			return exitOK
		}
		if err != nil {
			return invalidInput(stderr, err.Error())
		}
		return runScan(opts, stderr)
	case "plan":
		opts, help, err := parsePlan(args[1:])
		if help {
			fmt.Fprint(stdout, planUsage)
			return exitOK
		}
		if err != nil {
			return invalidInput(stderr, err.Error())
		}
		return runPlan(opts, stderr)
	default:
		return invalidInput(stderr, "unknown command")
	}
}

// runScan fails explicitly until the pipeline exists, so that callers never
// mistake a missing scan for a clean one.
func runScan(_ scanOptions, stderr io.Writer) int {
	fmt.Fprintln(stderr, "EXEC_ERROR: scan is not implemented yet")
	return exitExecError
}

func runPlan(_ planOptions, stderr io.Writer) int {
	fmt.Fprintln(stderr, "EXEC_ERROR: plan is not implemented yet")
	return exitExecError
}

func invalidInput(stderr io.Writer, reason string) int {
	fmt.Fprintf(stderr, "INVALID_INPUT: %s\n", reason)
	return exitInvalidInput
}
