# Onboarding handoff

Status as of 2026-12-09, on branch `feature/jarvis-onboarding`:

- The redesign and the Linux Lab are committed (latest: `a9eb11e`, "Add the Linux Lab").
- The **Linux Lab refinements** (fourth pass, below) are in the working tree and
  **not committed**. Nothing is pushed or deployed.
- **Paused safely.** No background processes are running: the throwaway test
  server (port 8765) was stopped, no lab sandboxes or headless Chrome remain,
  and its temporary state (`/tmp/jarvis-lab-e2e`) was deleted.

The full guide is [ONBOARDING.md](ONBOARDING.md).

## Linux Lab refinements (fourth pass, 2026-12-09) — not committed

### Finished

- **The shown folder matches the shell.** Before each prompt, bash sends its
  `$PWD` to the page (OSC 7, in `BASHRC` in `linux_lab.py`). The terminal header
  shows "in /home/learner/…", exactly as `pwd` prints it. Before, the header
  always said the project folder, even though the shell starts at home.
  Wrong-folder feedback names the folder the way the prompt does
  (`…/Masks/latest/raw_masks`, not `…/Masks/runs/<id>/raw_masks`). It does
  this only when the reported folder is the same device and inode as the real
  one (`shown_folder()`). Grading still uses the real `/proc` folder.
- **Examples work from wherever the learner is.** Each example either starts
  with an absolute `cd` ("works from any folder") or names a `start` folder.
  For the start folder, the caption compares it live with the terminal's folder
  ("✓ you are there", or "you are in X. To go there first: cd …").
  `report_summary.py` now finds `Masks/latest` from its own location, so
  `python3 labs/report_summary.py` works from the project folder too (before,
  it failed anywhere except `labs/`).
- **Each new command is explained on first use.** There's a "New in this
  activity" list (`commands` in `onboarding_missions.py`). Goals that only
  listed command syntax now say why the command is useful. `validate_catalog()`
  fails if an example runs a program that isn't explained in that activity or an
  earlier one, if a term is explained twice, or if an example needs a folder it
  doesn't name.
- **Laptop layout.** Lab activities use the full width:
  - The example and new commands sit in a column beside the terminal. That
    column scrolls within the terminal's height.
  - The answers go in one row under the terminal, and the result appears beside
    the Check button.
  - The terminal is 144–320 px tall (about 8–18 rows). `sizeTerminal()` picks a
    height step (`data-height`, defined in the SCSS; no inline styles) so the
    Check row ends on screen.
  - On short screens (≤ 820 px tall), the topbar, terminal header and spacing are
    tighter. Below 1000 px wide everything stacks and the page scrolls.
- **Previous / Next and clearer progress.**
  - Every activity has ← Previous / Next →. In the Linux Lab they go through
    the labs in order; elsewhere they follow the mission map.
  - A locked target is disabled, and its label says which mission unlocks it.
  - Lab activities say "Linux Lab 1 of 6 · Navigate · activity 1 of 3" and
    "Counts toward Mission 2 of 8, …: 0 of 6 activities done". Their dots show
    only that lab's activities.
  - The map adds "Linux Lab: X of 16 lab activities done (Labs 1–2 = Mission 2,
    Labs 3–6 = Mission 7)". Lab cards say "Part of Mission N".
- Files: `backend/linux_lab.py`, `linux_lab_workspace.py`, `onboarding.py`,
  `onboarding_missions.py`, `frontend/onboarding.html` (asset version
  `20261209-linux-lab-3`, lab progress line), `onboarding.js`,
  `scss/jarvis-onboarding.scss`, compiled `onboarding.css`, and
  `tests/test_linux_lab.py` (5 new tests).

### Checks performed (after the last edit unless noted)

| Check | Result |
| --- | --- |
| Jarvis-Web tests | 143 OK, real sandboxes included. New tests: the example-command validator, start folders and command lists reach the page, every example run line by line in a real sandbox from an unrelated folder (or its start folder), OSC 7 and link-path feedback (a forged `~/.lab/cwd` is ignored), and the script running from three folders. |
| Sass compile, `node --check onboarding.js` | OK |
| Headless Chrome walkthrough at 1366×657 (**before** the last change, which swapped inline heights for `data-height` steps) | A beginner flow through the real UI and terminal: Labs 1–2, then navigate to `app.js` (wrong folder → "Your terminal is in /home/learner/Jarvis/Jarvis-Web. app.js isn’t in this folder."), `less` with "press q" feedback, inspect `changes.json` (miscount → the new_object hint, other field marked right), fix the Python syntax error in nano (Check names "SyntaxError: expected ':' (line 16)"), "Remove the DEBUG line", add the loop, pass on hidden reports. The header matched `pwd` at every step. |
| Layout sweep, all 16 lab activities (also **before** the `data-height` change) | Instruction to Check on screen without scrolling: 1440×789: 16/16 except "Three ways to ask Jarvis". 1366×657: 15/16. 1536×730: 15/16. 1280×609: 11/16 (the rest 10–30 px short). "Three ways to ask Jarvis" (five questions) needs about 115 px of scrolling at every size, but its instruction and Check always fit on screen together. |

