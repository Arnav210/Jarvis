#!/usr/bin/env python3
"""Manage Jarvis training records from a terminal on the web server.

  python3 Jarvis-Web/backend/onboarding_admin.py list
  python3 Jarvis-Web/backend/onboarding_admin.py reset <record-id>
  python3 Jarvis-Web/backend/onboarding_admin.py delete <record-id>

Records are anonymous and belong to one browser each. A learner finds their
record id at the bottom of the mission map ("Progress saved in this browser").
Uses the same state file as the server (JARVIS_WEB_STATE_DIR, otherwise
$XDG_STATE_HOME/jarvis/web/onboarding.json). A running server notices the
change on its next request. delete also removes the record's Linux Lab
workspace (linux-lab/ next to the state file, or JARVIS_WEB_LAB_DIR).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onboarding_store import Store  # noqa: E402


def forget_lab(key: str, state: Path | None) -> None:
    """Delete the record's Linux Lab workspace, if the lab module is installed."""
    try:
        import linux_lab
    except ImportError:
        return
    linux_lab.remove_workspace(key, linux_lab.Config(root=state.parent / 'linux-lab' if state else None))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--state', type=Path, help='state file (defaults to the server location)')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='list training records and their progress')
    for name, text in (('reset', 'clear one browser’s training progress'),
                       ('delete', 'delete one browser’s training record')):
        commands.add_parser(name, help=text).add_argument('record', help='record id (at least 6 characters)')
    args = parser.parse_args(argv)
    store = Store(args.state)
    if args.command == 'list':
        rows = store.records()
        print(f'{len(rows)} training records in {store.path}')
        for row in rows:
            state = f"unlocked {row['unlocked_at']}" if row['unlocked_at'] else 'in training'
            print(f"{row['id']}  {row['completed_tasks']:>2} activities  last seen {row['last_seen']}  {state}")
        return 0
    key = store.find(args.record)
    if key is None:
        print(f'No single training record matches {args.record}.')
        return 1
    if args.command == 'reset':
        store.reset_progress(key)
    else:
        store.delete(key)
        forget_lab(key, args.state)
    print(('Reset' if args.command == 'reset' else 'Deleted') + f' {key[:12]}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
