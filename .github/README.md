<div align="center">

<a href="https://adamalshoomary.github.io/easel/#gh-light-mode-only"><picture><source media="(prefers-reduced-motion: reduce)" srcset="/.github/readme/still.png"><img src="/.github/readme/logo.webp" alt="easel. An oak easel stands in front of the name, and its canvas shows exactly the letters it hides, in paint. It rolls to other letters and paints those." width="838"></picture></a><a href="https://adamalshoomary.github.io/easel/#gh-dark-mode-only"><picture><source media="(prefers-reduced-motion: reduce)" srcset="/.github/readme/still-dark.png"><img src="/.github/readme/logo-dark.webp" alt="easel. An oak easel stands in front of the name, and its canvas shows exactly the letters it hides, in paint. It rolls to other letters and paints those." width="838"></picture></a>

**Your Canvas units, kept as notes.**

<a href="https://adamalshoomary.github.io/easel/"><img src="/easel/site/install-button.svg" alt="Install easel" height="44"></a>

<a href="https://adamalshoomary.github.io/easel/#gh-light-mode-only"><picture><source media="(prefers-reduced-motion: reduce)" srcset="/.github/readme/copy-still.png"><img src="/.github/readme/copy.webp" alt="easel's page in Chrome. A click on Copy 4 units paints one square after another for each unit. Then the page says that the notes are ready." width="620"></picture></a><a href="https://adamalshoomary.github.io/easel/#gh-dark-mode-only"><picture><source media="(prefers-reduced-motion: reduce)" srcset="/.github/readme/copy-still-dark.png"><img src="/.github/readme/copy-dark.webp" alt="easel's page in Chrome. A click on Copy 4 units paints one square after another for each unit. Then the page says that the notes are ready." width="620"></picture></a>

</div>

Each unit gets one folder:

```
IFB220 Introduction to AI/
├── INDEX.md            next due date, every assessment, every week
├── 1 Course Info/      staff, groups, announcements, Inbox
├── 2 Assessments/      brief, rubric, your files, mark, feedback; Grades.md
├── 3 Weeks/            one note per week
└── Files/              attachments, submissions, feedback PDFs, transcripts, slide text
```

easel runs on your computer and only reads Canvas. Canvas data goes from your browser to your notes folder.

### Install