### Remaining

1. **Re-run the browser walkthrough and layout sweep** on the current code. The
   `data-height` change came after them. Scripts:
   `C:\Users\shriy\AppData\Local\Temp\claude\s\015271860266\scratchpad\e2e\`
   (`phase1.mjs`, `unlock.py`, `phase2.mjs`, `layout.mjs`, driving Chrome over
   CDP against a server on 127.0.0.1:8765). They live in a temp folder that a
   reboot may clear.
2. **OCS Sass guide audit: requested, not started.** It needs the *original*
   OCS Sass guide, which wasn't available in this session. Re-attach it before
   the audit. Until then, don't claim full OCS compliance. Known items to check:
   the new `px` sizes (`$jo-terminal-min`, `$jo-terminal-chrome`, the 16 px step,
   compact chip and padding values), the `.topbar` rule nested under
   `.jarvis-onboarding` for short screens, the xterm theme colors hard-coded in
   `onboarding.js` (`#060d15`, `#e3f5fc`, `#6ee6ff`, `#1d4a5c`), and the
   `$warn` use for "you are in X".
3. Small follow-ups seen in screenshots:
   - On a short terminal, `cat changes.json` scrolls its first lines out of view.
     The learner has to scroll back or use `grep`/`less`.
   - In multi-field lab answers, a single wrong field's message shows twice
     (under the field and beside Check). This predates the refinements.
   - The welcome banner wraps in the narrower terminal.
4. Update `ONBOARDING.md` (Linux Lab section) for start folders, the command
   lists, the pager, the progress labels, and the OSC 7 folder display.
