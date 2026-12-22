//go:build unix && !linux

package chrome

import "syscall"

// endWithParent does nothing here: the system has no such call. EndStray does the work on the next run.
func endWithParent(*syscall.SysProcAttr) {}
