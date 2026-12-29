package workspace

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"os"
	"slices"
	"strings"

	"github.com/aupv9/modushift/internal/graph"
	"github.com/aupv9/modushift/internal/strictjson"
)

const (
	stackFastAPI  = "fastapi-sqlalchemy"
	maxConfigSize = 64 << 10
)

// Config is the validated project declaration.
type Config struct {
	Modules map[string]string // module ID to directory
	Owners  map[string]string // table to module ID
	Raw     []byte            // original bytes, used by the fingerprint
}

// ReadConfig loads and validates the config file.
func ReadConfig(path string) (*Config, error) {
	data, err := ReadRegular(path, maxConfigSize)
	if err != nil {
		return nil, fmt.Errorf("config: %w", err)
	}
	config, err := parseConfig(data)
	if err != nil {
		return nil, fmt.Errorf("config: %w", err)
	}
	return config, nil
}

// ReadRegular reads a regular file of at most limit bytes. Errors omit the
// path, which may be absolute.
func ReadRegular(path string, limit int64) ([]byte, error) {
	// Check before opening: opening a FIFO would block.
	if info, err := os.Stat(path); err != nil || !info.Mode().IsRegular() {
		return nil, errors.New("not a readable regular file")
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, errors.New("not a readable regular file")
	}
	defer f.Close()
	return readLimited(f, limit)
}

func readLimited(r io.Reader, limit int64) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil {
		return nil, errors.New("read failed")
	}
	if int64(len(data)) > limit {
		return nil, errors.New("file is too large")
	}
	return data, nil
}

func parseConfig(data []byte) (*Config, error) {
	value, err := strictjson.Parse(data)
	if err != nil {
		return nil, err
	}
	object, ok := value.(map[string]any)
	if !ok {
		return nil, errors.New("must be an object")
	}
	fields := slices.Sorted(maps.Keys(object))
	if !slices.Equal(fields, []string{"modules", "owners", "schema", "stack"}) {
		return nil, errors.New("must have exactly the fields schema, stack, modules and owners")
	}
	if object["schema"] != json.Number("1") {
		return nil, errors.New("schema must be 1")
	}
	if object["stack"] != stackFastAPI {
		return nil, errors.New("stack must be " + stackFastAPI)
	}
	modules, err := stringMap(object["modules"], "modules")
	if err != nil {
		return nil, err
	}
	owners, err := stringMap(object["owners"], "owners")
	if err != nil {
		return nil, err
	}
	if len(modules) < 1 || len(modules) > graph.MaxModules {
		return nil, fmt.Errorf("modules must have 1 to %d entries", graph.MaxModules)
	}
	if len(owners) > graph.MaxOwners {
		return nil, fmt.Errorf("owners must have at most %d entries", graph.MaxOwners)
	}
	if err := checkDirs(modules); err != nil {
		return nil, err
	}
	for _, owner := range owners {
		if _, ok := modules[owner]; !ok {
			return nil, errors.New("owners refers to an undeclared module")
		}
	}
	return &Config{Modules: modules, Owners: owners, Raw: data}, nil
}

func stringMap(value any, field string) (map[string]string, error) {
	object, ok := value.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("%s must be an object", field)
	}
	result := make(map[string]string, len(object))
	for key, v := range object {
		s, ok := v.(string)
		if !ok || !graph.ValidID(key) {
			return nil, fmt.Errorf("%s has an invalid entry", field)
		}
		result[key] = s
	}
	return result, nil
}

// checkDirs rejects invalid, duplicate and nested directories, ignoring case.
func checkDirs(modules map[string]string) error {
	seen := make(map[string]bool, len(modules))
	for _, dir := range modules {
		if !graph.ValidPath(dir) {
			return errors.New("modules has an invalid directory")
		}
		folded := strings.ToLower(dir)
		if seen[folded] {
			return errors.New("two modules share a directory")
		}
		seen[folded] = true
	}
	for dir := range seen {
		for i, c := range dir {
			if c == '/' && seen[dir[:i]] {
				return errors.New("module directories must not be nested")
			}
		}
	}
	return nil
}

// ModuleIDs returns the sorted module IDs.
func (c *Config) ModuleIDs() []string { return slices.Sorted(maps.Keys(c.Modules)) }
