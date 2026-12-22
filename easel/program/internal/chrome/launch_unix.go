//go:build unix

package chrome

import (
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// launch starts Chrome with the pipe as its files 3 and 4, in a session of its own: Ctrl-C reaches easel, and easel
// closes Chrome.
func launch(cmd *exec.Cmd, in, out *os.File, exited chan struct{}) error {
	cmd.ExtraFiles = []*os.File{in, out}
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	endWithParent(cmd.SysProcAttr)
	started := make(chan error)
	go func() {
		// Linux ends Chrome when the thread that started it ends, so this thread stays until Chrome has ended.
		runtime.LockOSThread()
		defer runtime.UnlockOSThread()
		err := cmd.Start()
		started <- err
		if err == nil {
			_ = cmd.Wait()
			close(exited)
		}
	}()
	return <-started
}

// EndStray ends a Chrome that an earlier run left open on easel's profile. A new Chrome on that profile would hand its
// work to the old one and stop. Only easel uses the profile, and the caller holds easel's lock.
func EndStray(profile string) {
	link, err := os.Readlink(filepath.Join(profile, "SingletonLock"))
	if err != nil {
		return
	}
	pid, err := strconv.Atoi(link[strings.LastIndexByte(link, '-')+1:])
	if err != nil || pid <= 1 || !strings.Contains(output(10*time.Second, "ps", "-ww", "-p", strconv.Itoa(pid), "-o", "command="), "--user-data-dir="+profile) {
		return
	}
	for _, sig := range []syscall.Signal{syscall.SIGTERM, syscall.SIGKILL} {
		if syscall.Kill(pid, sig) != nil {
			return
		}
		for range 100 {
			if syscall.Kill(pid, 0) != nil {
				return
			}
			time.Sleep(100 * time.Millisecond)
		}
	}
}
