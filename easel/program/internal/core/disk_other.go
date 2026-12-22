//go:build !windows

package core

import (
	"errors"
	"syscall"
)

func otherDrive(err error) bool { return errors.Is(err, syscall.EXDEV) }

// heldOpen is a Windows matter. Elsewhere a refusal means a folder that easel may not write to, such as in an agent's sandbox.
func heldOpen(error) bool { return false }
