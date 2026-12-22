package core

import (
	"errors"
	"io/fs"
	"syscall"
)

const (
	errNotSameDevice    = syscall.Errno(17)
	errSharingViolation = syscall.Errno(32)
)

func otherDrive(err error) bool { return errors.Is(err, errNotSameDevice) }

func heldOpen(err error) bool {
	return errors.Is(err, fs.ErrPermission) || errors.Is(err, errSharingViolation)
}