5. Review, then commit when approved. Not committed or pushed, as requested.
   Leave out the `bin/*` and `src/*` mode-only changes (executable bits already
   on disk; WSL git shows them, Windows git doesn't).

## What the redesign changed

- **Access.** The website no longer has its own sign-in. The admin-managed
  NetBird PIN stays the only password, and Jarvis-Web never sees it. Learner
  IDs, personal passwords, and the class code were removed. Progress is now an
  anonymous per-browser record (`jarvis_training` cookie, with only its hash
  stored).
- **Journey.** The landing view is a mission map of six connected checkpoints
  (completed, current, locked), with overall progress and a Continue action.
  Missions contain 15 small hands-on activities:
  - a dashboard preview
  - a simulated music console and player
  - sample captures with the overlay switch, clickable objects, and a keyboard object list
  - before/after comparisons
  - the changes-only filter
  - a final combined mission that ends with **Enter Jarvis**
- **Text.** Each activity has a title, a goal sentence, one instruction, and
  short feedback. Hints are optional.
- **Styles.** `scss/jarvis-onboarding.scss` is written as an OCS
  `_sass/open-coding/` file (it starts with `@import "materials/main.scss";`),
  with a small `materials/` stand-in for Jarvis-Web.

Files:

- Rewritten: `Jarvis-Web/backend/onboarding.py`, `onboarding_store.py`,
  `onboarding_missions.py`, `onboarding_admin.py`,
  `Jarvis-Web/frontend/onboarding.html`, `onboarding.js`,
  `Jarvis-Web/tests/test_onboarding.py`, and both docs.
- Edited: `onboarding_fixtures.py` (one more capture; summaries match the
  dashboard), `onboarding_commands.py` (shorter feedback, `simulated` flag),
  `index.html` (logout removed), `app.js` (checks `/api/onboarding/status`),
  `style.css` (back to its pre-onboarding state), the test helpers,
  `.gitignore`, and `tools/check_repository.py`.
- Deleted: `login.html`, `login.js`, and `scss/_jarvis-onboarding.scss` (renamed
  to `scss/jarvis-onboarding.scss`).
- New: `scss/materials/_main.scss`.

Old state files (format version 1) are rejected. Move them aside before starting.

### Matched to the real website (second pass, 2026-12-08)

I checked the training against `index.html`, `app.js`, `server.py`,
`jarvis-capture.timer`, `object_monitor.py`, and the voice router, and fixed
these mismatches:

- **Graph:** selecting a people-graph bar now opens its matching photo in Photo
  view, with the dashboard's readout, as `openObservationCapture()` does.
  Unanalyzed photos leave a blank slot. The preview's bars and archive now come
  from the same sample day.
- **Labels:** the view switch says **Photo**, not "Original". Frame labels, the
  count line, card summaries, change lines, Object inspector messages, scores,
  Clear selection ×, and the miss message now use the dashboard's wording.
- **Archive behavior:**
  - Daily captures lists the newest first and opens on the latest capture.
  - Turning the filter on selects the first capture still shown.
  - Switching views clears the selected object.
  - ← / → navigation was added.
- **Highlight:** a selected object is drawn like the real highlight, with the
  photo dimmed and only that object outlined.
- **Sample events:** they now follow the monitor's rules. Before, chair_2
  "returned" after a single miss, a count of "1 -> 3" followed a picture with
  nobody in it, and phones vanished without being reported missing.
- **Comparisons:** they use the same Photo / Detection overlay switch instead of
  a training-only checkbox.
- **Schedule:** hints give the real schedule (every 10 minutes, 8:10 AM–3:40 PM,
  school days).

Confirmed unchanged: the music command matcher and the image voice commands
(latest image or latest masked image only).

### Linux Lab (third pass, 2026-12-08)

- **Tab and missions.** A **Linux Lab** tab sits next to Missions. Labs 1–2 are
  mission 2 (after Explore Jarvis). Labs 3–6 are mission 7 (before the final
  challenge). The map now has eight checkpoints. Lab activities stay open for
  review after completion.
- **Real shell.** Each training cookie gets its own workspace and a bubblewrap
  shell in a limited systemd scope: no network, practice copy only, files,
  history, and folder kept, normal errors, nano, less, python3, and Reset workspace.
  If the server can't run it, the tab says so; there is no simulator.
- **Workspace.** Real copies of the current Jarvis files (current paths only; the
  old `object_monitor/object_monitor/object_monitor.py` and `~/Jarvis-Web` are
  not taught), four labeled sample capture runs, a training watcher that only
  sleeps, and a training music adapter with a visible player. Nothing reaches the
  classroom camera, speakers, Spotify, or real captures.
- **Project root** comes from `JARVIS_WEB_LAB_PROJECT` (for example
  `/home/toby/Jarvis`). The default `/home/learner/Jarvis` assumes no account name.
- **Checks.** Folder and foreground-program checks read the sandbox; answers are
  computed from the workspace files; the Python lab is graded by running the
  learner's script on hidden reports.
- New files: `backend/linux_lab.py`, `backend/linux_lab_workspace.py`,
  `frontend/vendor/xterm/` (xterm.js 5.5.0, addon-fit 0.10.0, MIT, integrity
  values in its README), and `tests/test_linux_lab.py`. Edited:
  `onboarding.py`, `onboarding_missions.py`, `onboarding_admin.py` (delete also
  removes the workspace), `onboarding.html`, `onboarding.js`, the SCSS and
  compiled CSS, `test_onboarding.py`, `.gitignore`, `tools/check_repository.py`,
  and both docs.

Bugs found and fixed in browser runs of the lab:

- **Shells were killed at random** (exit status -9) about a minute after they
  started. bubblewrap's `--die-with-parent` ends a sandbox when the *thread* that
  started it ends, and the website's request worker threads are retired when
  idle. All sandboxes now start from one long-lived thread. A test reproduces
  the kill without the fix and passes with it.
- Esc, then Tab (to leave the terminal) sent Esc to bash, so the first key typed
  back in the terminal was swallowed (Esc+key is a Meta shortcut). The Esc is now
  held until the next key, and dropped before Tab.
- A terminal moved to another activity showed the top of its history instead of
  the latest lines.
- The foreground-program check could report "a program" while a command was
  just finishing. It now retries briefly and names a process group by any live member.
- Closed browser tabs held a terminal slot for 20 minutes. When every slot is
  taken, a shell no browser has shown for 2 minutes now gives its place to the
  new learner; its files are kept.
- Shell ends, refused requests, and input failures are now logged (logger `jarvis.linux_lab`).

## Checks performed (2026-12-08, third pass, before the refinements)

| Check | Result |
| --- | --- |
| Jarvis-Web tests (`cd Jarvis-Web && ../.venv-test/bin/python -m unittest discover -s tests`) | 138 tests OK, including the 24 in `test_linux_lab.py` with real sandboxes (bubblewrap available) |
| `test_linux_lab.py` repeated | 3 of 3 runs OK |
| Regression test for random shell kills | Fails with the fix bypassed (shell killed, -9), passes with it |
| `tools/run_checks.py` | All isolated regression checks passed (4 skipped, as before) |
| `tools/check_repository.py` | 160 source files, 17 exclusions, 0 issues |
| Sass compile and `node --check onboarding.js` | OK |
| Headless Edge, Linux Lab through the UI | Every lab activity done by typing into the real terminal: wrong folder and wrong answers get specific feedback, Check while `less` is open says to press q, nano edit and save, the Python check on hidden reports, the watcher PID from `pgrep`, the training player playing then paused, folder and history kept across a reload, two-click reset, Esc then Tab leaves the terminal, hash navigation between the tab and activities, no overflow at 390 px, no page errors. Passed in 11 consecutive runs after the thread fix (the last 3, and the journey run, on the final code), with no shell kills logged. Before that fix, runs failed about half the time. |
| Headless Edge, full journey | All eight missions in order (lab missions solved through the real shell API), lab missions block Control music and the final challenge until done, unlock and Enter Jarvis, a second browser locked, phone-width overflow on every activity including lab ones, no page errors besides the existing `/favicon.ico` 404 |

The earlier checks (second pass) are below for reference.

### Earlier checks (second pass)

| Check | Result |
| --- | --- |
| Jarvis-Web tests (`cd Jarvis-Web && ../.venv-test/bin/python -m unittest discover -s tests`) | 114 tests OK, including the "compiled CSS is current" check and `RealJarvisTests` (labels, timer, monitor replay, highlight, image commands) |
| `tools/run_checks.py` | All isolated regression checks passed (4 MPV checks skipped, as before) |
| `tools/check_repository.py` | 152 source files, 17 exclusions, 0 issues |
| Real-router parity (`test_onboarding_commands.py`) | Training matcher agrees with `route()` |
| Headless Edge walkthrough (1366 px and 390 px) | A graph bar opens its matching photo; newest-first list opening on the latest capture; Photo and ORIGINAL FRAME / INSPECTING labels; Clear selection; ← / → navigation; dashboard count wording. Also: untrained browser redirected to training; locked checkpoints refused; full journey done through the UI with specific feedback on wrong answers; object chosen by clicking and by keyboard; filter shows "hidden, not deleted"; "not analyzed" kept distinct from "no changes"; unlock, then Enter Jarvis opens the dashboard; a second browser stays locked; visible keyboard focus; focus moves to each activity heading; feedback announced (`role=status`); no horizontal overflow on the map or any activity at 390 px. The only console error is the dashboard's existing `/favicon.ico` 404. |
| OCS compile | `jarvis-onboarding.scss` compiles unchanged inside a copy of `pages` origin/main `_sass` (`5b811b01b`), using the real materials and variables. All 178 rules are scoped, and the `pages` working tree is untouched. |

Bugs found and fixed during the browser runs:
- A fast second sandbox action was dropped; actions are now queued.
- Activities without a question showed empty feedback.
- The page layout was squeezed by the dashboard's `main` grid.
- The mobile map connector was drawn over the checkpoint numbers.

## Not verified / pending

- Full Jekyll build of OCS, Ruby Sass, and a port of the markup into `pages`.
- Behavior behind the real NetBird proxy and inside the OCS iframe. Everything
  above ran locally, without the proxy.
- Screen-reader testing with real assistive technology, and real-device mobile
  testing (only an emulated viewport was used).
- Website tests in CI.
- **The Linux Lab on the classroom server.** It ran only on this WSL2 machine
  (Ubuntu 26.04, bubblewrap 0.11.1). Not checked there: that bubblewrap is
  installed, that unprivileged user namespaces are allowed (Ubuntu's AppArmor
  restriction), and that the website runs with a systemd user session (user
  service or lingering). No system policy was changed.
- The lab through the NetBird proxy (long-lived streaming responses through the
  proxy and the OCS iframe).
- More learners at once than the 8-shell default.

## Decisions still needed

1. Is per-browser progress acceptable for the class, or should a verified OCS
   identity be passed to Jarvis-Web later?
2. Should staff get an exemption? There is none now.
3. Should NetBird peers keep direct access to port 8000, bypassing the PIN?
   This is unchanged existing policy.
4. Should the website tests be added to CI?
5. The lab missions are required. If the lab can't run on a server (or
   `JARVIS_WEB_LAB=0`), nobody can finish training there. Is that acceptable, or
   should there be a fallback? None was added.
6. How many shells should run at once for the class (`JARVIS_WEB_LAB_MAX_SESSIONS`)?

## Next steps

1. Review the working-tree diff: `git -C ~/nighthawk/Jarvis diff` and `git status`.
2. Try it: follow "Local setup" in `ONBOARDING.md`, then open <http://127.0.0.1:8000/>.
3. Once it is approved, stage explicit paths and commit on `feature/jarvis-onboarding`.
   Leave the unrelated `bin/*` and `src/*` mode-only changes out.
4. Before deploying:
   - set `JARVIS_WEB_COOKIE_SECURE=1` and `JARVIS_WEB_SERVICE_TOKEN` on the web
     server, and `JARVIS_ROOM_API_TOKEN` on the assistant
   - install `bubblewrap`, run the website with a systemd user session, and set
     `JARVIS_WEB_LAB_PROJECT` (for example `/home/toby/Jarvis`)
   - move the old state file aside
   - restart the web server and the assistant
   - check training through the proxy URL, including a lab activity, and ask a
     spoken room question
