package main

import (
	"errors"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

const (
	rootUsage = `Usage:
  modushift version
  modushift scan --root DIR --config FILE --out NEW_DIR [--fail-on blocker] [--timeout 120]
  modushift plan --report FILE --module ID --out NEW_DIR

Run "modushift COMMAND --help" for details.
`
	versionUsage = `Usage:
  modushift version

Prints the CLI, protocol and schema versions.
`
	scanUsage = `Usage:
  modushift scan --root DIR --config FILE --out NEW_DIR [--fail-on blocker] [--timeout 120]

  --root DIR         repository to analyze
  --config FILE      module and table ownership config
  --out NEW_DIR      output directory, must not exist and must be outside --root
  --fail-on blocker  exit 1 when a module is BLOCKED
  --timeout SECONDS  analyzer timeout, 1-600 (default 120)
`
	planUsage = `Usage:
  modushift plan --report FILE --module ID --out NEW_DIR

  --report FILE   report.json written by scan
  --module ID     module to plan for
  --out NEW_DIR   output directory, must not exist
`
)

const (
	defaultTimeout = 120
	maxTimeout     = 600
)

var (
	idPattern      = regexp.MustCompile(`^[a-z][a-z0-9_]{0,62}$`)
	timeoutPattern = regexp.MustCompile(`^[0-9]{1,3}$`)
)

type scanOptions struct {
	root, config, out string
	failOnBlocker     bool
	timeoutSeconds    int
}

type planOptions struct {
	report, module, out string
}

func parseScan(args []string) (opts scanOptions, help bool, err error) {
	values, help, err := parseFlags(args, []string{"--root", "--config", "--out"}, []string{"--fail-on", "--timeout"})
	if help || err != nil {
		return scanOptions{}, help, err
	}
	opts = scanOptions{
		root:           values["--root"],
		config:         values["--config"],
		out:            values["--out"],
		timeoutSeconds: defaultTimeout,
	}
	if v, ok := values["--fail-on"]; ok {
		if v != "blocker" {
			return scanOptions{}, false, errors.New("--fail-on only accepts blocker")
		}
		opts.failOnBlocker = true
	}
	if v, ok := values["--timeout"]; ok {
		seconds, convErr := strconv.Atoi(v)
		if !timeoutPattern.MatchString(v) || convErr != nil || seconds < 1 || seconds > maxTimeout {
			return scanOptions{}, false, fmt.Errorf("--timeout must be an integer from 1 to %d", maxTimeout)
		}
		opts.timeoutSeconds = seconds
	}
	return opts, false, nil
}

func parsePlan(args []string) (opts planOptions, help bool, err error) {
	values, help, err := parseFlags(args, []string{"--report", "--module", "--out"}, nil)
	if help || err != nil {
		return planOptions{}, help, err
	}
	if !idPattern.MatchString(values["--module"]) {
		return planOptions{}, false, errors.New("--module is not a valid module ID")
	}
	return planOptions{report: values["--report"], module: values["--module"], out: values["--out"]}, false, nil
}

// parseFlags accepts only "--name value" pairs. The standard flag package is
// not used because it silently accepts repeated flags, which TSD section 1
// forbids. Errors never echo user input, which could contain absolute paths.
func parseFlags(args, required, optional []string) (values map[string]string, help bool, err error) {
	if len(args) == 1 && args[0] == "--help" {
		return nil, true, nil
	}
	values = make(map[string]string)
	for i := 0; i < len(args); i += 2 {
		name := args[i]
		if !slices.Contains(required, name) && !slices.Contains(optional, name) {
			return nil, false, errors.New("unknown flag or unexpected argument")
		}
		if _, seen := values[name]; seen {
			return nil, false, fmt.Errorf("%s was given more than once", name)
		}
		if i+1 == len(args) || args[i+1] == "" || strings.HasPrefix(args[i+1], "--") {
			return nil, false, fmt.Errorf("%s needs a value", name)
		}
		values[name] = args[i+1]
	}
	for _, name := range required {
		if _, ok := values[name]; !ok {
			return nil, false, fmt.Errorf("%s is required", name)
		}
	}
	return values, false, nil
}
