// Command modushift is the ModuShift CLI (TSD section 1).
package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"slices"
	"syscall"
	"time"

	"github.com/aupv9/modushift/internal/artifact"
	"github.com/aupv9/modushift/internal/plan"
	"github.com/aupv9/modushift/internal/plugin"
	"github.com/aupv9/modushift/internal/report"
	"github.com/aupv9/modushift/internal/rules"
	"github.com/aupv9/modushift/internal/workspace"
)

const version = "0.1.0-beta"

// Exit codes from TSD section 1.
const (
	exitOK            = 0
	exitPolicyBlocker = 1
	exitInvalidInput  = 2
	exitExecError     = 3
	exitPartial       = 4
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	code := run(ctx, os.Args[1:], os.Stdout, os.Stderr, bundledAnalyzer())
	stop()
	os.Exit(code)
}

// bundledAnalyzer locates the analyzer next to the real binary. If that fails
// the path does not exist and scan reports an analyzer failure.
func bundledAnalyzer() plugin.Analyzer {
	exe, err := os.Executable()
	if err == nil {
		exe, err = filepath.EvalSymlinks(exe)
	}
	if err != nil {
		exe = "/nonexistent/modushift"
	}
	return plugin.PythonFastAPI(filepath.Join(filepath.Dir(exe), "python-fastapi"))
}

func run(ctx context.Context, args []string, stdout, stderr io.Writer, analyzer plugin.Analyzer) int {
	if len(args) == 0 {
		return invalidInput(stderr, errors.New("missing command"))
	}
	switch args[0] {
	case "--help":
		if len(args) > 1 {
			return invalidInput(stderr, errors.New("unexpected argument"))
		}
		fmt.Fprint(stdout, rootUsage)
		return exitOK
	case "version":
		if len(args) == 2 && args[1] == "--help" {
			fmt.Fprint(stdout, versionUsage)
			return exitOK
		}
		if len(args) > 1 {
			return invalidInput(stderr, errors.New("unexpected argument"))
		}
		fmt.Fprintf(stdout, "modushift %s protocol %d schema %d\n", version, plugin.Protocol, report.Schema)
		return exitOK
	case "scan":
		opts, help, err := parseScan(args[1:])
		if help {
			fmt.Fprint(stdout, scanUsage)
			return exitOK
		}
		if err != nil {
			return invalidInput(stderr, err)
		}
		return runScan(ctx, opts, stdout, stderr, analyzer)
	case "plan":
		opts, help, err := parsePlan(args[1:])
		if help {
			fmt.Fprint(stdout, planUsage)
			return exitOK
		}
		if err != nil {
			return invalidInput(stderr, err)
		}
		return runPlan(ctx, opts, stdout, stderr, analyzer)
	default:
		return invalidInput(stderr, errors.New("unknown command"))
	}
}

func runScan(ctx context.Context, opts scanOptions, stdout, stderr io.Writer, analyzer plugin.Analyzer) int {
	if err := artifact.CheckTarget(opts.out, opts.root); err != nil {
		return invalidInput(stderr, err)
	}
	config, err := workspace.ReadConfig(opts.config)
	if err != nil {
		return invalidInput(stderr, err)
	}
	snapshot, err := workspace.Take(opts.root, config)
	if err != nil {
		return invalidInput(stderr, err)
	}
	facts, err := analyzer.Scan(ctx, snapshot, time.Duration(opts.timeoutSeconds)*time.Second)
	if err != nil {
		return execError(stderr, err)
	}
	r := report.Build(report.Input{
		Analyzer:    report.Analyzer{Name: analyzer.Name, Version: analyzer.Version},
		Protocol:    plugin.Protocol,
		Fingerprint: snapshot.Fingerprint(),
		Modules:     config.ModuleIDs(),
		Files:       snapshot.Paths(),
		Owners:      config.Owners,
		Facts:       facts,
	})
	if err := publish(ctx, opts.out, "report", r, r.Markdown(), stdout); err != nil {
		return execError(stderr, err)
	}
	if r.Partial {
		fmt.Fprintln(stderr, "PARTIAL: some files could not be parsed or a module is empty")
		return exitPartial
	}
	blocked := slices.ContainsFunc(r.Findings, func(f rules.Finding) bool { return f.Level == rules.Blocked })
	if opts.failOnBlocker && blocked {
		fmt.Fprintln(stderr, "POLICY_BLOCKER: at least one module is BLOCKED")
		return exitPolicyBlocker
	}
	return exitOK
}

func runPlan(ctx context.Context, opts planOptions, stdout, stderr io.Writer, analyzer plugin.Analyzer) int {
	if err := artifact.CheckTarget(opts.out, ""); err != nil {
		return invalidInput(stderr, err)
	}
	data, err := workspace.ReadRegular(opts.report, artifact.MaxJSONSize)
	if err != nil {
		return invalidInput(stderr, fmt.Errorf("report: %w", err))
	}
	r, err := report.Decode(data, report.Analyzer{Name: analyzer.Name, Version: analyzer.Version}, plugin.Protocol)
	if err != nil {
		return invalidInput(stderr, fmt.Errorf("report: %w", err))
	}
	p, err := plan.Build(r, opts.module)
	if err != nil {
		return invalidInput(stderr, err)
	}
	if err := publish(ctx, opts.out, "plan", p, p.Markdown(r), stdout); err != nil {
		return execError(stderr, err)
	}
	return exitOK
}

// publish writes NAME.json and NAME.md, then prints their names.
func publish(ctx context.Context, out, name string, value any, markdown []byte, stdout io.Writer) error {
	data, err := report.Encode(value)
	if err != nil {
		return err
	}
	if ctx.Err() != nil {
		return errors.New("canceled")
	}
	files := []artifact.File{{Name: name + ".json", Data: data}, {Name: name + ".md", Data: markdown}}
	if err := artifact.Publish(out, files); err != nil {
		return err
	}
	for _, f := range files {
		fmt.Fprintln(stdout, f.Name)
	}
	return nil
}

func invalidInput(stderr io.Writer, err error) int {
	fmt.Fprintf(stderr, "INVALID_INPUT: %v\n", err)
	return exitInvalidInput
}

func execError(stderr io.Writer, err error) int {
	fmt.Fprintf(stderr, "EXEC_ERROR: %v\n", err)
	return exitExecError
}
