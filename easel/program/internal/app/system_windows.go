package app

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

// isGitBash is true for a pipe of Git Bash's window. That window gives a Windows program pipes in place of a terminal,
// and it names them "\msys-...-pty0-to-master".
func isGitBash(f *os.File) bool {
	var info struct {
		size uint32
		name [windows.MAX_PATH]uint16
	}
	if windows.GetFileInformationByHandleEx(windows.Handle(f.Fd()), windows.FileNameInfo, (*byte)(unsafe.Pointer(&info)), uint32(unsafe.Sizeof(info))) != nil {
		return false
	}
	n := windows.UTF16ToString(info.name[:min(int(info.size/2), len(info.name))])
	return (strings.HasPrefix(n, `\msys-`) || strings.HasPrefix(n, `\cygwin-`)) && strings.Contains(n, "-pty") && strings.HasSuffix(n, "-master")
}

// noSpaces is the short form of a path that holds a space, such as C:\Users\JOHNSM~1. It is the path itself when Windows
// keeps no short names.
func noSpaces(p string) string {
	if !strings.Contains(p, " ") {
		return p
	}
	long, err := windows.UTF16PtrFromString(p)
	if err != nil {
		return p
	}
	buf := make([]uint16, 1024)
	n, err := windows.GetShortPathName(long, &buf[0], uint32(len(buf)))
	if err != nil || n == 0 || int(n) >= len(buf) {
		return p
	}
	return windows.UTF16ToString(buf)
}

func detach(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: windows.DETACHED_PROCESS | windows.CREATE_NEW_PROCESS_GROUP}
}

func alive(pid int) bool {
	h, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, uint32(pid))
	if err != nil {
		return false
	}
	defer windows.CloseHandle(h)
	var code uint32
	return windows.GetExitCodeProcess(h, &code) == nil && code == 259 // STILL_ACTIVE
}

func lockFile(f *os.File) error {
	return windows.LockFileEx(windows.Handle(f.Fd()), windows.LOCKFILE_EXCLUSIVE_LOCK|windows.LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, new(windows.Overlapped))
}

// replaceProgram puts a new program in place of the old one. Windows refuses to replace a program that runs, and lets
// it get another name.
func replaceProgram(fresh, old string) error {
	aside := old + ".old"
	_ = os.Remove(aside)
	if err := os.Rename(old, aside); err != nil && !os.IsNotExist(err) {
		return err
	}
	if err := os.Rename(fresh, old); err != nil {
		_ = os.Rename(aside, old)
		return err
	}
	return nil
}

func clearOldProgram(p string) { _ = os.Remove(p + ".old") }

// Tests set EASEL_TEST_PATH_KEY to a registry key of their own, so that a test never changes the user's command path.
func pathKey() string {
	if k := os.Getenv("EASEL_TEST_PATH_KEY"); k != "" {
		return k
	}
	return "Environment"
}

func windowsPath() (value string, kind uint32) {
	k, err := registry.OpenKey(registry.CURRENT_USER, pathKey(), registry.QUERY_VALUE)
	if err != nil {
		return "", registry.EXPAND_SZ
	}
	defer k.Close()
	value, kind, err = k.GetStringValue("Path")
	if err != nil {
		return "", registry.EXPAND_SZ
	}
	return
}

func onWindowsPath(dir string) bool {
	value, _ := windowsPath()
	for _, p := range strings.Split(value, ";") {
		if e, err := registry.ExpandString(p); err == nil && strings.EqualFold(filepath.Clean(e), filepath.Clean(dir)) {
			return true
		}
	}
	return false
}

func addToWindowsPath(dir string) error {
	value, kind := windowsPath()
	k, _, err := registry.CreateKey(registry.CURRENT_USER, pathKey(), registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer k.Close()
	value = strings.TrimRight(value, ";") + when(strings.TrimRight(value, ";") != "", ";") + dir
	if kind == registry.SZ {
		err = k.SetStringValue("Path", value)
	} else {
		err = k.SetExpandStringValue("Path", value)
	}
	if err != nil {
		return err
	}
	// New terminals read the setting again after this message.
	what, _ := windows.UTF16PtrFromString("Environment")
	send := windows.NewLazySystemDLL("user32.dll").NewProc("SendMessageTimeoutW")
	_, _, _ = send.Call(0xffff, 0x001a, 0, uintptr(unsafe.Pointer(what)), 2, 5000, 0)
	return nil
}

// downloadsFolder is where Windows keeps this user's downloads.
func downloadsFolder() string {
	p, err := windows.KnownFolderPath(windows.FOLDERID_Downloads, 0)
	if err != nil {
		return ""
	}
	return p
}
