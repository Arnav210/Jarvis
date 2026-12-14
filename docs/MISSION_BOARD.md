# Mission board

Ask **"Hey Jarvis, what is on the board today?"** and Jarvis reads the GitHub project
board, ranks the open items, speaks the top three, and opens the board page on the
Jarvis desktop. Ask **"Jarvis, what is on the mission board today?"** to hear the
open GitHub issues assigned to `JARVIS_BOARD_ASSIGNEE`. Explicit team wording, such
as **"what is on the team's mission board today?"**, continues to read the shared board.

The same data is shown at `/board` on the Jarvis website (also linked from the main
dashboard's navigation).

## What it reads

- **Project board** (default): `gh project item-list 3 --owner Arnav210`, which is the
  *Jarvis3000 KanBan* project. Every item type is included: issues, pull requests and
  draft notes.
- **Fallback**: if the project cannot be read, for example because the token lacks
  project access, Jarvis lists open issues in `Arnav210/Jarvis` instead. The page then
  says it is showing issues only.

Jarvis only reads. It never creates, edits, moves or closes anything on GitHub.
Board text is spoken and displayed as plain text. It is never run or sent to the
local AI.

## How items are ranked

1. **Priority.** From a `Priority` field on the board if one exists (`P0`–`P4`,
   or words such as Urgent, High, Medium and Low). Otherwise from labels such as
   `P1` or `priority: high`. Items without a priority come last.
2. **Status.** In progress or in review, then Blocked, then Ready or Todo, then Backlog or no status.
   Done and closed items are excluded from the priority list and voice briefing.
3. **Recent activity.** Items updated more recently come first.

Jarvis adds short comments: blocked items, top-priority items, items that have not
moved in 14 days, and ready items nobody has claimed. The comments come from fixed
rules, not from AI.

The website shows Backlog, Ready, In Progress, In Review, and Done in that order.
Blocked work keeps its status badge and appears in In Progress. The Done column
shows completed project items by most recent update. When Jarvis can only read
open repository issues, completed project items are unavailable.

## Setup on the Jarvis computer

```bash
sudo apt-get install gh
gh auth login --scopes read:project
gh project item-list 3 --owner Arnav210 --format json --limit 5   # should print items
```

Sign in as an account that can see the project. This account can differ from the
assignee Jarvis reads for the personal mission-board command. The default assignee is
`Sonidhenuva` and the default greeting is `Soni`; override them with
`JARVIS_BOARD_ASSIGNEE` and `JARVIS_BOARD_NAME` in the Jarvis service environment.
Run `gh auth login` as the same system user that runs the Jarvis services, then restart
the relevant service after changing its environment.

Optional settings (see `config/jarvis.env.example`): `JARVIS_BOARD_OWNER`,
`JARVIS_BOARD_NUMBER`, `JARVIS_BOARD_REPO`, `JARVIS_BOARD_PAGE` (the URL opened on
the desktop, defaulting to `http://127.0.0.1:8000/board`), `JARVIS_BOARD_ASSIGNEE`,
and `JARVIS_BOARD_NAME`.

## Offline behaviour

Each successful read is saved to `~/.local/state/jarvis/mission-board.json`. If
GitHub cannot be reached, Jarvis uses that saved copy and says when it was last
synced. The website reuses a saved copy for up to 60 seconds. Its **Refresh**
button forces a new read.

## Terminal preview

```bash
python3 "$HOME/Jarvis/src/jarvis/assistant/mission_board.py"          # spoken text and ranked list
python3 "$HOME/Jarvis/src/jarvis/assistant/mission_board.py" --json   # data the page uses
```

## Privacy

The board can contain private project notes. The website is reachable over the
private NetBird link, which requires sign-in. Do not expose `/board` or `/api/board`
publicly.
