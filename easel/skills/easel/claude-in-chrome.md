# easel through Claude in Chrome

Follow this file only when `SKILL.md` sends you here. easel then reads Canvas through the user's own Chrome, with the Claude in Chrome tools. EASEL, the kit and the values have the meanings that `SKILL.md` gives them.

Tell the user in one sentence: "easel cannot use its own Chrome here, so this run reads Canvas through Claude in Chrome."

## Step 1: start easel

Run this command. Put each value in double quotes. Leave out any value that you do not have.

```bash
EASEL start <UNIT CODES> --canvas "<CANVAS URL>" --root "<NOTES FOLDER>" <FLAGS>
```

- If the output starts with `CANVAS_NEEDED`, `ROOT_NEEDED` or `WRONG_SITE`, act as `SKILL.md` step 2 says. Then run this command again.
- If the command fails with any other error, quote the error to the user and stop.
- One line starts with `RUN: `. Keep the text after `RUN: ` exactly. This text is the run id.
- The last line starts with `LOADER: `. Keep the text after `LOADER: ` exactly. This text is the loader.

## Step 2: open Canvas and run the loader

1. Load the browser tools with one ToolSearch call: `select:mcp__claude-in-chrome__tabs_context_mcp,mcp__claude-in-chrome__browser_batch,mcp__claude-in-chrome__javascript_tool,mcp__claude-in-chrome__navigate,mcp__claude-in-chrome__tabs_close_mcp,mcp__claude-in-chrome__list_connected_browsers`
2. If ToolSearch returns none of these tools, go to "If the browser tools are missing".
3. Call `tabs_context_mcp` with `createIfEmpty: true`. Use the tab that it returns.
4. If the call fails, call `list_connected_browsers`, then call `tabs_context_mcp` once more. If it fails again, go to "If Chrome is not connected".
5. Make one `browser_batch` call with two actions: `navigate` the tab to the CANVAS URL, then `javascript_tool` with `action: "javascript_exec"` and the loader as the text.
6. If Claude Code denies the call, go to "If Claude Code stops the browser step".

The loader returns one of these results:

- `PERMISSION_GRANTED` or `PERMISSION_UNKNOWN`: go to step 3.
- `PERMISSION_PROMPT`: tell the user: "Chrome is showing a small box under the address bar: Canvas wants to access other apps and services on this device. Click **Allow**." Then go to step 3.
- `PERMISSION_DENIED`: go to "If Chrome blocks the connection".
- `WRONG_PAGE`: the tab is not on Canvas. Go to "If Canvas asks the user to sign in".

## Step 3: wait for easel

Run this command with a Bash timeout of 600000. Put the run id from step 1 in place of `<RUN ID>`. This command is the wait command.

```bash
EASEL wait --run "<RUN ID>"
```

The first word of the output tells you what to do:

- `easel`: the run is finished. Close the tab with `tabs_close_mcp`. Then report as `SKILL.md` step 3 says.
- `VIEWER`: the tab is moving to Canvas's document viewer. Copy every line after `VIEWER_JS:` into one `javascript_tool` call on the tab. If Claude Code denies the call, go to "If Claude Code stops the browser step". If the result starts with `NOT_READY`, wait 3 seconds and call it again, up to five times. Then run the wait command again. If the output also says that the browser asks where to save downloads, tell the user to click **Save** in that dialog.
- `LOGIN`: go to "If Canvas asks the user to sign in".
- `NOT_CONNECTED`: go to "If Chrome blocks the connection".
- `STILL_RUNNING`: run the wait command again.
- `NO_RUN`: compare the run id in the wait command with the `RUN:` line from step 1. Correct the run id, then run the wait command again.

## If the browser tools are missing

The Claude in Chrome extension is not enabled in this session.

1. Tell the user: "easel reads Canvas through your Chrome. Type `/chrome`, choose **Enabled by default**, then tell me."
2. If the user does not have the extension, give them this link: https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn
3. The extension works in Chrome, Edge, Brave, Arc, Vivaldi and Opera. It needs a Claude Pro, Max, Team or Enterprise plan.
4. When the user says that it is done, run the ToolSearch call again. If the tools appear, go back to step 2, item 3.
5. If the tools still do not appear, tell the user to start a new chat and run easel again. easel stops waiting by itself after 30 minutes.

## If Chrome is not connected

1. Claude Code can show its own box called "Claude wants to use your browser". If it appears, tell the user to choose **Install extension** and follow its steps.
2. Otherwise, open the extension page for the user. On macOS run `open "https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn"`. On Windows run `start "" "https://chromewebstore.google.com/detail/claude/fcoeoabgfenejglbffodgkkbkcdhcgfn"`. On Linux run `xdg-open` with the same link.
3. Tell the user: "Click **Add to Chrome**, then open the extension and sign in with your Claude account. If it is already installed, open Chrome."
4. Every 30 seconds, call `tabs_context_mcp` with `createIfEmpty: true`, up to 10 times. When it works, go back to step 2, item 5.
5. If it still fails, tell the user: "Type `/chrome` and choose **Reconnect extension**. If that fails, restart Chrome." Wait for the user, then try once more.

## If Canvas asks the user to sign in

1. Tell the user: "Sign in to Canvas in the Chrome tab that I opened. I will carry on when you are in."
2. Never type a password, a code or any account detail for the user.
3. Every 15 seconds, run `javascript_tool` on the tab with this text: `location.origin`. Do this up to 40 times.
4. When the result equals the CANVAS URL, run the loader again with `javascript_tool`. Then go to step 3.

## If Claude Code stops the browser step

Claude Code's safety check can deny the loader or the viewer script. The denial can name a rule, such as "Browser JS Exfil".

1. Do not run the script again. Do not try another way to reach Canvas.
2. Close the tab with `tabs_close_mcp`.
3. Tell the user: "Claude Code's safety check stopped the browser step. Open a new chat in your notes folder. Run the same /easel command in the new chat."
4. Stop. easel stops waiting by itself after 30 minutes.

## If Chrome blocks the connection

1. Tell the user: "Chrome is stopping Canvas from reaching easel on this computer. Click the icon to the left of the Canvas address, open **Site settings**, and set **Apps on device** (or **Local network access**) to **Allow**. Then tell me."
2. When the user says that it is done, `navigate` the tab to the CANVAS URL again.
3. Run the loader again with `javascript_tool`. Then go to step 3.

## Rules

- Do not use any browser other than the one that the Claude in Chrome tools control.
- The rules in `SKILL.md` apply here too.
