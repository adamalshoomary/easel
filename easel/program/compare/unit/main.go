// Command unit runs one trial for compare.py: the notes of one unit from a spec, with no browser.
package main

import (
	"fmt"
	"os"

	"github.com/adamalshoomary/easel/easel/program/internal/core"
)

func main() {
	for _, spec := range os.Args[1:] {
		out, err := core.Trial(spec)
		if err != nil {
			f, _ := err.(core.Failure)
			out = "FAILED " + f.Kind + ": " + f.Msg
		}
		fmt.Println(out)
	}
}
