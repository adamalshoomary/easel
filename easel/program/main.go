// Command easel copies Canvas units into Markdown notes.
package main

import (
	"os"

	"github.com/adamalshoomary/easel/easel/program/internal/app"
)

func main() { os.Exit(app.Main(os.Args[1:])) }
