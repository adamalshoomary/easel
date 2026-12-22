//go:build unix

package app

import (
	"errors"
	"os"
	"os/exec"
	"syscall"
)

func isGitBash(*os.File) bool  { return false }
func noSpaces(p string) string { return p }

// detach makes a new program outlive this one.
func detach(cmd *exec.Cmd) { cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true} }

func alive(pid int) bool {
	err := syscall.Kill(pid, 0)
	return pid > 0 && (err == nil || errors.Is(err, syscall.EPERM))
}

func lockFile(f *os.File) error { return syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) }

// replaceProgram puts a new program in place of the old one, also while the old one runs.
func replaceProgram(fresh, old string) error { return os.Rename(fresh, old) }

func clearOldProgram(string) {}

// addToWindowsPath and onWindowsPath are for Windows only.
func addToWindowsPath(string) error { return errors.New("this is not Windows") }
func onWindowsPath(string) bool     { return false }
func downloadsFolder() string       { return "" }
