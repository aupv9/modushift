// Package artifact checks output directories and publishes files into them
// atomically (TSD section 1).
package artifact

import (
	"crypto/rand"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

// MaxJSONSize is the largest JSON artifact that is written or read.
const MaxJSONSize = 64 << 20

// File is one artifact to publish.
type File struct {
	Name string
	Data []byte
}

// CheckTarget validates an output directory before any work starts. root is
// the scanned directory, or empty when there is none.
func CheckTarget(out, root string) error {
	if hasSymlink(out) {
		return errors.New("--out must not contain symlinks")
	}
	if _, err := os.Lstat(out); err == nil {
		return errors.New("--out already exists")
	} else if !errors.Is(err, os.ErrNotExist) {
		return errors.New("--out is not usable")
	}
	parent, err := filepath.Abs(filepath.Dir(filepath.Clean(out)))
	if err != nil {
		return errors.New("--out is not usable")
	}
	info, err := os.Stat(parent)
	if err != nil || !info.IsDir() {
		return errors.New("the parent of --out must be an existing directory")
	}
	const writeAndSearch = 0x2 | 0x1
	if syscall.Access(parent, writeAndSearch) != nil {
		return errors.New("the parent of --out must be writable")
	}
	if root == "" {
		return nil
	}
	rootInfo, err := os.Stat(root)
	if err != nil {
		return errors.New("root is not a readable directory")
	}
	// Compare identities rather than names: the working directory may be
	// reached through a symlink and the file system may ignore case.
	if parent, err = filepath.EvalSymlinks(parent); err != nil {
		return errors.New("--out is not usable")
	}
	for dir := parent; ; dir = filepath.Dir(dir) {
		if info, err := os.Stat(dir); err == nil && os.SameFile(info, rootInfo) {
			return errors.New("--out must not be inside --root")
		}
		if dir == filepath.Dir(dir) {
			return nil
		}
	}
}

// hasSymlink checks each component of the path as the user wrote it.
func hasSymlink(p string) bool {
	for i := 1; i <= len(p); i++ {
		if i < len(p) && p[i] != filepath.Separator {
			continue
		}
		prefix := strings.TrimRight(p[:i], string(filepath.Separator))
		if prefix == "" {
			continue
		}
		if info, err := os.Lstat(prefix); err == nil && info.Mode()&os.ModeSymlink != 0 {
			return true
		}
	}
	return false
}

// Publish writes files to a staging directory next to out, then moves it into
// place. It never replaces existing data: out is claimed with Mkdir, and the
// rename only succeeds while the claimed directory is still empty.
func Publish(out string, files []File) (err error) {
	out = filepath.Clean(out)
	staging := filepath.Join(filepath.Dir(out), ".modushift-"+rand.Text())
	if os.Mkdir(staging, 0o777) != nil {
		return errors.New("cannot create the staging directory")
	}
	defer func() {
		if err != nil {
			os.RemoveAll(staging)
		}
	}()
	for _, f := range files {
		if os.WriteFile(filepath.Join(staging, f.Name), f.Data, 0o666) != nil {
			return errors.New("cannot write the artifacts")
		}
	}
	if os.Mkdir(out, 0o777) != nil {
		return errors.New("--out was created by someone else or is not writable")
	}
	if syscall.Rename(staging, out) != nil {
		os.Remove(out) // removes only the empty directory claimed above
		return errors.New("--out was modified by someone else or is not writable")
	}
	return nil
}
