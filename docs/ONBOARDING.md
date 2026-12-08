# Website onboarding

New learners sign in, complete six guided training missions, and only then can
open the Jarvis dashboard. The missions teach real Jarvis skills with clearly
labeled training data: music commands, opening captures and detections, reading
object-change events, and the changes-only filter.

```
/login  ──▶  /onboarding (missions 1–6)  ──▶  /  (dashboard, unlocked)
```

## Architecture

| Part | File | Role |
| --- | --- | --- |
| Access gate | `Jarvis-Web/backend/onboarding.py` (`AccessGate`, `access_level`) | Pure ASGI middleware installed by `server.py`. **Default deny**: a path is public, onboarding-only, or requires an unlocked learner. New routes in `server.py` are protected automatically. |
| API | `Jarvis-Web/backend/onboarding.py` (`router`) | Sign-in, missions, hints, attempts, the training sandbox, fixture images, development reset. |
| Mission catalog | `Jarvis-Web/backend/onboarding_missions.py` | Declarative missions and tasks, including private answer keys. |
| Command checks | `Jarvis-Web/backend/onboarding_commands.py` | Deterministic matcher copied from the real router. Text only; never executed. |
| Training captures | `Jarvis-Web/backend/onboarding_fixtures.py` | Drawn SVG scenes, detections, and change events, all labeled `TRAINING SAMPLE · NOT A REAL CAPTURE`. |
| Persistence | `Jarvis-Web/backend/onboarding_store.py` | Learners, scrypt password hashes, hashed session tokens, per-learner progress in a private JSON state file. |
| Admin tool | `Jarvis-Web/backend/onboarding_admin.py` | List, reset, or delete learners. |
| Pages | `Jarvis-Web/frontend/login.html`, `login.js`, `onboarding.html`, `onboarding.js` | No inline scripts or styles; DOM built with `textContent`. |
| Styles | `Jarvis-Web/frontend/scss/` → `Jarvis-Web/frontend/onboarding.css` | Component scoped under `.jarvis-onboarding`. |

Completion is decided only on the server, from the catalog and the learner's
recorded actions. The browser sends answers, typed commands, and sandbox actions;
it never sends a completion flag, and answer keys (`answers`, `feedback`,
`steps`, `expect`) are never sent to it. Browser storage is not used.

### Access levels

| Level | Paths | Unauthenticated | Signed in, training incomplete |
| --- | --- | --- | --- |
| public | `/login`, `/logout`, `/api/auth/*`, `/static/*` except `.html` | allowed | allowed |
| session | `/onboarding`, `/api/onboarding/*` | 401 JSON / 303 → `/login` | allowed |
| unlocked | everything else: `/`, `/static/*.html`, `/api/*`, `/runs/*`, `/docs` | 401 JSON / 303 → `/login` | 403 JSON / 303 → `/onboarding` |

Paths are normalized before matching (`/static/./index.html` is still protected).
`OPTIONS` preflights pass through so the existing CORS behavior is unchanged.
State-changing requests whose `Origin` host differs from `Host` are refused.

### Service-to-service exception

`src/jarvis/assistant/room_info.py` reads `/api/occupancy` and
`/api/capture-status` for spoken room answers. Those two read-only `GET`
endpoints, **and nothing else**, also accept the header
`X-Jarvis-Service-Token` when it matches `JARVIS_WEB_SERVICE_TOKEN` (at least
24 characters). The assistant sends it when `JARVIS_ROOM_API_TOKEN` is set.
If the token is not configured on both sides, room questions are answered with
Jarvis's existing "cannot confirm" message instead of failing loudly.

## Local setup

```bash
cd "$HOME/Jarvis"          # or your checkout
python3 -m venv .venv-test
.venv-test/bin/python -m pip install fastapi uvicorn httpx pillow numpy opencv-python-headless
mkdir -p /tmp/jarvis-onboarding-dev
cd Jarvis-Web/backend
JARVIS_WEB_STATE_DIR=/tmp/jarvis-onboarding-dev \
JARVIS_WEB_ENROLLMENT_CODE="$(python3 -c 'import secrets; print(secrets.token_urlsafe(9))')" \
JARVIS_WEB_DEV_RESET=1 \
../../.venv-test/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/>, choose **New learner**, and use the class code
you generated (print it with `echo` first if you need to see it). Training
needs no camera, microphone, speaker, Spotify, SAM3, or saved captures.

## Environment variables

| Variable | Required | Example (safe placeholder) | Meaning |
| --- | --- | --- | --- |
| `JARVIS_WEB_ENROLLMENT_CODE` | for new sign-ups | `generate-a-fresh-one` | Class code required to create a learner account. At least 8 characters; shorter values disable sign-up. Existing learners can always sign in. |
| `JARVIS_WEB_STATE_DIR` | no | `/home/jarvis/.local/state/jarvis/web` | Folder for `onboarding.json`. Default `$XDG_STATE_HOME/jarvis/web`, else `~/.local/state/jarvis/web`. Keep it outside the checkout. |
| `JARVIS_WEB_SESSION_HOURS` | no | `168` | Session lifetime (default 7 days). |
| `JARVIS_WEB_COOKIE_SECURE` | when served over HTTPS | `1` | Adds `Secure` to the session cookie. |
| `JARVIS_WEB_SERVICE_TOKEN` | for spoken room answers | 32+ random characters | Read-only token for the two room endpoints. |
| `JARVIS_ROOM_API_TOKEN` | on the assistant | same value as above | Sent by `room_info.py`. |
| `JARVIS_WEB_DEV_RESET` | development only | `1` | Shows "Reset my training progress" and enables `POST /api/onboarding/reset`. |

Generate secrets with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`.
Never commit them; put them in a private systemd drop-in or shell profile.
No password is hard-coded anywhere in the source.

