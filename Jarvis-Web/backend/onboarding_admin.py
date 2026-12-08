#!/usr/bin/env python3
"""Manage Jarvis onboarding learners from a terminal on the web server.

  python3 Jarvis-Web/backend/onboarding_admin.py list
  python3 Jarvis-Web/backend/onboarding_admin.py reset <learner-id>
  python3 Jarvis-Web/backend/onboarding_admin.py delete <learner-id>

Uses the same state file as the server (JARVIS_WEB_STATE_DIR, otherwise
$XDG_STATE_HOME/jarvis/web/onboarding.json). Passwords are never printed. A
running server notices the change on its next request.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onboarding_store import Store  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--state', type=Path, help='state file (defaults to the server location)')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='list learners and their progress')
    for name, text in (('reset', 'clear a learner’s training progress; the account stays'),
                       ('delete', 'delete a learner account, its progress, and its sessions')):
        commands.add_parser(name, help=text).add_argument('learner')
    args = parser.parse_args(argv)
    store = Store(args.state)
    if args.command == 'list':
        rows = store.learners()
        print(f'{len(rows)} learners in {store.path}')
        for row in rows:
            state = f"unlocked {row['unlocked_at']}" if row['unlocked_at'] else 'in training'
            print(f"{row['username']:<32} {row['completed_tasks']:>2} tasks completed  {state}")
        return 0
    ok = store.reset_progress(args.learner) if args.command == 'reset' else store.delete_learner(args.learner)
    print(('Reset' if args.command == 'reset' else 'Deleted') + f' {args.learner}.' if ok else f'No learner named {args.learner}.')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
