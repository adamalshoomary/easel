package chrome

import (
	"fmt"
	"os"
	"os/exec"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

// launch starts Chrome with the pipe as two handles that it inherits, in a process group of its own: Ctrl-C reaches
// easel, and easel closes Chrome.
func launch(cmd *exec.Cmd, in, out *os.File, exited chan struct{}) error {
	hs := []syscall.Handle{syscall.Handle(in.Fd()), syscall.Handle(out.Fd())}
	for _, h := range hs {
		if err := windows.SetHandleInformation(windows.Handle(h), windows.HANDLE_FLAG_INHERIT, windows.HANDLE_FLAG_INHERIT); err != nil {
			return err
		}
	}
	at := fmt.Sprintf("--remote-debugging-io-pipes=%d,%d", hs[0], hs[1])
	cmd.Args = append(cmd.Args[:2:2], append([]string{at}, cmd.Args[2:]...)...)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: windows.CREATE_NEW_PROCESS_GROUP, AdditionalInheritedHandles: hs}
	if err := cmd.Start(); err != nil {
		return err
	}
	endWithParent(cmd.Process.Pid)
	go func() {
		_ = cmd.Wait()
		close(exited)
	}()
	return nil
}

// endWithParent puts Chrome in a job that Windows ends when easel ends, also after a forced stop. The job's handle
// stays open for as long as easel runs. Chrome runs without the job when Windows refuses it.
func endWithParent(pid int) {
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return
	}
	var info windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION
	info.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | windows.JOB_OBJECT_LIMIT_BREAKAWAY_OK
	_, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&info)), uint32(unsafe.Sizeof(info)))
	if err == nil {
		var p windows.Handle
		if p, err = windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(pid)); err == nil {
			err = windows.AssignProcessToJobObject(job, p)
			windows.CloseHandle(p)
		}
	}
	if err != nil {
		windows.CloseHandle(job)
	}
}

// EndStray is not needed here: the job ends Chrome with easel.
func EndStray(string) {}
