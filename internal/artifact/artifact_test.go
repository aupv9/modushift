package artifact

import (
	"os"
	"path/filepath"
	"testing"
)

// tempDir avoids symlinks such as /var on macOS, which CheckTarget rejects.
func tempDir(t *testing.T) string {
	t.Helper()
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	return dir
}

func TestCheckTarget(t *testing.T) {
	dir := tempDir(t)
	root := filepath.Join(dir, "root")
	if err := os.MkdirAll(filepath.Join(root, "sub"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "file"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	for name, target := range map[string]string{"link": "root", "dangling": "nowhere"} {
		if err := os.Symlink(target, filepath.Join(dir, name)); err != nil {
			t.Fatal(err)
		}
	}
	tests := []struct {
		name, out string
		ok        bool
	}{
		{"new directory", "out", true},
		{"trailing slash", "out/", true},
		{"name that extends root", "root2", true},
		{"existing directory", "root", false},
		{"existing file", "file", false},
		{"missing parent", "x/out", false},
		{"parent is a file", "file/out", false},
		{"inside root", "root/out", false},
		{"deep inside root", "root/sub/out", false},
		{"through a symlink", "link/out", false},
		{"symlink then parent", "link/../out", false},
		{"dangling symlink", "dangling", false},
	}
	for _, tt := range tests {
		if err := CheckTarget(dir+"/"+tt.out, root); (err == nil) != tt.ok {
			t.Errorf("%s: error = %v, want ok = %v", tt.name, err, tt.ok)
		}
	}
	t.Chdir(root)
	if CheckTarget("out", ".") == nil {
		t.Error("relative output inside the root was accepted")
	}
	if err := CheckTarget("../out", "."); err != nil {
		t.Errorf("relative output outside the root: %v", err)
	}
}

func TestPublish(t *testing.T) {
	dir := tempDir(t)
	out := filepath.Join(dir, "out")
	files := []File{{"a.json", []byte("{}")}, {"a.md", []byte("#")}}
	if err := Publish(out, files); err != nil {
		t.Fatal(err)
	}
	// A second publish conflicts and must leave the first result alone.
	if Publish(out, []File{{"a.json", []byte("new")}}) == nil {
		t.Error("existing output was replaced")
	}
	if data, _ := os.ReadFile(filepath.Join(out, "a.json")); string(data) != "{}" {
		t.Errorf("a.json = %q", data)
	}
	if entries, _ := os.ReadDir(dir); len(entries) != 1 {
		t.Errorf("staging was not cleaned up: %v", entries)
	}
}