## Identity, progress, and sessions

- Each learner registers with a **learner ID** (3–32 lowercase letters, digits,
  `.`, `_`, `-`; a school username, not a full name), a **personal password**
  (8+ characters), and the **shared class code**. The class code only admits
  new accounts; progress belongs to the learner ID, so one code never makes
  learners share a record.
- Passwords are stored as scrypt hashes; sessions are random tokens stored
  only as SHA-256 digests. The cookie `jarvis_session` is `HttpOnly`,
  `SameSite=Lax`, and optionally `Secure`.
- Progress (completed tasks, hints, attempt counts, command step, sandbox
  state) is written atomically to the state file and survives refreshes,
  logouts, and server restarts.
- Unlocking is computed from progress on every request: every task in every
  mission must be completed. If a required task is added later, learners who
  have not completed it are sent back to training.
- Failed sign-ins are rate-limited in memory (8 per 5 minutes per learner ID
  and per client address).

**Limitations.** Anyone who has the class code can create accounts, and
anyone who knows a learner's password can use that learner's progress. There
is no self-service password reset (an administrator deletes the account). The
state file assumes a single server process (the existing `uvicorn` command);
run one worker. The in-memory rate limit resets when the server restarts.

### Logout and reset

- Log out: the button in the top bar of both the dashboard and training pages (`POST /logout`).
- Administrator / testing:

  ```bash
  python3 Jarvis-Web/backend/onboarding_admin.py list
  python3 Jarvis-Web/backend/onboarding_admin.py reset <learner-id>    # keep the account, clear progress
  python3 Jarvis-Web/backend/onboarding_admin.py delete <learner-id>   # remove account, progress, sessions
  ```

  Add `--state /path/to/onboarding.json` if the server uses `JARVIS_WEB_STATE_DIR`.
- Development: with `JARVIS_WEB_DEV_RESET=1` a learner can reset their own progress from the sidebar.

## Missions and completion rules

| # | Mission id | Practice | Challenge |
| --- | --- | --- | --- |
| 1 | `meet-jarvis` | Sort two requests into live view vs. saved observations | Pick the feature for an after-school scenario and what to check first |
| 2 | `music-commands` | Type a request for a training song | Request a different song, then stop playback |
| 3 | `images-detections` | Open a training capture and switch to Detection overlay | Select a described detection among same-category objects |
| 4 | `object-changes` | Interpret a new-object event | Investigate a missing laptop that is hidden by a person |
| 5 | `changes-filter` | Turn on "Captures with changes only" | With the filter on, open the returned-object capture and complete a structured report |
| 6 | `final-mission` | Readiness check | New song and stop; find and select evidence for a missing-chair report; explain it. No answers or step-by-step instructions. |

- Missions unlock in order; completed missions stay open for review.
- A task completes only when the server's validator passes. Opening a lesson or
  a hint never completes anything. Retries are unlimited and hints carry no penalty.
- Feedback is "Completed" or "Try again" with a specific reason, never a score.
- **form** tasks: every question must match the private key. Feedback names the
  questions that are wrong and explains the chosen wrong option.
- **command** tasks: each typed command is checked against the current step
  (intent and arguments). Stopping before anything plays is refused.
- **archive** tasks: the server tracks the learner's sandbox actions (open
  capture, view, selected detection, filter) and checks the required state
  plus any questions.

## Supported training commands (verified)

Verified against `route()` in `src/jarvis/assistant/jarvis_assistant.py` and
`search_track()` / `control()` in `src/jarvis/music/jarvis_spotify.py`.
`Jarvis-Web/tests/test_onboarding_commands.py` runs the real router with all
side effects stubbed and checks that the training matcher agrees with it.

