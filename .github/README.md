<div align="center">

# easel

**Your Canvas units, as clean Markdown notes.**

Weeks, assessments, rubrics, marks, feedback and grades, in one folder per unit.

[![Release](https://img.shields.io/github/v/release/adamalshoomary/easel?label=release&color=2b6cb0)](https://github.com/adamalshoomary/easel/releases/latest)
[![Tests](https://img.shields.io/github/actions/workflow/status/adamalshoomary/easel/test.yml?label=tests)](https://github.com/adamalshoomary/easel/actions/workflows/test.yml)
[![Licence](https://img.shields.io/badge/licence-MIT-718096)](/easel/LICENSE)

<a href="https://adamalshoomary.github.io/easel/"><img src="/easel/site/install-button.svg" alt="Install easel" height="44"></a>

</div>

```
IFB220 Introduction to AI/
├── INDEX.md            next due date, every assessment, every week
├── 1 Course Info/      staff, groups, announcements, Inbox
├── 2 Assessments/      brief, rubric, your files, mark, feedback; Grades.md
├── 3 Weeks/            one note per week
└── Files/              attachments, submissions, feedback PDFs, transcripts, slide text
```

You need Google Chrome or Microsoft Edge, and Python 3.8 or newer, on macOS, Windows or Linux.

## Install

On macOS or Linux, in Terminal:

```bash
curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | sh
```

On Windows, in PowerShell:

```powershell
irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex
```

The installer asks once whether to add easel to your command path. Say yes, then open a new terminal. If Python is missing, the Windows installer offers to install it for you. On macOS and Linux, the installer says how to get it and changes nothing.

<details>
<summary>Other ways to install</summary>

**In Claude Code.** Paste this into a Claude Code chat:

```
Install easel from https://github.com/adamalshoomary/easel.
```

Claude installs easel and asks you the same question about the command path.

**With Node.js**, on any system:

```bash
npx skills add adamalshoomary/easel -g
```

Then type `/easel` and your unit codes in a new Claude Code chat. That first run sets up the `easel` command.

</details>

## Use

In a terminal, type `easel` and your unit codes:

```
easel IFB201 IFB220
```

The first time, easel asks for your Canvas address, such as `https://canvas.qut.edu.au`, and the folder for your notes. Then it opens a browser window on Canvas. Sign in there once. easel keeps that sign-in, and later runs open no window and need no click.

In Claude Code, type `/easel IFB201 IFB220` instead. Claude runs the same command and shows you the summary.

In Codex, type `$easel IFB201 IFB220`. Codex asks once to run easel outside its sandbox. Choose Yes. If Codex says that it cannot run easel outside its sandbox, quit Codex and start it again with `codex -s workspace-write -a on-request`.

In Antigravity CLI, start `agy` in your home folder. Then type `/easel IFB201 IFB220`. Allow each easel command that agy asks to run.

Each assessment note holds the brief, the rubric with the level you reached on each criterion, your submitted files, the mark, the marker's comments and the marked-up PDF.

Lecture slides and Word handouts get a text file beside them, so you can search them. Each unit folder also keeps a list of everything Canvas showed easel and what it did with each item, in `.easel/coverage.md`.

Grades.md shows your average on marked work and the mark you need for each grade, using the drop rules and extra credit your unit set in Canvas. If Canvas shows no grade scale, easel asks for yours. Each later run updates the notes and lists what changed. Write your own notes under **My notes**. easel keeps them, and it never changes a file it did not create. A note you edit stays as you left it.

Add `--full` to read everything on Canvas again. Add `--media` to download video and audio too. To see every command, type `easel` alone.

## Use a bookmark

With the bookmark, easel reads Canvas through your own Chrome and keeps no Canvas sign-in. Each run takes one click, or two when marked feedback is due. The bookmark works in Google Chrome.

1. In a terminal, run `easel bookmark`. A page opens in Chrome.
2. Show the bookmarks bar: press Cmd+Shift+B on a Mac, or Ctrl+Shift+B on Windows and Linux.
3. Drag the **easel** button from the page to the bookmarks bar.
4. To update your notes, run `easel` with your unit codes, for example `easel IFB201 IFB220`. Then click the bookmark on any Canvas page.
5. If marked feedback is due, Chrome opens Canvas's document viewer. Click the bookmark once more on that page.

To let easel keep its own sign-in again, run `easel signin`.

## Privacy and limits

- easel runs on your computer. Canvas data goes from your browser to your notes folder.
- easel keeps its Canvas sign-in in its own browser profile, in `.easel` in your home folder. The browser encrypts it with a key in your system keychain. easel does not open your everyday profile for this.
- On Linux without a desktop keyring, easel keeps no sign-in. Use the bookmark there.
- In a bookmark run, easel reads one setting of your everyday Chrome, the download folder, to find the marked feedback file that Chrome saves.
- After your yes, the installer adds one line to your shell settings file, or easel's folder to your Windows user setting. This is the only change easel makes outside its own files.
- In Claude Code, Codex or Antigravity CLI, the agent sees the folder paths and the summary of each run. The summary can show assessment names, new marks and your average on marked work.
- If Claude reads Canvas through the Claude in Chrome extension, Claude also sees the address of the Canvas document viewer, which carries a session token.
- easel only reads Canvas. When easel opens a feedback file, Canvas marks it as seen.
- In a bookmark run, or through Claude in Chrome, marked-up PDFs need third-party cookies for Canvas. Chrome allows them by default.
- A video that Canvas hosts gets a transcript file when Canvas has subtitles for it. Recordings on other services, such as Echo360 and YouTube, and New Quizzes stay as links, with the service named.
- To name a Canvas tool link, easel opens the link's Canvas page. It never opens the tool itself.
- For a classic quiz, easel copies your attempts: each question, the options and whether you got it right. Canvas does not say which option you picked.
- If Canvas hides your unit total, easel still works out your average on marked work. Your university calculates your real result from the rules in your unit outline.
- If Canvas does not answer a read, the summary says INCOMPLETE and names the part. The notes keep the last good copy. Run easel again later.
- Each unit folder belongs to one Canvas site. easel refuses to update it from another site.
- easel updates itself from each new release. If an update is interrupted, the next run repairs it. To update now, run `easel update`.
- If you installed easel before 4.1.0, install it again. Those copies cannot update themselves.
- On a v3 folder, the first run backs up the v3 notes to `.easel/backups`.
- easel has run live on macOS with QUT Canvas, from a terminal, Claude Code, Codex and Antigravity CLI. On Windows and Linux, automatic tests run the whole command against a made-up Canvas course.

## For agents

If a user asks you to install easel from this page, follow these steps.

1. Ask the user whether easel may add its folder to the command path, so that they can type `easel` in any terminal.
2. On macOS or Linux, run `curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | EASEL_PATH=yes sh`. Write `EASEL_PATH=no` if the user said no.
3. On Windows, in Git Bash (Claude Code), run `EASEL_PATH=yes powershell -NoProfile -Command "irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex"`. In PowerShell (Codex), run `$env:EASEL_PATH='yes'; irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex`. Write `no` in place of `yes` if the user said no.
4. If the installer says that Python is missing, tell the user the line that it prints. On Windows, ask the user whether the installer may install Python for them. If the user agrees, run the Windows command again with `EASEL_PYTHON=yes` set the same way as `EASEL_PATH`. Elsewhere, run the installer again when the user says that Python is installed.
5. Tell the user to open a new terminal and type `easel` with their unit codes, for example `easel IFB201 IFB220`. In Claude Code, they can open a new chat in their notes folder and type `/easel IFB201 IFB220`. In Codex, they type `$easel IFB201 IFB220`. In Antigravity CLI, they start `agy` in their home folder and type `/easel IFB201 IFB220`.

Do not run easel in the chat where you installed easel. In that chat, Claude Code's safety check can stop easel's browser step.

## Licence

MIT. See [LICENSE](/easel/LICENSE).