1. Open [easel in Google's store](https://chromewebstore.google.com/detail/iaeenpkakfppecnkokmjdkapndnbeool) in Chrome or Edge, and add it.
2. easel opens by itself. Type a few letters of your university's name, choose it, then click **Allow**.
3. Click **Choose a folder and copy**. Make a new folder inside Documents, or choose your Obsidian vault.

You need no Python, no terminal and no extra sign-in. In Edge, allow other stores first if the page asks.

### Use

easel updates your notes once a day while your browser is open. To update them now, click the puzzle piece at the top right of your browser, then **easel**, then **Update now**.

Write your own notes under **My notes**. easel keeps them, and it never changes a file it did not create. A note you edit stays as you left it. INDEX.md in each unit says what was new.

### More

<details>
<summary>What the notes hold</summary>

- Each assessment note holds the brief, the rubric with the level you reached on each criterion, your submitted files, the mark, the marker's comments and the marked-up PDF.
- Grades.md shows your average on marked work and the mark you need for each grade, using the drop rules and extra credit your unit set in Canvas. If Canvas shows no grade scale, easel asks for yours.
- If Canvas hides your unit total, easel still works out your average on marked work. Your university calculates your real result from the rules in your unit outline.
- Lecture slides and Word handouts get a text file beside them, so you can search them.
- A video that Canvas hosts gets a transcript file when Canvas has subtitles for it. Recordings on other services, such as Echo360 and YouTube, and New Quizzes stay as links, with the service named.
- If Canvas does not answer everything, easel says so and names the part. The notes keep the last good copy, and the next update tries again.
- Each unit folder belongs to one Canvas site. easel refuses to update it from another site.
- For a classic quiz, easel copies your attempts: each question, the options and whether you got it right. Canvas does not say which option you picked.
- Each unit folder keeps a list of everything Canvas showed easel and what it did with each item, in `.easel/coverage.md`.

</details>

<details>
<summary>Use it from a terminal</summary>

The `easel` command writes the same notes. You need Google Chrome or Microsoft Edge, and Python 3.8 or newer, on macOS, Windows or Linux.

On macOS or Linux, in Terminal:

```bash
curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | sh
```

On Windows, in PowerShell:

```powershell
irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex
```

The installer asks once whether to add easel to your command path. Say yes, then open a new terminal. If Python is missing, the Windows installer offers to install it for you. On macOS and Linux, the installer says how to get it and changes nothing.

Type `easel` and your unit codes:

```
easel IFB201 IFB220
```

If you use easel in your browser, start the command in the same notes folder. The command then opens easel in your browser and shows you the result.

Without easel in your browser, the command asks for your Canvas address, such as `https://canvas.qut.edu.au`, and the folder for your notes. Then it opens a browser window on Canvas. Sign in there once. easel keeps that sign-in, and later runs open no window and need no click.

- Add `--full` to read everything on Canvas again. Add `--media` to download video and audio too. To see every command, type `easel` alone.
- The command updates itself from each new release. If an update is interrupted, the next run repairs it. To update now, run `easel update`.
- If you installed easel before 4.1.0, install it again. Those copies cannot update themselves.
- On a v3 folder, the first run backs up the v3 notes to `.easel/backups`.

</details>

<details>
<summary>Use it from Claude Code, Codex or Antigravity CLI</summary>

To install easel from Claude Code, paste this into a chat:

```
Install easel from https://github.com/adamalshoomary/easel.
```

Claude installs easel and asks you the same question about the command path.

With Node.js, on any system:

```bash
npx skills add adamalshoomary/easel -g
```

Then type `/easel` and your unit codes in a new Claude Code chat. That first run sets up the `easel` command.

- In Claude Code, type `/easel IFB201 IFB220`. Claude starts easel, in your browser if you use it there, and shows you the summary.
- In Codex, type `$easel IFB201 IFB220`. Codex asks once to run easel outside its sandbox. Choose Yes. If Codex says that it cannot run easel outside its sandbox, quit Codex and start it again with `codex -s workspace-write -a on-request`.
- In Antigravity CLI, start `agy` in your home folder. Then type `/easel IFB201 IFB220`. Allow each easel command that agy asks to run.

</details>

<details>
<summary>Use a bookmark, and keep no sign-in</summary>

The bookmark belongs to the `easel` command. With it, easel reads Canvas through your own Chrome and keeps no Canvas sign-in. Each run takes one click, or two when marked feedback is due. The bookmark works in Google Chrome.

1. In a terminal, run `easel bookmark`. A page opens in Chrome.
2. Show the bookmarks bar: press Cmd+Shift+B on a Mac, or Ctrl+Shift+B on Windows and Linux.
3. Drag the **easel** button from the page to the bookmarks bar.
4. To update your notes, run `easel` with your unit codes, for example `easel IFB201 IFB220`. Then click the bookmark on any Canvas page.
5. If marked feedback is due, Chrome opens Canvas's document viewer. Click the bookmark once more on that page.

To let easel keep its own sign-in again, run `easel signin`.

</details>

<details>
<summary>What easel reads, keeps and changes</summary>

- When easel opens a feedback file, Canvas marks it as seen.
- In your browser, easel asks for your Canvas site and for Canvas's document viewer. It uses the sign-in that your browser already has, and it writes only into the folder that you choose. The [privacy page](https://adamalshoomary.github.io/easel/privacy.html) lists what it reads.
- The `easel` command keeps a Canvas sign-in of its own in a browser profile, in `.easel` in your home folder. The browser encrypts it with a key in your system keychain. easel does not open your everyday profile for this.
- On Linux without a desktop keyring, the command keeps no sign-in. Use easel in your browser, or the bookmark.
- In a bookmark run, easel reads one setting of your everyday Chrome, the download folder, to find the marked feedback file that Chrome saves.
- In a bookmark run, or through Claude in Chrome, marked-up PDFs need third-party cookies for Canvas. Chrome allows them by default.
- After your yes, the installer adds one line to your shell settings file, or easel's folder to your Windows user setting. This is the only change easel makes outside its own files.
- In Claude Code, Codex or Antigravity CLI, the agent sees the folder paths and the summary of each run. The summary can show assessment names, new marks and your average on marked work.
- If Claude reads Canvas through the Claude in Chrome extension, Claude also sees the address of the Canvas document viewer, which carries a session token.
- To name a Canvas tool link, easel opens the link's Canvas page. It never opens the tool itself.

</details>

<details>
<summary>For agents</summary>

If a user asks you to install easel from this page, follow these steps.

Most students need only easel in their browser, with no Python and no terminal. Give the user this address, and ask whether that is enough: https://chromewebstore.google.com/detail/iaeenpkakfppecnkokmjdkapndnbeool. To start easel from an agent or a terminal too, go on:

1. Ask the user whether easel may add its folder to the command path, so that they can type `easel` in any terminal.
2. On macOS or Linux, run `curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | EASEL_PATH=yes sh`. Write `EASEL_PATH=no` if the user said no.
3. On Windows, in Git Bash (Claude Code), run `EASEL_PATH=yes powershell -NoProfile -Command "irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex"`. In PowerShell (Codex), run `$env:EASEL_PATH='yes'; irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex`. Write `no` in place of `yes` if the user said no.
4. If the installer says that Python is missing, tell the user the line that it prints. On Windows, ask the user whether the installer may install Python for them. If the user agrees, run the Windows command again with `EASEL_PYTHON=yes` set the same way as `EASEL_PATH`. Elsewhere, run the installer again when the user says that Python is installed.
5. Tell the user to open a new terminal and type `easel` with their unit codes, for example `easel IFB201 IFB220`. In Claude Code, they can open a new chat in their notes folder and type `/easel IFB201 IFB220`. In Codex, they type `$easel IFB201 IFB220`. In Antigravity CLI, they start `agy` in their home folder and type `/easel IFB201 IFB220`.

Do not run easel in the chat where you installed easel. In that chat, Claude Code's safety check can stop easel's browser step.

</details>

MIT licence. See [LICENSE](/easel/LICENSE).