| Intent | Accepted (after normalization: lowercase, punctuation removed, spaces collapsed) | Router behavior |
| --- | --- | --- |
| Play a song | `play <song>`, `play the song <song>`, `play song <song>`, `play track <song>`, optional `by <artist>`, optional trailing `on spotify`; any leading words such as "hey jarvis" or "please" | `spotify_command("play", query)`: Spotify search, first track |
| Stop | `stop` or `pause`, optional `the`, then `music`, `song`, or `spotify` | `spotify_command("pause")` |

Taught pitfalls, all checked: trailing words become part of the search; any
command containing `next`, `skip`, `previous`, `last`, or `go back` is a skip;
`play music` resumes; `jarvis stop` cancels Jarvis's reply; `pause jarvis` pauses
Jarvis itself; `stop listening` ends the conversation; `stop` alone goes to the local AI.
Training songs are fictional and avoid trigger words.

**Mismatch reported:** opening a specific saved capture is not a voice command.
The router supports only "open the latest image" and "open the latest masked
image", which open the newest capture on the Jarvis computer's screen. Mission 3
therefore teaches the website interaction (Daily captures → Photo / Detection
overlay → Object inspector) and mentions the two voice commands.

## Training simulation boundaries

- Learner input is matched with regular expressions and stored as text. It is
  never passed to a shell, `eval`, Python, JavaScript, Spotify, or an AI model.
- Simulated replies start with `[TRAINING SIMULATION]` and state that no audio
  was played. Lessons state that completion shows command knowledge, not that a
  device acted.
- Training captures are drawn SVG fixtures labeled on the image itself. Their
  categories are the SAM3 prompts, and their event messages use the
  object-monitor formats. Training never reads or writes `Masks/`,
  `Footage/`, or the object-monitor inventory, and never calls the camera feed.
  Tests assert this with failing stubs for subprocesses and network access.

## Adding or editing a mission

1. Edit `MISSIONS` in `onboarding_missions.py`. Each mission needs `id`,
   `title`, `objective`, `explanation` (strings and `{'list': [...]}`),
   `example` (`kind`: `steps` or `terminal`), and tasks with at least one
   `practice` and one `challenge`.
2. Task ids are `<mission-id>.<name>` and are stored in progress. Don't rename
   them without migrating progress (or resetting learners).
3. Pick a kind:
   - `form`: `fields` (`id`, `label`, `options`), private `answers`, optional `feedback`.
   - `command`: public `song`, private `steps` (`spotify_play` with `song`, or `spotify_pause`).
   - `archive`: `set` (a key in `onboarding_fixtures.SETS`), private `expect`
     (`capture`, `view: 'overlay'`, `detection: '<category> <number>'`, `filter: True`), optional `fields`.
   - Any task may reference a `capture` for display.
4. Give every task progressive `hints`. Final-mission hints point to lessons only.
5. New captures go in `onboarding_fixtures.CAPTURES`, using SAM3 categories and
   real event message formats. Detection numbers follow list order per category.
6. Run the tests. `validate_catalog()` runs at import and fails fast on
   unknown captures, detections, or answer options.

The API contract below is stable, so content changes (missions, fixtures) and
interface changes (`onboarding.js`, SCSS) can proceed in separate files.

### API contract

| Method and path | Body | Response |
| --- | --- | --- |
| `POST /api/auth/register` | `{username, password, enrollment_code}` | `201 {username, unlocked, next}` + cookie |
| `POST /api/auth/login` | `{username, password}` | `200 {username, unlocked, next}` + cookie |
| `POST /api/auth/logout`, `POST /logout` | — | clears the session |
| `GET /api/auth/session` | — | `{authenticated, username, unlocked, registration_open}` |
| `GET /api/onboarding/missions` | — | `{learner, missions[{id,title,objective,explanation,example,final,status,tasks[...]}], progress{completed_missions,total_missions,completed_tasks,total_tasks,unlocked,remaining}, dev_reset}` |
| `POST /api/onboarding/tasks/{id}/hint` | — | `{hints[], more}` |
| `GET/POST /api/onboarding/tasks/{id}/sandbox` | `{action: open|view|select|clear|hit|filter, capture?, view?, detection?, x?, y?, enabled?}` | `{captures[], shown, total, filter, view, capture, detection, message}` |
| `POST /api/onboarding/tasks/{id}/attempt` | `{command}` or `{answers: {field: option}}` | `{status: completed|in_progress|try_again, message, fields[{field,status,message}], reply, step, task_completed, mission_completed, progress}` |
| `GET /api/onboarding/captures/{id}` | — | public training capture |
| `GET /api/onboarding/fixtures/{id}.svg?view=photo|overlay&highlight=n` | — | SVG image |
| `POST /api/onboarding/reset` | — | development only |

Locked missions return `409`; unknown tasks `404`.

## Styles and OCS migration

Jarvis-Web serves plain CSS and had no Sass step, so one was added for this component only:

