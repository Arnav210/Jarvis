# Website onboarding

Before the Jarvis dashboard opens, each browser completes a short hands-on
training journey: eight missions shown as a map of connected checkpoints. Most
activities are small tasks done with sample data (a dashboard preview, a
simulated music console, sample captures), followed by brief feedback. Two
missions are the **Linux Lab**: a real, isolated Linux shell per learner, in a
practice copy of the Jarvis project (see [Linux Lab](#linux-lab)). The server
checks each activity and decides when the dashboard unlocks.

```
OCS /jarvis/ page ─iframe─▶ NetBird proxy (admin PIN) ─▶ Jarvis-Web
                                                         ├─ /onboarding  mission map, Linux Lab tab, activities
                                                         └─ /            dashboard, once training is complete
```

## How it fits the existing pages

- **Password screen.** The PIN that protects
  `https://jarvis.proxy.opencodingsociety.com/` is NetBird's reverse-proxy
  authentication. Administrators manage it in NetBird. Jarvis-Web never sees,
  stores, or checks it, and training does not replace it.
- **OCS page.** The OCS `/jarvis/` page embeds the proxy URL in an iframe. That
  page is currently only on unmerged `pages` branches (`jarvis-inline-dashboard`,
  `jarvis-full-viewport`, `jarvis-cs-pathway`). Nothing in `pages` was changed
  for onboarding. Inside the iframe, the learner reaches the PIN screen, then
  training, then the dashboard.
- **Identity.** No verified OCS identity reaches FastAPI through the proxy,
  so training progress is stored **per browser** (see
  [Progress and its limits](#progress-and-its-limits)). Learners do not sign up
  and have no separate password.
- **Reused from the dashboard.** The activities copy the dashboard's labels and
  behavior (see [Matching the real website](#matching-the-real-website)), and
  commands are checked against a copy of the real voice router.

## Architecture

| Part | File | Role |
| --- | --- | --- |
| Access gate | `Jarvis-Web/backend/onboarding.py` (`AccessGate`, `access_level`) | ASGI middleware installed by `server.py`. Default deny: every path is public, training, or unlocked, so new routes are protected automatically. |
| API | `Jarvis-Web/backend/onboarding.py` (`router`) | Mission catalog, hints, attempts, the sample-archive sandbox, sample images, and the development reset. |
| Mission catalog | `Jarvis-Web/backend/onboarding_missions.py` | Missions and activities, including private answer keys and feedback. |
| Command checks | `Jarvis-Web/backend/onboarding_commands.py` | Deterministic matcher that mirrors the real router. It handles text only and never executes anything. |
| Sample captures | `Jarvis-Web/backend/onboarding_fixtures.py` | Drawn SVG scenes, detections, and change events, each labeled `TRAINING SAMPLE · NOT A REAL CAPTURE`. |
| Progress store | `Jarvis-Web/backend/onboarding_store.py` | Per-browser records in a private JSON state file. |
| Linux Lab | `Jarvis-Web/backend/linux_lab.py` | Sandboxed shells (bubblewrap inside a limited systemd scope), the terminal API, and the checks for lab activities. |
| Lab workspace | `Jarvis-Web/backend/linux_lab_workspace.py` | Builds each learner's practice copy: real Jarvis source files, sample capture runs, a training watcher, and a training music adapter. |
| Admin tool | `Jarvis-Web/backend/onboarding_admin.py` | Lists, resets, or deletes training records. Delete also removes the learner's lab workspace. |
| Page | `Jarvis-Web/frontend/onboarding.html`, `onboarding.js` | Mission map, Linux Lab tab, and activities. No inline scripts or styles; the DOM is built with `textContent`. |
| Terminal display | `Jarvis-Web/frontend/vendor/xterm/` | xterm.js 5.5.0 and addon-fit 0.10.0, vendored (MIT). Integrity values are in its `README.md`. |
| Styles | `Jarvis-Web/frontend/scss/` → `Jarvis-Web/frontend/onboarding.css` | OCS-style component scoped under `.jarvis-onboarding`. |

Only the server decides whether an activity is complete, based on the catalog
and the actions it has recorded. The browser sends answers, typed commands, and
sandbox actions such as opening a capture, switching views, selecting an object,
or toggling the filter. It never sends a completion flag. Answer keys
(`answers`, `feedback`, `steps`, `expect`, `accept`, and unrevealed `hints`) are
never sent to the browser, and browser storage is not used.

### Access levels

| Level | Paths | Before training is complete |
| --- | --- | --- |
| public | `/static/*`, except `.html` files | allowed |
| training | `/onboarding`, `/api/onboarding/*` | allowed |
| unlocked | everything else: `/`, `/static/*.html`, `/api/*`, `/runs/*`, `/docs` | JSON paths get `403 {"detail": "Finish Jarvis training to unlock this.", "onboarding": "/onboarding"}`; pages get `303 → /onboarding` |

- Paths are normalized before matching, so `/static/./index.html` is still
  protected. `OPTIONS` preflights pass through.
- State-changing requests from another site are refused. The gate checks
  `Sec-Fetch-Site` when the browser sends it. Otherwise it compares `Origin`
  with `Host` or `X-Forwarded-Host`, because the NetBird proxy may rewrite `Host`.
- The dashboard checks `/api/onboarding/status` once a minute and returns to
  training if the record no longer qualifies. This happens, for example, after
  a reset or when a new required activity is added.

### Service-to-service exception

`src/jarvis/assistant/room_info.py` reads `/api/occupancy` and
`/api/capture-status` to answer spoken room questions. Those two read-only `GET`
endpoints, and nothing else, also accept the header `X-Jarvis-Service-Token`
when it matches `JARVIS_WEB_SERVICE_TOKEN` (at least 24 characters). The
assistant sends that header when `JARVIS_ROOM_API_TOKEN` is set. If either side
is missing the token, room questions get Jarvis's existing "cannot confirm"
answer.

## Progress and its limits

- On the first visit, `/onboarding` sets the cookie `jarvis_training`: 32 random
  bytes, `HttpOnly`, `SameSite=Lax`, `Secure` when configured, kept for 400 days.
  The server stores only a SHA-256 digest of the cookie value, and it writes a
  record only after the learner's first action.
- A record holds completed activities, revealed hints, attempt counts, the
  command step and player state, the sandbox state for each mission, and the
  unlock time. Writes are atomic, and the file mode is `0600`.
- Progress survives refreshes and server restarts. Records unused for
  `JARVIS_WEB_TRAINING_DAYS` (default 180) are removed.
- Unlocking is recalculated on every request: every activity in every mission
  must be complete.

**Limitations.** These follow from having no verified identity:

- Progress belongs to a browser, not a person. Clearing cookies, using a
  private window, or switching device or browser starts over.
- Two people using the same browser profile share one record.
- Nothing stops someone from completing training on a browser that someone else
  then uses. The gate ensures that training was completed in that browser, not
  who completed it.
- The state file assumes a single server process (the existing `uvicorn`
  command), so run only one worker.
- If a verified OCS identity is ever passed to Jarvis-Web, for example as a
  header set by the proxy, records can be keyed to it instead. The store's
  `record_id()` is the only function that would change.

### Reset

```bash
python3 Jarvis-Web/backend/onboarding_admin.py list                 # record id prefix, activities done, last seen
python3 Jarvis-Web/backend/onboarding_admin.py reset  <record-id>   # clear progress, keep the record
python3 Jarvis-Web/backend/onboarding_admin.py delete <record-id>   # remove the record
```

- Record ids are the 12-character prefix shown in the page footer. Six
  characters are enough if they are unique.
- Add `--state /path/to/onboarding.json` if the server uses `JARVIS_WEB_STATE_DIR`.
- With `JARVIS_WEB_DEV_RESET=1`, the page footer shows "Reset training
  (development)", which clears only the current browser's record.

## Local setup

```bash
cd "$HOME/nighthawk/Jarvis"          # or your checkout
python3 -m venv .venv-test
.venv-test/bin/python -m pip install fastapi uvicorn httpx pillow numpy opencv-python-headless
mkdir -p /tmp/jarvis-onboarding-local
cd Jarvis-Web/backend
JARVIS_WEB_STATE_DIR=/tmp/jarvis-onboarding-local JARVIS_WEB_DEV_RESET=1 \
  ../../.venv-test/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/>. Locally there is no PIN (NetBird is not in the
path), so the page goes straight to the mission map. Training needs no camera,
microphone, speaker, Spotify, SAM3, or saved captures.

The Linux Lab also needs `bubblewrap` (`sudo apt install bubblewrap`) and a
systemd user session for the account running the website (see
[Server requirements](#server-requirements)). Without them, the Lab tab says
the lab can't run on this server, and the lab missions can't be completed.

State files from the earlier sign-in version (format version 1) are rejected
at startup. Move the old `onboarding.json` aside, and every browser will start
training again.

## Environment variables

| Variable | Required | Example (safe placeholder) | Meaning |
| --- | --- | --- | --- |
| `JARVIS_WEB_STATE_DIR` | no | `/home/jarvis/.local/state/jarvis/web` | Folder for `onboarding.json`. Defaults to `$XDG_STATE_HOME/jarvis/web`, otherwise `~/.local/state/jarvis/web`. Keep it outside the checkout. |
| `JARVIS_WEB_TRAINING_DAYS` | no | `180` | Days an unused record is kept. |
| `JARVIS_WEB_COOKIE_SECURE` | when served over HTTPS | `1` | Adds `Secure` to the training cookie. |
| `JARVIS_WEB_SERVICE_TOKEN` | for spoken room answers | 32+ random characters | Read-only token for the two room endpoints. |
| `JARVIS_ROOM_API_TOKEN` | on the assistant | same value as above | Sent by `room_info.py`. |
| `JARVIS_WEB_DEV_RESET` | development only | `1` | Enables the self-reset link and `POST /api/onboarding/reset`. |
| `JARVIS_WEB_LAB_PROJECT` | no | `/home/toby/Jarvis` | Where the practice project appears inside the lab shell, and the paths the lessons show. Must look like `/home/<user>/<folder>`; the shell's user and home follow from it. Default `/home/learner/Jarvis`, so no learner is assumed to have a particular account name. |
| `JARVIS_WEB_LAB_DIR` | no | `/home/jarvis/.local/state/jarvis/web/linux-lab` | Workspaces and templates. Defaults to `linux-lab/` next to `onboarding.json`. Keep it outside the checkout. |
| `JARVIS_WEB_LAB_MAX_SESSIONS` | no | `8` | Shells running at once (default 8). |
| `JARVIS_WEB_LAB` | no | `0` | `0` turns the lab off. **The lab missions are required, so with the lab off nobody can finish training** (see [Linux Lab](#linux-lab)). |

- The earlier `JARVIS_WEB_ENROLLMENT_CODE` and `JARVIS_WEB_SESSION_HOURS` are no
  longer used.
- Generate the token with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`
  and keep it in a private systemd drop-in, never in the repository.
- No password is in the source. The NetBird PIN stays in NetBird.

## Missions and completion rules

Each activity shows a title, a one-sentence goal, one instruction, the activity
itself, and short feedback. Hints are optional and revealed one at a time.

| # | Mission | Activities (kind) | What the learner does |
| --- | --- | --- | --- |
| 1 | Explore Jarvis | `explore.live`, `explore.saved` (pick) | In a dashboard preview, choose where to see the room right now (the Live view control). Then select the 10:30 bar on the people graph, which reads out the count and opens its matching photo, as on the dashboard. |
| 2 | Linux Lab: find your way | `linux-basics.*` (shell): `root`, `frontend`, `relative`, `find`, `grep`, `less` | Labs 1–2 in the terminal: `pwd`, `ls`, `cd`, relative and absolute paths, `find` (skipping `backups/`), `grep -nE`, and `less`. See [Linux Lab](#linux-lab). |
| 3 | Control music | `music.play`, `music.stop` (command) | Type a request for a sample song in a simulated console. Then play a different song and pause it. A player panel shows the simulated state. |
| 4 | Inspect an image | `images.overlay`, `images.select` (archive) | The day opens on the latest capture. Open the 8:20 capture and switch to Detection overlay. In the 8:30 capture, select "the phone below the window" by clicking the image or using the Object inspector list. |
| 5 | Understand object changes | `changes.new`, `changes.hidden`, `changes.returned` (compare) | Compare before/after captures, using the same Photo / Detection overlay switch: a new object, a laptop hidden behind a person (not gone), and a laptop back in place. The changes Jarvis recorded appear after a correct answer. |
| 6 | Find useful evidence | `evidence.filter`, `evidence.returned`, `evidence.unknown` (archive) | Turn on "Captures with changes only" and read the dashboard's "N of M captures on this day shown" line. A training note adds that the rest are hidden, not deleted. Use the filter to find the returned object, then turn it off to find a capture with no change analysis, which means unknown, not unchanged. |
| 7 | Linux Lab: investigate and run | `linux-practice.*` (shell): `open`, `report`, `previous`, `fix`, `messages`, `pipeline`, `processes`, `empty`, `kinds`, `music` | Labs 3–6: a capture run folder and its JSON, editing and running a Python script with nano, the capture pipeline and its processes, and running Jarvis from the terminal. |
| 8 | Final challenge | `final.music`, `final.inspect`, `final.explain` | Combined tasks with less guidance: play and stop a song, find and select the chair in the right capture, and explain what happened. Ends with **Enter Jarvis**. |

- Missions unlock in order. Locked missions return `409`, and completed missions
  stay open for review.
- An activity completes only when the server's check passes. Opening an
  activity, or reading a hint, never completes it. Retries are unlimited.
- Wrong answers get specific feedback. For example, "Phone 1 is on the right
  desk, left of the monitor. Try another." or "Turn on “Captures with changes
  only” first." Feedback is never a score.
- **pick:** the chosen element must be in the activity's `accept` list. Feedback
  for wrong choices is keyed by element.
- **command:** each typed command is checked against the current step (intent
  and arguments). Stopping before anything plays is refused.
- **archive:** the server tracks the sandbox state and checks the required
  capture, view, selection, and filter, plus any question. Activities with no
  question complete when the required state is reached.
- **compare:** the answer is checked against the key. The recorded events are
  shown only after a correct answer.
- **shell:** the server inspects the learner's own sandbox: the shell's current
  folder and foreground program, files in the workspace, the training player's
  log, or the program's behavior on hidden reports. Typed answers are compared
  with values read from the workspace files. See [Lab checks](#lab-checks).

### Supported training commands

These were verified against `route()` in
`src/jarvis/assistant/jarvis_assistant.py` and against `search_track()` and
`control()` in `src/jarvis/music/jarvis_spotify.py`.
`Jarvis-Web/tests/test_onboarding_commands.py` runs the real router with every
side effect stubbed and checks that the training matcher gives the same result.

| Intent | Accepted (after lowercasing, removing punctuation, and collapsing spaces) |
| --- | --- |
| Play a song | `play <song>`, `play the song <song>`, `play song <song>`, `play track <song>`, an optional `by <artist>`, an optional trailing `on spotify`, and any leading words such as "hey jarvis" or "please" |
| Stop | `stop` or `pause`, an optional `the`, then `music`, `song`, or `spotify` |

Each common mistake gets its own feedback:

- Words after the song name become part of the Spotify search.
- `next`, `skip`, `previous`, `last`, or `go back` anywhere in a command makes it a skip.
- `play music` resumes music instead of picking a song.
- `jarvis stop` cancels Jarvis's reply.
- `pause jarvis` pauses Jarvis itself.
- `stop listening` ends the conversation.
- `stop` on its own goes to the local AI.

The sample songs are fictional and avoid trigger words.

Opening a specific saved capture is **not** a voice command. The router
supports only "open the latest image" and "open the latest masked image", which
open the newest capture on the Jarvis computer's screen. Mission 3 therefore
teaches the website controls and does not claim a voice command can do this.

## Matching the real website

The training is simulated, but its controls, labels, and behavior are taken
from the real dashboard and services. `RealJarvisTests` in `test_onboarding.py`
reads those sources and fails if they drift apart.

| Source | What the training copies |
| --- | --- |
| `Jarvis-Web/frontend/index.html` | Section names (Overview, Capture health, Live, Archive), Start live view, People in the room, Capture archive, Daily captures, Captures with changes only, Photo / Detection overlay, Object inspector, Clear selection ×, Changes in this capture. |
| `Jarvis-Web/frontend/app.js` | **People graph:** selecting a bar reads "N people observed at TIME · saved capture" and opens the matching photo in the Capture archive, in Photo view. **Daily captures:** newest first, with the latest selected by default; turning the filter on selects the first capture still shown; "N of M captures on this day shown"; ← / → and "01 / 03" under the picture. **Viewer:** frame labels ORIGINAL FRAME, DETECTION OVERLAY and INSPECTING …; switching views clears the selected object. **Object inspector:** objects listed with detection scores, its messages, and the miss message "No selected-category mask at this point…". **Text:** card summaries ("Not analyzed", "No confirmed changes", "N recorded changes · inspect frame") and change lines (icon plus message). |
| `Jarvis-Web/backend/server.py` | `/api/latest` orders captures newest first. `/api/occupancy` plots only analyzed captures, so an unanalyzed photo leaves a blank slot rather than a zero. The highlight dims the photo 63% and outlines only the selected object. |
| `systemd/user/jarvis-capture.timer` | One picture every ten minutes, 8:10 AM–3:40 PM Pacific, Monday to Friday (46 a day). Every sample time is a real timer slot. |
| `src/jarvis/vision/object_monitor.py` | An object is MISSING after two processed pictures in a row without it (`MISSING_FRAMES_REQUIRED = 2`), alerted once. RETURNED is logged only after MISSING. Unmatched detections become new numbered objects, matched within the 100 px region (`ROI_MARGIN`). Person-count changes are measured against the previous processed picture. The test replays these rules over every sample day and compares the results with the recorded events. |
| `src/jarvis/assistant/jarvis_assistant.py` | Music commands (parity test), and the two image commands that open only the latest image. |

Training-only additions, each labeled: the "Sample data" and "Simulated" tags,
the note that filtered captures are hidden rather than deleted, the
Before/After switch in comparisons, and position descriptions in the feedback
for a wrong object. The dashboard's mask-category checkboxes, date pickers, and
Expand dialog are left out to keep activities small.

## Simulation boundaries

- Outside the Linux Lab, learner input is matched with regular expressions and
  stored as text. It is never passed to a shell, `eval`, Python, JavaScript,
  Spotify, or an AI model.
- In the Linux Lab, keystrokes go to the learner's own sandboxed shell, which is
  a real shell by design. It runs on a practice copy, with no network, no
  access to the real project, and no hardware (see [Linux Lab](#linux-lab)).
  Answers are still checked without an AI model.
- Console replies and the player are labeled **Simulated**, and responses carry
  `simulated: true`. Nothing plays.
- Captures are SVG fixtures labeled on the image itself. Their categories match
  the SAM3 prompts, and their event messages use the object-monitor formats.
- Training never reads or writes `Masks/`, `Footage/`, or the object-monitor
  inventory, and never touches the camera. Tests check this by replacing
  subprocess and network calls with stubs that fail.

## Linux Lab

The **Linux Lab** tab sits next to **Missions**. It lists the six labs, a
command reference, and a free-practice terminal. Labs 1–2 form mission 2 (right
after Explore Jarvis). Labs 3–6 form mission 7 (before the final challenge).
Both are required. Finished labs stay open for review, and the terminal stays
usable after training is complete.

Each lab activity shows its goal, an optional example, one action, and specific
feedback. The terminal sits under the instructions. **Esc, then Tab** moves
focus out of the terminal; Tab alone stays in the shell for completion.

| Lab | What the learner does in the shell | Checked by |
| --- | --- | --- |
| 1 Navigate | `pwd`, `ls`, `cd` into the project, then into `Jarvis-Web/frontend`, then `cd ../backend` and type its absolute path | the shell's current folder, however it got there |
| 2 Find and inspect | `find . -name object_monitor.py -not -path '*/backups/*'`; `grep -nE` in `server.py` for where it reads `changes.json`; `less app.js`, search `/api/latest`, quit with `q` | values from the copied files (path, line number, function name); `less` must have been quit |
| 3 Investigate a capture | `cd Masks/latest`, `ls`, `cat changes.json`, `python3 -m json.tool manifest.json`; name the returned object, count new-object events, copy `previous_capture` and say why it isn't the photo just before | folder, and values from the sample report. The recorded previous capture deliberately isn't the newest earlier run (that run never got a report) |
| 4 Edit and run Python | open `labs/report_summary.py` in nano, fix the missing colon, delete the DEBUG line with Ctrl+K, add a loop that prints each message; save with Ctrl+O, Enter; leave with Ctrl+X | the program's **behavior**: it runs in a fresh sandbox on four reports (the sample and three hidden ones with 0, 2, and 3 events and random ids). Printing a fixed answer fails |
| 5 Automatic processing | read `bin/run_sam.sh` (what happens when SAM3 fails); `pgrep -af 'run_sam.sh\|sam3_process.py\|object_monitor.py'`; `find Masks/runs -name changes.json -print` | the PID of the training watcher read from the sandbox; values from the sample runs (an empty result is explained as normal, not a failure) |
| 6 Jarvis from the terminal | sort tasks into Bash commands, Jarvis voice commands, and website controls; learn that there is no `play` program; play and pause a sample song with `python3 src/jarvis/music/jarvis_spotify.py` | the answers; the training player's log in the workspace |

### What is real and what is training material

- **Real copies:** `src/jarvis/vision/object_monitor.py`,
  `src/jarvis/vision/sam3_process.py`, `src/jarvis/assistant/jarvis_assistant.py`,
  `Jarvis-Web/backend/server.py`, `Jarvis-Web/frontend/app.js`, `index.html`,
  `style.css`, the `bin/` launchers, and the capture timer and services. They are
  copied unchanged, so line numbers and names match the repository. Tests fail if
  a lesson names a path that no longer exists, or teaches the old
  `object_monitor/object_monitor/object_monitor.py` or a separate `~/Jarvis-Web`.
  The only `object_monitor/backups/` file is a labeled note used to practice skipping backups.
- **Labeled sample data:** four capture runs in `Masks/runs/` (with `original.jpg`,
  `combined_overlay.png`, `manifest.json`, `changes.json`, `overlays/`,
  `raw_masks/`), drawn and stamped `TRAINING SAMPLE`. They follow the SAM3 and
  object-monitor formats.
- **Training watcher:** `labs/training-watcher/run_sam.sh` only sleeps, imitating
  a watcher waiting for photos. It never runs SAM3 or the object monitor.
- **Training music adapter:** inside the sandbox, `src/jarvis/music/jarvis_spotify.py`
  is a stand-in that takes the real subcommands and prints the real messages
  ("Playing … by …", "Music paused."). It keeps state in `~/.lab/music.json`, plays
  no audio, and contacts no Spotify account. The player panel in Lab 6 shows that state.
- The voice router (`jarvis_assistant.py`) is shown but not run in the lab,
  because it would speak and reach other services. The voice-command practice
  remains its own mission.

### Isolation and limits

Each learner (each training cookie) gets a separate workspace and shell:

- **bubblewrap:** all namespaces unshared (no network), all capabilities dropped;
  `/usr` read-only; a synthetic `/etc/passwd`; a private `/tmp`, `/proc`, and
  `/dev`; only the learner's workspace mounted, at `/home/<user>`. Nothing else of
  the host home, the real checkout, `Masks/`, devices, or credentials is visible.
  The shell runs as an unprivileged user with a cleared environment.
- **systemd scope** for each shell: at most 64 tasks, 256 MB of memory, and 50% of one CPU.
- **prlimit:** 16 MB per file, 256 open files, no core dumps.
- Program checks run in their own scope (16 tasks, 128 MB, 4 CPU-seconds).
- Workspace quota: 64 MB or 5000 files. Over that, the shell is stopped until
  files are removed or the workspace is reset.
- A shell closes after 20 minutes without typing, or after 2 hours. Files,
  history, and the current folder are kept and come back with the next shell.
- At most `JARVIS_WEB_LAB_MAX_SESSIONS` shells run at once. When all are taken, a
  shell that no browser has shown for 2 minutes gives its place to the new
  learner (its files are kept). Otherwise the new learner is asked to try again
  in a few minutes.
- Workspaces unused for 60 days are removed. **Reset workspace** (two clicks)
  restores a fresh copy. `onboarding_admin.py delete` removes the workspace too.
- Every sandbox is started from one long-lived thread. bubblewrap's
  `--die-with-parent` ends a sandbox when the thread that started it ends, and
  web requests run on worker threads that are retired when idle. Starting shells
  from those threads killed them at random. The test
  `test_a_shell_outlives_the_request_thread_that_started_it` covers this.

### Lab checks

- **Folder checks** read the shell's working directory from `/proc` when the
  shell is back at its prompt. If `less` or `nano` is still open, the learner is
  told to quit it first. Any sequence of commands that reaches the folder passes.
- **Values** (paths, line numbers, function names, ids, counts, the watcher PID)
  are computed from the files in the workspace, so they follow the copied sources.
- **Program checks** run the learner's saved script in a new sandbox against
  hidden reports. Feedback names the problem (syntax error and line, a crash,
  a timeout, the DEBUG line, a missing, wrong, or extra line). Running the
  expected command or printing the sample's answer is not enough.
- Hints never complete an activity.

### Server requirements

- `bwrap` (package `bubblewrap`), `systemd-run`, `prlimit`, and `setsid`, plus
  Pillow for the website (it draws the sample pictures).
- A **systemd user session** for the account running the website
  (`XDG_RUNTIME_DIR` and the user bus), because each shell is a user scope. Run
  the website as a systemd user service, or enable lingering for that account.
  Without it, the lab reports that shell limits can't be applied.
- Unprivileged user namespaces must be allowed. On Ubuntu releases that restrict
  them with AppArmor, bubblewrap needs the profile Ubuntu ships for it. This was
  not tested here (the development machine is WSL2 on Ubuntu 26.04 with
  bubblewrap 0.11.1, where the restriction is absent). No system policy was changed.
- The website checks all of this the first time the lab is used (it starts a
  test sandbox) and rechecks a minute after a failure. **If the lab can't run, it says so and
  never falls back to a simulator, and the lab missions can't be completed, so
  the dashboard stays locked.** Confirm the lab works on the classroom server
  before deploying.

### Lab API

| Method and path | Body | Response |
| --- | --- | --- |
| `GET /api/onboarding/lab/status` | — | `{available, reason, running, session, project, home}` |
| `POST /api/onboarding/lab/start` | `{cols, rows}` | status; starts the learner's shell or returns the running one |
| `POST /api/onboarding/lab/input` | `{session, data}` (≤ 8192 characters) | `{ok}`; `409` if that shell has closed |
| `POST /api/onboarding/lab/resize` | `{session, cols, rows}` | `{ok}` |
| `GET /api/onboarding/lab/stream?session=&offset=` | — | raw terminal output for up to 240 s; the `X-Lab-Offset` header gives the starting offset, and the page reconnects |
| `POST /api/onboarding/lab/reset` | — | status; workspace restored |
| `GET /api/onboarding/lab/music` | — | the training player's state and log |

## Adding or editing an activity

1. Edit `MISSIONS` in `onboarding_missions.py`. Each activity needs:
   - `id` (`<mission>.<name>`), `kind`, `title`, `goal`, `instruction`, and `hints`
   - kind-specific fields:
     - `pick`: `preview`, `accept`, and `feedback`
     - `command`: `song`, and `steps` (`spotify_play` with a song, or `spotify_pause`)
     - `archive`: `set` (a key in `onboarding_fixtures.SETS`), `tools`, and `expect`
       (`capture`, `view`, `detection`, `filter`)
     - `compare`: `before`, `after`, and `fields`
     - for answers: `fields` plus private `answers`
2. Activity ids are stored in progress. Don't rename them without resetting records.
3. Hints must explain, not complete. Final-mission hints only point back to earlier missions.
4. New captures go in `onboarding_fixtures.CAPTURES`. Use SAM3 categories and real
   event formats, and number detections in list order within each category.
5. Run the tests. `validate_catalog()` runs at import and fails fast on unknown
   captures, detections, accepted targets, or answer options.

### API

| Method and path | Body | Response |
| --- | --- | --- |
| `GET /onboarding` | — | the page; sets `jarvis_training` if it is missing |
| `GET /api/onboarding/status` | — | `{completed_missions, total_missions, completed_tasks, total_tasks, unlocked, remaining, record}` |
| `GET /api/onboarding/missions` | — | `{missions[{id, title, summary, final, status, done, tasks[...]}], progress, record, dev_reset}` |
| `POST /api/onboarding/tasks/{id}/hint` | — | `{hints[], more}` |
| `GET/POST /api/onboarding/tasks/{id}/sandbox` | `{action: open \| view \| select \| hit \| clear \| filter, ...}` | sandbox state plus `status: completed \| try_again \| working` and `message` |
| `POST /api/onboarding/tasks/{id}/attempt` | `{target}`, `{command}`, or `{answers: {field: option}}` | `{status, message, fields[], reply, simulated, player, task_completed, mission_completed, progress}` |
| `GET /api/onboarding/fixtures/{id}.svg?view=original\|overlay&highlight=` | — | sample image |
| `POST /api/onboarding/reset` | — | development only |

Unknown activities return `404`, and locked missions return `409`.

## Styles and OCS

Jarvis-Web serves plain CSS and Jekyll does not build it, so Sass is compiled by
hand for this component:

```bash
sass --no-source-map --silence-deprecation=import,global-builtin --style=expanded \
  Jarvis-Web/frontend/scss/onboarding.scss Jarvis-Web/frontend/onboarding.css
```

Commit the regenerated `onboarding.css`. A test fails if it is out of date (the
test is skipped when `sass` is not installed). The build was checked with Dart
Sass 1.104.0.

| File | Purpose |
| --- | --- |
| `scss/jarvis-onboarding.scss` | The component, written exactly as an OCS `_sass/open-coding/` file. It starts with `@import "materials/main.scss";`, and every selector is nested under `.jarvis-onboarding`. It uses `$accent`, `$text`, `$text-muted`, `$bg-1`, `$bg-2`, `$green`, `$red`, `$spacing-*`, and `$radius-*`, and contains no global rules or hard-coded theme colors. |
| `scss/materials/_main.scss` | Stand-in for OCS `materials/`. It only imports the theme adapter. |
| `scss/_theme-adapter.scss` | Defines those OCS variable names with the Jarvis website palette. |
| `scss/onboarding.scss` | Jarvis-Web entry point: `@import "jarvis-onboarding";`. |

The component follows OCS's Ruby Sass compatibility rules: `rgba()` and `mix()`
rather than slash color syntax, no `/` division, and no `:has()`. Motion
consists only of short transitions, which are turned off under
`prefers-reduced-motion`.

**To move it into OCS** (not done; `pages` was not changed):

1. Copy `scss/jarvis-onboarding.scss` unchanged to `_sass/open-coding/jarvis-onboarding.scss`.
2. Add `@import "jarvis-onboarding";` to `_sass/open-coding/_main.scss`, once.
3. Don't copy `materials/` or `_theme-adapter.scss`. OCS provides both.
4. Port the markup from `onboarding.html` and `onboarding.js`. The page also
   uses Jarvis-Web's `style.css` for the base button and form styles.

**Verified:**

- The file compiles unchanged inside a copy of `pages` origin/main `_sass`
  (commit `5b811b01b`). The compile used the real first imports of
  `open-coding/_main.scss` (`theme/legacy/root-color-map`, `mixins/variables`,
  `mixins/panel`) and then `jarvis-onboarding`, resolving `materials/main.scss`
  to the real OCS materials.
- The output has 178 rules, all under `.jarvis-onboarding`, and uses the OCS accent.

**Not verified:**

- The full `open-coding/_main.scss` imports partials that the site build
  generates (`blogs`, `projects/all`), so a full Jekyll build was not run.
- Ruby Sass itself was not run.

## Testing

```bash
# Website tests (existing + onboarding)
cd Jarvis-Web && ../.venv-test/bin/python -m unittest discover -s tests && cd ..
# Core regression checks and source audit
.venv-test/bin/python tools/run_checks.py
.venv-test/bin/python tools/check_repository.py
```

`test_onboarding.py` covers:

- Every protected page and API before training, including path normalization
  and forged cookies, flags, and headers.
- Answer keys being absent from every response.
- Correct, wrong, and partial answers; retries; and hints that don't complete activities.
- Locked missions.
- The sandbox rules (filter, view, selection, hit-testing), and the difference
  between "no report" and "no changes".
- Full unlock, and the dashboard working afterwards.
- Separation between browsers, and persistence across restarts.
- Pruning, cross-site refusal, and the service token's narrow scope.
- No subprocess, network, or archive side effects.
- Fixture labels, the development reset, the admin tool, and stylesheet scoping and freshness.
- Agreement with the real website, timer, monitor, and router (`RealJarvisTests`; see
  [Matching the real website](#matching-the-real-website)).

`test_onboarding_commands.py` covers command variations, wrong arguments, the
common mistakes, the simulated replies, and parity with the real router.

`test_linux_lab.py` covers the workspace (copies match the repository, current
paths only, sample runs follow the SAM3 and monitor formats, labels), the lab
catalog (placement, configured project root), and, when bubblewrap and a
systemd user session are available, real sandboxes: isolation and limits,
folder checks reached in different ways, quitting `less`, the watcher PID,
program checks on hidden reports (hard-coded output and endless loops fail),
persistence and reset, the terminal API, idle, quota, and capacity rules, a
restarted shell keeping its own output, and a shell outliving the request
thread that started it. Without bubblewrap those tests are skipped, and the
"lab unavailable" behavior is tested instead.
`test_live_view.py` and `test_face_privacy.py` set up a browser that has
finished training before they test the existing routes.

The Jarvis-Web tests are not run by CI (`.github/workflows/checks.yml` installs
only `requirements/test.txt`), so run them locally.

## Known limitations and open questions

- Progress is per browser (see [Progress and its limits](#progress-and-its-limits)).
- NetBird peers that reach port 8000 directly skip the PIN, as they did before.
  Training still applies to them. The access policy was left unchanged.
- There is no staff exemption, so staff also complete training once per
  browser. Whether to add one is undecided.
- The dashboard page requests `/favicon.ico`, which doesn't exist, so the
  browser logs a 404. This predates onboarding.
- Testing used automated keyboard, focus, and layout checks in headless Edge at
  1366 px and 390 px, including typing into the lab terminal, editing with nano,
  and quitting less. No screen reader or real phone was used.
- **The lab missions are required.** On a server where the lab can't run, or
  with `JARVIS_WEB_LAB=0`, nobody can finish training. Whether there should be a
  fallback for that case is undecided; none was added.
- The lab was tested only on the development machine (WSL2, Ubuntu 26.04).
  The classroom server's bubblewrap, user-namespace policy, and systemd user
  session have not been checked.
- Shells run inside the website process's user account, separated by
  bubblewrap and systemd limits. They are not virtual machines. A kernel flaw in
  namespaces would affect this isolation.
- The default limit is 8 shells at once. Raise `JARVIS_WEB_LAB_MAX_SESSIONS` for
  a larger class, within the server's memory (up to 256 MB per shell).
