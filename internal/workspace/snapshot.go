package workspace

import (
	"cmp"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"maps"
	"os"
	"path"
	"slices"
	"strings"
	"syscall"

	"github.com/aupv9/modushift/internal/graph"
)

const (
	maxFileSize  = 1 << 20
	maxTotalSize = 32 << 20
)

var skippedDirs = []string{".git", ".venv", "__pycache__", "node_modules"}

// File is one Python source file held in memory.
type File struct {
	Module  string
	Path    string // POSIX path relative to the root
	Content []byte
}

// Snapshot is the only view of the project that later stages see.
type Snapshot struct {
	Config *Config
	Files  []File // sorted by path
}

// Take reads every Python file under the declared module directories.
func Take(root string, config *Config) (*Snapshot, error) {
	r, err := os.OpenRoot(root)
	if err != nil {
		return nil, errors.New("root is not a readable directory")
	}
	defer r.Close()

	w := &walker{root: r, folded: make(map[string]bool)}
	for _, id := range slices.Sorted(maps.Keys(config.Modules)) {
		dir := config.Modules[id]
		w.module = id
		// Check parents too, so that no component is a symlink.
		for i, c := range dir {
			if c == '/' {
				if err := w.requireDir(dir[:i]); err != nil {
					return nil, err
				}
			}
		}
		if err := w.requireDir(dir); err != nil {
			return nil, err
		}
		if err := w.walk(dir); err != nil {
			return nil, err
		}
	}
	slices.SortFunc(w.files, func(a, b File) int { return cmp.Compare(a.Path, b.Path) })
	return &Snapshot{Config: config, Files: w.files}, nil
}

type walker struct {
	root   *os.Root
	module string
	files  []File
	folded map[string]bool
	total  int
}

func (w *walker) requireDir(dir string) error {
	info, err := w.root.Lstat(dir)
	if err != nil || !info.IsDir() {
		return fmt.Errorf("module directory %s does not exist or is not a plain directory", dir)
	}
	return nil
}

func (w *walker) walk(dir string) error {
	f, _, err := w.open(dir)
	if err != nil {
		return err
	}
	entries, err := f.ReadDir(-1)
	f.Close()
	if err != nil {
		return errors.New("a source directory is not readable")
	}
	for _, entry := range entries {
		p := path.Join(dir, entry.Name())
		if entry.IsDir() {
			if slices.Contains(skippedDirs, entry.Name()) {
				continue
			}
			if err := w.walk(p); err != nil {
				return err
			}
			continue
		}
		if err := w.file(p); err != nil {
			return err
		}
	}
	return nil
}

func (w *walker) file(p string) error {
	info, err := w.root.Lstat(p)
	if err != nil {
		return errors.New("a source entry is not readable")
	}
	if !info.Mode().IsRegular() {
		return errors.New("symlinks and special files are not allowed in module directories")
	}
	if stat, ok := info.Sys().(*syscall.Stat_t); !ok || stat.Nlink > 1 {
		return errors.New("files with several hard links are not allowed in module directories")
	}
	if !strings.HasSuffix(p, ".py") {
		return nil
	}
	if !graph.ValidPath(p) {
		return errors.New("a source path has unsupported characters or is too long")
	}
	folded := strings.ToLower(p)
	if w.folded[folded] {
		return fmt.Errorf("%s differs from another path only by case", p)
	}
	w.folded[folded] = true
	if len(w.files) == graph.MaxFiles {
		return fmt.Errorf("more than %d source files", graph.MaxFiles)
	}

	f, opened, err := w.open(p)
	if err != nil {
		return err
	}
	defer f.Close()
	if !os.SameFile(info, opened) {
		return errors.New("a source file changed during the scan")
	}
	content, err := readLimited(f, maxFileSize)
	if err != nil {
		return fmt.Errorf("%s: %w", p, err)
	}
	if w.total += len(content); w.total > maxTotalSize {
		return errors.New("source files are too large in total")
	}
	w.files = append(w.files, File{Module: w.module, Path: p, Content: content})
	return nil
}

// open opens p without blocking on a FIFO and confirms that the handle is the
// entry itself rather than something a symlink pointed to.
func (w *walker) open(p string) (*os.File, os.FileInfo, error) {
	f, err := w.root.OpenFile(p, os.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, nil, errors.New("a source entry is not readable")
	}
	opened, err := f.Stat()
	entry, lerr := w.root.Lstat(p)
	if err != nil || lerr != nil || !os.SameFile(opened, entry) {
		f.Close()
		return nil, nil, errors.New("a source entry changed during the scan")
	}
	return f, opened, nil
}

// Paths maps each file path to its module.
func (s *Snapshot) Paths() map[string]string {
	paths := make(map[string]string, len(s.Files))
	for _, f := range s.Files {
		paths[f.Path] = f.Module
	}
	return paths
}

// Fingerprint hashes the config, then each path and content, every block
// prefixed with its length as a big-endian uint64 (TSD section 2).
func (s *Snapshot) Fingerprint() string {
	h := sha256.New()
	block := func(data []byte) {
		var size [8]byte
		binary.BigEndian.PutUint64(size[:], uint64(len(data)))
		h.Write(size[:])
		h.Write(data)
	}
	block(s.Config.Raw)
	for _, f := range s.Files {
		block([]byte(f.Path))
		block(f.Content)
	}
	return hex.EncodeToString(h.Sum(nil))
}
