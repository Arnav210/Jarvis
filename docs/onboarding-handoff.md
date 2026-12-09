# Onboarding handoff

Status as of 2026-12-08, on branch `feature/jarvis-onboarding`:

- Commit `5df41f8` holds the first version: learner sign-in plus form-style missions.
- The redesign described here is in the working tree and **not committed**.
- Nothing is pushed or deployed.

The full guide is [ONBOARDING.md](ONBOARDING.md).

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

## Checks performed (2026-12-08, after the last edit)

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

## Decisions still needed

1. Is per-browser progress acceptable for the class, or should a verified OCS
   identity be passed to Jarvis-Web later?
2. Should staff get an exemption? There is none now.
3. Should NetBird peers keep direct access to port 8000, bypassing the PIN?
   This is unchanged existing policy.
4. Should the website tests be added to CI?

## Next steps

1. Review the working-tree diff: `git -C ~/nighthawk/Jarvis diff` and `git status`.
2. Try it: follow "Local setup" in `ONBOARDING.md`, then open <http://127.0.0.1:8000/>.
3. Once it is approved, stage explicit paths and commit on `feature/jarvis-onboarding`.
   Leave the unrelated `bin/*` and `src/*` mode-only changes out.
4. Before deploying:
   - set `JARVIS_WEB_COOKIE_SECURE=1` and `JARVIS_WEB_SERVICE_TOKEN` on the web
     server, and `JARVIS_ROOM_API_TOKEN` on the assistant
   - move the old state file aside
   - restart the web server and the assistant
   - check training through the proxy URL, and ask a spoken room question
