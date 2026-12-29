---
name: easel
description: Copy Canvas LMS units into organised Markdown notes for Obsidian or any Markdown app. One note per week and one per assessment, with the brief, rubric, the student's submission, marks, rubric levels reached, marker comments, annotated feedback PDFs, transcripts of Canvas-hosted lecture videos, the text of lecture slides and Word handouts, your quiz attempts, plus a Grades note with the mark needed for each grade and a coverage list of everything Canvas showed. Use when the user asks to scrape, sync, update, download or back up Canvas units, notes, rubrics, grades or feedback, or runs /easel with unit codes.
argument-hint: <UNIT CODES> [--canvas <url>] [--root <notes folder>] | update
allowed-tools: Bash, Read, AskUserQuestion, mcp__claude-in-chrome__tabs_context_mcp, mcp__claude-in-chrome__navigate, mcp__claude-in-chrome__javascript_tool, mcp__claude-in-chrome__browser_batch, mcp__claude-in-chrome__tabs_close_mcp, mcp__claude-in-chrome__list_connected_browsers
---

# easel

Run every step yourself, in this session. Do not spawn subagents. Do not read, explain or change the code. A normal run takes two or three tool calls. Keep messages to the user short and plain.

The easel command does the whole update. If easel's extension keeps the notes folder, the command starts the extension in the user's Chrome or Edge and waits for it. Otherwise it reads Canvas in its own window, with a sign-in that it keeps on this computer. This file starts the command and passes its questions to the user.

## Terms

- **Kit**: `${CLAUDE_SKILL_DIR}`. If that text appears unchanged, the kit is the folder that holds this file.
- **EASEL**: the easel command. In every command below, write `"${EASEL_HOME:-${USERPROFILE:-$HOME}/.easel}/bin/easel"` in place of `EASEL`, with the quotes. If your shell is PowerShell, write `& "$env:USERPROFILE\.easel\bin\easel.cmd"` instead.

## Values

Take each value from the user's message or from the prompt that loaded this skill.

- **UNIT CODES**: one or more codes, such as `IFB201 IFB220`. If none are given, ask the user with `AskUserQuestion`.
- **CANVAS URL**: such as `https://canvas.qut.edu.au`. Optional after the first run, because easel remembers it.
- **NOTES FOLDER**: the folder that holds the unit folders. Optional: easel uses the current folder or the folder from the last run.
- **FLAGS**: `--media` also downloads video, audio and files over 100 MB. `--no-feedback` skips annotated feedback. `--refresh-feedback` checks every marked file again. `--full` reads everything on Canvas again. Add `--full` only if the user asks for a full read or says that a change on Canvas is missing from the notes.

If the user types `update` with no unit codes, run `EASEL update`, say the result in one sentence, and stop.

## Step 1: check the easel command

1. Run `EASEL version`.
2. If it prints a version number, go to step 2.
3. Otherwise, run `python3 --version`. If it fails, or it mentions the Microsoft Store, run `python --version`. If that fails, run `py -3 --version`.
4. PY is the first command that prints Python 3.8 or newer. If no command works, go to "If Python is missing".
5. Run `PY "<kit>/scripts/easel.py" install --agent`. Then go to step 2.

## Step 2: run easel

Run this command with a Bash timeout of 600000. Put each value in double quotes. Leave out any value that you do not have.

```bash
EASEL <UNIT CODES> --agent --background --canvas "<CANVAS URL>" --root "<NOTES FOLDER>" <FLAGS>
```

Read every line of the output, and act on each of these lines:

- `easel updated` or `easel repaired`: tell the user that line in one sentence.
- `EXTENSION_STEP:`: tell the user the instruction after the colon, in plain words. easel goes on by itself when the user has done it.
- `easel in Chrome did not answer, so nothing was updated` (or Edge): tell the user what the line asks for. When the user has done it, run step 2 again.
- `NEW:`: after the report, tell the user that line in one sentence, with its link.
- `BOOKMARK_CLICK:`: tell the user the instruction after the colon, in plain words. For example: "Click the easel bookmark on any Canvas page."
- `If the browser asks where to save a file`: tell the user to click **Save** in that box.
- `CANVAS_NEEDED`: ask the user for the Canvas address with `AskUserQuestion`. Then run step 2 again with `--canvas`.
- `ROOT_NEEDED`: ask the user for the notes folder. Do not look for the folder yourself. Then run step 2 again with `--root`.
- `WRONG_SITE`: the unit folder belongs to another Canvas site. Tell the user the line, and ask which Canvas address or notes folder they meant. Then run step 2 again.
- `SIGNIN_NEEDED`: go to "First sign-in".
- `CHROME_NEEDED` or `NO_KEYRING`: easel cannot use a browser of its own on this computer. Read `<kit>/claude-in-chrome.md` and follow it.
- `BUSY`: tell the user that another easel run is going on. Stop.
- `SANDBOXED`: your agent ran easel inside its sandbox. Run the same command again outside the sandbox. If the user must approve that, tell the user that easel needs it to open its browser, read Canvas and write the notes. Run every later easel command outside the sandbox too.

If the last line starts with `STILL_RUNNING:`, the update goes on. Run the wait command that the line names, with a Bash timeout of 600000. Read its output in the same way.

If the output has a line that starts with `easel` and a version number, then a colon, the update has ended. Go to step 3. If the command ends with any other error, quote the error to the user and stop.

## Step 3: report

