package chrome

import "syscall"

// endWithParent makes the system end Chrome when easel ends, also after a forced stop. Chrome 158 can hang when its pipe
// closes while it restores its last session, and it then ignores a polite stop.
func endWithParent(a *syscall.SysProcAttr) { a.Pdeathsig = syscall.SIGKILL }