```bash
cd Jarvis-Web/frontend
sass --no-source-map --silence-deprecation=import scss/onboarding.scss onboarding.css
```

Commit the regenerated `onboarding.css`. A test fails if it is out of date
(skipped when `sass` is not installed). Verified with Dart Sass 1.104.0.

- `scss/_jarvis-onboarding.scss`: the component. Every selector is under
  `.jarvis-onboarding`. It uses only the shared variables `$accent`, `$text`,
  `$text-muted`, `$bg-1`, `$bg-2`, `$bg-3`, `$green`, `$red`, `$spacing-*`,
  and `$radius-*`, with nested selectors and no hard-coded colors.
- `scss/_theme-adapter.scss`: defines those OCS names with the Jarvis website's
  existing palette (`style.css` `:root`).
- The archive sandbox reuses the dashboard's own classes from `style.css`
  (`view-switch`, `capture-card`, `detection-choice`, `change-line`, `check-filter`),
  so it looks like the real archive. Each page loads `style.css` and `onboarding.css` once.

To move the component into the OCS Jekyll site:

1. Create `_sass/open-coding/jarvis-onboarding.scss` containing
   `@import "materials/main.scss";` followed by the contents of `_jarvis-onboarding.scss`.
2. Register it in `_sass/open-coding/_main.scss` with `@import "jarvis-onboarding";`.
3. Don't copy `_theme-adapter.scss`; OCS provides the variables.
4. Port the markup from `onboarding.html` / `onboarding.js`. The dashboard
   classes listed above would need OCS equivalents.

Verification so far: the component compiled unchanged against the OCS project's
real `_sass` load path (`root-color-map.scss` and `mixins/variables` imported
first, as `_main.scss` does) without modifying that project. A full Jekyll build
of the OCS site has **not** been run.

## Testing

```bash
# Website tests (existing + onboarding), from the repository root
.venv-test/bin/python -m unittest discover -s Jarvis-Web/tests -p 'test_*.py'
# Core regression checks and source audit
.venv-test/bin/python tools/run_checks.py
.venv-test/bin/python tools/check_repository.py
```

`test_onboarding.py` covers: anonymous and untrained access to every protected
page and API; path normalization; forged flags, cookies, and headers; answer
keys absent from responses; wrong answers, partial answers, and hints not
completing tasks; locked missions; command order and arguments; sandbox
validation and hit-testing; the changes-only rule; full unlock; dashboard
routes working afterwards; per-learner isolation; persistence across logout
and restart; registration and login rules, rate limiting, and session expiry;
cross-site refusal; the service token's narrow scope; no subprocess, network,
or archive side effects; fixture labeling; development reset; the admin tool;
and stylesheet scoping and freshness. `test_onboarding_commands.py` covers
command variations, wrong arguments, pitfalls, and parity with the real router.
`test_live_view.py` and `test_face_privacy.py` now sign in as a learner who
finished training (written to a temporary server-side store) before testing
the existing routes.

The Jarvis-Web tests are not run by CI (`.github/workflows/checks.yml`
installs only `requirements/test.txt`); run them locally.

## Remaining work

- Deployment: set `JARVIS_WEB_ENROLLMENT_CODE`, `JARVIS_WEB_SERVICE_TOKEN`, and
  `JARVIS_ROOM_API_TOKEN` before restarting the web server. Without the
  enrollment code nobody can create an account, so nobody can reach the
  dashboard; without the tokens, spoken room answers say they cannot confirm.
  Existing dashboard users (staff) also need to register and complete training;
  there is no exemption role (open question, not decided).
- Whether to add the website tests to CI (needs FastAPI and friends in a requirements file).
- Password reset flow and per-learner accounts provisioned by a teacher, if
  self-registration with a class code is not acceptable.
- OCS: a full Jekyll build and markup port.
- Screen-reader testing with real assistive technology (automated checks only so far).

## PR description

**Add learner sign-in and guided onboarding before the Jarvis dashboard**

Adds a default-deny access gate to Jarvis-Web: learners sign in, complete six
training missions (music commands, captures and detections, object-change
events, the changes-only filter, and a final mission), and then the dashboard
unlocks for that learner only.

- Server-side validation from a declarative mission catalog; answer keys
  never reach the browser. No AI grading; command checks mirror the real router
  and are tested against it.
- Training uses labeled SVG fixtures and simulated replies: no camera, audio,
  Spotify, shell, or archive access.
- Per-learner accounts (class code + personal password), hashed credentials,
  persistent progress, logout, admin and development reset.
- Narrow read-only service token so `room_info.py` keeps answering room questions.
- SCSS component scoped under `.jarvis-onboarding`, OCS-compatible via a theme adapter.

Deployment requires setting the environment variables listed in `docs/ONBOARDING.md`.
Tests: Jarvis-Web suite, regression checks, and repository audit pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
