# Onboarding handoff

Status as of 2026-12-07: implementation is complete and tested locally on branch
`feature/jarvis-onboarding`. **Nothing is committed, pushed, or deployed.** Work
stopped at a safe point at the user's request. The full guide is
[ONBOARDING.md](ONBOARDING.md).

## What changed

New (all untracked):

- `Jarvis-Web/backend/onboarding.py`: default-deny access gate (ASGI middleware), auth and onboarding API, server-side grading
- `Jarvis-Web/backend/onboarding_missions.py`: declarative six-mission catalog with private answer keys
- `Jarvis-Web/backend/onboarding_commands.py`: deterministic music-command matcher copied from the real router
- `Jarvis-Web/backend/onboarding_fixtures.py`: labeled SVG training captures, detections, and events
- `Jarvis-Web/backend/onboarding_store.py`: learners (scrypt), hashed sessions, per-learner progress (JSON state file outside the checkout)
- `Jarvis-Web/backend/onboarding_admin.py`: `list` / `reset` / `delete` CLI
- `Jarvis-Web/frontend/login.html`, `login.js`, `onboarding.html`, `onboarding.js`
- `Jarvis-Web/frontend/scss/` (`onboarding.scss`, `_theme-adapter.scss`, `_jarvis-onboarding.scss`) compiled to `Jarvis-Web/frontend/onboarding.css`
- `Jarvis-Web/tests/test_onboarding.py`, `test_onboarding_commands.py`, `onboarding_support.py`
- `docs/ONBOARDING.md`, this file

Modified:

- `Jarvis-Web/backend/server.py`: installs the gate (4 lines)
- `Jarvis-Web/frontend/index.html`: Training link, Log out button, asset version bump
- `Jarvis-Web/frontend/app.js`: once a minute, returns to `/login` or `/onboarding` if the session ends
- `Jarvis-Web/frontend/style.css`: `.topbar-session` rules appended
- `src/jarvis/assistant/room_info.py`: sends `X-Jarvis-Service-Token` when `JARVIS_ROOM_API_TOKEN` is set
- `tests/unit_room_info.py`: test for that header
- `Jarvis-Web/tests/test_live_view.py`, `test_face_privacy.py`: sign in as a trained learner (temporary store) before testing existing routes
- `.gitignore`, `tools/check_repository.py`: allowlist the new website files; two extra exclusion probes
- `README.md`, `docs/REPOSITORY.md`: links and allowlist note

## Checks completed (final run after the last edit)

| Check | Result |
| --- | --- |
| `.venv-test/bin/python -m unittest discover -s Jarvis-Web/tests -p 'test_*.py'` | 106 tests OK (74 existing + 32 new) |
| `.venv-test/bin/python tools/run_checks.py` | All isolated regression checks passed (includes the new room-info test; 4 MPV checks skipped as before) |
| `.venv-test/bin/python tools/check_repository.py` | 152 source files, 17 exclusions, 0 issues |
| Real-router parity (`test_onboarding_commands.py`) | 35 phrases: training matcher matches `route()` |
| Headless Edge walkthrough (desktop 1366px, phone 390px) | Full journey through the UI: register → 6 missions → unlock → Enter Jarvis → dashboard loads. No horizontal overflow on mobile, focus kept after answer checks, visible focus ring, no unexpected console errors. |
| OCS Sass compile | `_jarvis-onboarding.scss` compiles unchanged against `~/nighthawk/Jarvis3000/_sass` (read-only; that repo was not modified) |

Bugs found and fixed during browser checks: focus loss when buttons were
disabled during requests; invisible terminal input on phones; mobile overflow
from the archive's horizontally scrolling capture list.

## Not done / unverified

- No commit or PR yet.
- No full OCS Jekyll build; no port of the markup into OCS.
- No screen-reader testing with real assistive technology; no real-device mobile testing (emulated viewport only).
- Website tests are not in CI.
- Not deployed. Deploying without the environment variables below would block
  everyone, including staff, until they register and finish training, and room
  voice answers would say they cannot confirm.

## Decisions still needed

1. Is self-registration with a shared class code plus a personal password acceptable, or should a teacher provision accounts?
2. Should staff get an exemption (there is none now)?
3. Should the website tests be added to CI (needs a web requirements file)?

## Exact next steps

1. Review the diff: `git -C ~/nighthawk/Jarvis diff` and the new files listed above.
2. Re-run the checks in the table above (the venv `.venv-test` is already set up and ignored by Git).
3. Try it locally: follow "Local setup" in `docs/ONBOARDING.md` (port 8000, temporary state dir, `JARVIS_WEB_DEV_RESET=1`).
4. If `scss/` changes, recompile: `cd Jarvis-Web/frontend && sass --no-source-map --silence-deprecation=import scss/onboarding.scss onboarding.css`.
5. When approved, stage explicit paths (no `git add -A`), run `tools/check_repository.py --history`, and commit on `feature/jarvis-onboarding`.
6. Before deploying: set `JARVIS_WEB_ENROLLMENT_CODE` and `JARVIS_WEB_SERVICE_TOKEN` (web server) and `JARVIS_ROOM_API_TOKEN` (assistant) in private systemd drop-ins, restart only the web server and the assistant, then verify sign-in and a spoken room question.
7. Settle the decisions above.

Scratch artifacts outside the repository (safe to delete): `/tmp/jarvis-onboarding-dev`
(test learner state), `/tmp/ocs-onboarding-check`, and the Playwright walkthrough
and screenshots in the Claude scratchpad folder.