1. Show the user the summary exactly as printed, as plain text: from the line that starts with `easel` and a version number, to the line that starts with `Notes:`. Do not show the other lines. Do not add a list of steps that you took.
2. Do not show the full report. Each unit folder keeps it in `.easel/report.txt`.
3. If a line contains `SCALE_NEEDED`, ask the user for their grade scale with `AskUserQuestion`. Offer these options:
   - "1 to 7": `7:85,6:75,5:65,4:50,3:40,2:25,1:0`
   - "HD to F": `HD:85,D:75,C:65,P:50,F:0`
   - "A to F": `A:90,B:80,C:70,D:60,F:0`
   Then run `EASEL scale --canvas "<CANVAS URL>" --set "<the scale>"`. Then run `EASEL refresh <UNIT CODES>`. Tell the user that the Grades notes now show the mark needed for each grade.
4. If a line starts with `Needs you:`, tell the user each item in plain words.
5. If a unit line contains `INCOMPLETE`, Canvas did not answer every read or download. The notes keep the last good copy of each part that failed. Tell the user which part failed, in one sentence, and that running easel again later completes the update.
6. If a line starts with `PATH_QUESTION:`, ask the user with `AskUserQuestion`: "Add easel to your command path? Then you can type easel and your unit codes in any terminal, with no agent." Offer "Yes" and "No". Run `EASEL install --path yes` or `EASEL install --path no`. Tell the user the line that the command prints about how to update the notes.

## First sign-in

Ask the user with `AskUserQuestion`: "How should easel read Canvas?" Offer these options:

- "Add easel to my browser (Recommended)": no extra sign-in, and the notes update by themselves once a day. Go to "Set up the extension".
- "Sign in once here": easel keeps a Canvas sign-in of its own on this computer. Follow the steps below.
- "Use a bookmark": easel keeps no sign-in. Each run takes one click. Go to "Set up the bookmark".

easel keeps its own Canvas sign-in in a browser profile on this computer. The first run needs the user to sign in once.

1. Tell the user: "easel opens a browser window on Canvas. Sign in there once with your university account, and easel keeps the sign-in for later runs. If the page offers another account, such as a school, work or government account, choose Use another account and type your university email. To keep no sign-in, close the window."
2. Run `EASEL signin --agent --canvas "<CANVAS URL>"` with a Bash timeout of 600000. Leave out `--canvas` if you do not have the address.
3. If the output contains `Signed in to Canvas`, go back to step 2.
4. If the output says that the sign-in page shows a Microsoft error, tell the user that line in plain words.
5. Otherwise, ask the user with `AskUserQuestion`: "The sign-in window closed. How should easel read Canvas?" Offer these options:
   - "Sign in again": easel keeps a sign-in for later runs. Go back to item 2.
   - "Use a bookmark": easel uses the user's everyday browser and keeps no sign-in. Each run takes one click there. Go to "Set up the bookmark".
6. Never type a password, a code or any account detail for the user.

## Set up the extension

1. Tell the user: "Open https://chromewebstore.google.com/detail/iaeenpkakfppecnkokmjdkapndnbeool in Chrome or Edge and add easel. On the page that opens, find your university and choose Allow. Then click **Choose a folder and copy**, and choose this folder: <NOTES FOLDER>."
2. If you do not have the notes folder, ask the user which folder holds, or will hold, the unit folders.
3. Ask the user with `AskUserQuestion` whether easel's page says that the notes are ready. Offer "Yes" and "Stop".
4. If the user chooses "Yes", go back to step 2 with `--root "<NOTES FOLDER>"`. easel then starts the extension by itself.

## Set up the bookmark

1. Run `EASEL bookmark --agent --canvas "<CANVAS URL>"`.
2. The output starts with `BOOKMARK_ADD`, and it names a page that starts with `file://`.
3. Tell the user to open that page in Chrome or Edge and to follow its steps: show the bookmarks bar, then drag the **easel** button to it.
4. Ask the user with `AskUserQuestion` whether the bookmark is in the bookmarks bar. Offer "Done" and "Stop".
5. If the user chooses "Done", go back to step 2. The run asks for a click on a Canvas page.

## If Python is missing

easel's extension needs no Python. Ask the user with `AskUserQuestion`: "This computer has no Python. Use easel in your browser instead?" Offer "Yes (Recommended)" and "Install Python". If the user chooses "Yes", do items 1 and 2 of "Set up the extension", tell the user that easel then updates the notes once a day by itself, and stop. Otherwise:

- macOS: run `xcode-select --install`. Tell the user: "A window asks to install the command line developer tools. Click **Install**. It takes about five minutes." Every 60 seconds, run `python3 --version`, up to 15 times.
- Windows: ask the user with `AskUserQuestion`: "easel needs Python. Install it now? About 30 MB, no admin rights needed." If the user agrees, run `winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements`. Your shell does not see the new Python by name until the agent restarts. Use `"$LOCALAPPDATA/Programs/Python/Python312/python.exe"` as PY, with the quotes. If that fails, ask the user to restart the agent, then start this skill again.
- Linux: tell the user to run `sudo apt install python3`, or the command for their package manager. Wait for the user to say that it is done.

Then go back to step 1, item 5.

## Notes that the student edited

The student owns any note that they changed. Keep it exactly as they left it.

- Do not mention edited notes to the user. Students change notes by hand when their university changes a rule, for example about Gen AI use.
- Do not offer to replace an edited note.
- If the user asks to replace edited notes with the Canvas version, run `EASEL refresh <UNIT CODES> --reset-edited`. easel keeps a copy of each edited note in `.easel/backups`.

## Rules

- Do not create, edit, move or delete anything in a unit folder yourself.
- easel manages generated content in `1 Course Info/`, `2 Assessments/`, `3 Weeks/`, `Files/`, `INDEX.md` and `.easel/`.
- Folder location does not establish ownership. The student owns personal text, custom properties, edited content and unrelated files inside those folders too.
- Send Canvas no request that changes anything.
- If a unit fails, quote its error line to the user. Do not copy Canvas pages by hand.
