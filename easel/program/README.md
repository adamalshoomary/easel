# The easel program

This folder holds easel as one Go program. It writes the same notes as `skills/easel/scripts/easel.py`, byte for byte.

- `internal/core`: every rule for notes, grades, files, records and reports.
- `internal/chrome`: easel's own hidden Chrome.
- `internal/app`: the commands, the helper server, the sign-in, the bookmark, the install and the update.
- `wasm`: the rules for a browser. `wasm/main.go` lists the calls that a page can make.
- `skill`: the skill for coding agents. The program carries it, and writes it into the skill folders.
- `release`: the tool that makes the release files, the installers, the bridge from the Python helper, and a CI draft.
- `compare`: the tools that compare the program with the Python helper.

Use the Go standard library and pinned `golang.org/x` packages. Run these commands in `easel/`, the folder above this one.

Test:

```sh
go test ./...
```

Build for this computer:

```sh
go build -o program/easel ./program
```

Run the whole-command tests with Google Chrome against a fictional Canvas course:

```sh
python3 program/compare/whole_command.py program/easel
```

Make the release files for the six systems:

```sh
go run ./program/release OUT_DIR
```

Build for a browser:

```sh
GOOS=js GOARCH=wasm go build -trimpath -ldflags "-s -w" -o easel.wasm ./program/wasm
```

Compare with the Python helper. `WORK` is an empty scratch folder. `real` reads your saved Canvas data. `tests` and `fuzz` use made-up units. `stops` ends one program in the middle of a run, then lets both finish. Add `--wasm` to test the browser build.

```sh
python3 program/compare/compare.py --easel skills/easel/scripts/easel.py --work WORK tests
```

When you change a rule in `easel.py`, change it here, then run the comparison again.

WARNING: do not start Chrome with `HOME` set to a scratch folder on a Mac. Chrome then offers to reset the keychain. The program gives Chrome the real home folder. Set `EASEL_HOME` for tests.
