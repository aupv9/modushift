package workspace

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

const validConfig = `{"schema":1,"stack":"fastapi-sqlalchemy","modules":{"a":"a","b":"pkg/b"},"owners":{"t":"a"}}`

func TestParseConfig(t *testing.T) {
	if _, err := parseConfig([]byte(validConfig)); err != nil {
		t.Fatal(err)
	}
	many := make([]string, 257)
	for i := range many {
		many[i] = fmt.Sprintf(`"m%d":"d%d"`, i, i)
	}
	replace := func(old, new string) string { return strings.Replace(validConfig, old, new, 1) }
	for name, doc := range map[string]string{
		"not an object":      `[]`,
		"missing field":      replace(`,"owners":{"t":"a"}`, ``),
		"extra field":        replace(`"schema":1`, `"schema":1,"x":1`),
		"field case":         replace(`"schema"`, `"Schema"`),
		"schema version":     replace(`"schema":1`, `"schema":2`),
		"schema string":      replace(`"schema":1`, `"schema":"1"`),
		"stack":              replace("fastapi-sqlalchemy", "rails"),
		"no modules":         replace(`"a":"a","b":"pkg/b"`, ``),
		"too many modules":   replace(`"b":"pkg/b"`, strings.Join(many, ",")),
		"bad ID":             replace(`"b":`, `"B":`),
		"non-string dir":     replace(`"pkg/b"`, `1`),
		"escaping dir":       replace(`pkg/b`, `../b`),
		"absolute dir":       replace(`pkg/b`, `/b`),
		"dot dir":            replace(`pkg/b`, `.`),
		"same dir":           replace(`pkg/b`, `a`),
		"same dir by case":   replace(`pkg/b`, `A`),
		"nested dir":         replace(`pkg/b`, `a/b`),
		"nested dir by case": replace(`pkg/b`, `A/b`),
		"unknown owner":      replace(`"t":"a"`, `"t":"z"`),
		"bad table":          replace(`"t":"a"`, `"T":"a"`),
	} {
		if _, err := parseConfig([]byte(doc)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

// project creates modules a and pkg/b with the given extra files.
func project(t *testing.T, files map[string]string) (string, *Config) {
	t.Helper()
	root := t.TempDir()
	for _, dir := range []string{"a", "pkg/b"} {
		if err := os.MkdirAll(filepath.Join(root, dir), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	for name, content := range files {
		p := filepath.Join(root, name)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	config, err := parseConfig([]byte(validConfig))
	if err != nil {
		t.Fatal(err)
	}
	return root, config
}

func TestTake(t *testing.T) {
	root, config := project(t, map[string]string{
		"a/z.py": "z", "a/sub/x.py": "x", "a.py": "outside", "pkg/b/empty.py": "", "pkg/other.py": "outside",
		"a/notes.txt": "n", "a/__pycache__/c.py": "c", "a/.venv/d.py": "d", "a/.cache/e.txt": "e",
	})
	s, err := Take(root, config)
	if err != nil {
		t.Fatal(err)
	}
	var got []string
	for _, f := range s.Files {
		got = append(got, f.Module+":"+f.Path+"="+string(f.Content))
	}
	if want := "a:a/sub/x.py=x a:a/z.py=z b:pkg/b/empty.py="; strings.Join(got, " ") != want {
		t.Errorf("files = %v, want %s", got, want)
	}

	// Independent construction of the hashed byte string from TSD section 2.
	var hashed []byte
	for _, block := range []string{validConfig, "a/sub/x.py", "x", "a/z.py", "z", "pkg/b/empty.py", ""} {
		hashed = append(hashed, 0, 0, 0, 0, 0, 0, 0, byte(len(block)))
		hashed = append(hashed, block...)
	}
	sum := sha256.Sum256(hashed)
	if s.Fingerprint() != hex.EncodeToString(sum[:]) {
		t.Error("fingerprint does not match the specification")
	}
}

func TestTakeRejects(t *testing.T) {
	big := strings.Repeat("#", maxFileSize+1)
	tests := map[string]func(root string) error{
		"file symlink":     func(r string) error { return os.Symlink("x.py", filepath.Join(r, "a/link.py")) },
		"non-py symlink":   func(r string) error { return os.Symlink("x.py", filepath.Join(r, "a/link")) },
		"escaping symlink": func(r string) error { return os.Symlink("/etc", filepath.Join(r, "a/etc")) },
		"hard link":        func(r string) error { return os.Link(filepath.Join(r, "a/x.py"), filepath.Join(r, "a/y.py")) },
		"FIFO":             func(r string) error { return syscall.Mkfifo(filepath.Join(r, "a/pipe.py"), 0o644) },
		"large file":       func(r string) error { return os.WriteFile(filepath.Join(r, "a/big.py"), []byte(big), 0o644) },
		"path characters":  func(r string) error { return os.WriteFile(filepath.Join(r, "a/b c.py"), nil, 0o644) },
		"missing module":   func(r string) error { return os.Remove(filepath.Join(r, "pkg/b")) },
		"module symlink": func(r string) error {
			if err := os.Remove(filepath.Join(r, "pkg/b")); err != nil {
				return err
			}
			return os.Symlink("../a", filepath.Join(r, "pkg/b"))
		},
		"parent symlink": func(r string) error {
			if err := os.Rename(filepath.Join(r, "pkg"), filepath.Join(r, "real")); err != nil {
				return err
			}
			return os.Symlink("real", filepath.Join(r, "pkg"))
		},
	}
	for name, setup := range tests {
		t.Run(name, func(t *testing.T) {
			root, config := project(t, map[string]string{"a/x.py": "x"})
			if err := setup(root); err != nil {
				t.Fatal(err)
			}
			_, err := Take(root, config)
			if err == nil {
				t.Fatal("accepted")
			}
			if strings.Contains(err.Error(), root) {
				t.Errorf("error leaks an absolute path: %v", err)
			}
		})
	}
	t.Run("names differing by case", func(t *testing.T) {
		root, config := project(t, map[string]string{"a/x.py": "x", "a/X.py": "x"})
		if entries, _ := os.ReadDir(filepath.Join(root, "a")); len(entries) < 2 {
			t.Skip("the file system ignores case")
		}
		if _, err := Take(root, config); err == nil {
			t.Error("accepted")
		}
	})
	t.Run("total size", func(t *testing.T) {
		files := make(map[string]string)
		for i := range 33 {
			files[fmt.Sprintf("a/f%d.py", i)] = big[:maxFileSize]
		}
		root, config := project(t, files)
		if _, err := Take(root, config); err == nil {
			t.Error("accepted")
		}
	})
}
