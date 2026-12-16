"""Test helpers for the training gate. Everything uses temporary state."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

import onboarding  # noqa: E402
from onboarding_missions import REQUIRED_TASKS  # noqa: E402
from onboarding_store import Store, new_token, now_iso, record_id  # noqa: E402

SERVICE_TOKEN = 'synthetic-service-token-for-tests'


def temporary_settings(testcase, **values):
    """Point the gate at a fresh state file for one test."""
    directory = tempfile.TemporaryDirectory()
    testcase.addCleanup(directory.cleanup)
    values.setdefault('service_token', '')
    values.setdefault('dev_reset', False)
    values.setdefault('cookie_secure', False)
    return onboarding.configure(store=Store(Path(directory.name) / 'onboarding.json'), **values)


def trained_browser(testcase, client):
    """Give an HTTP client the training record of a browser that finished.

    For tests of existing dashboard features only. Completion is written to the
    server-side store, never sent by the client.
    """
    token = new_token()

    def finish(progress):
        for task_id in REQUIRED_TASKS:
            progress['completed'][task_id] = now_iso()
    onboarding.settings().store.update_progress(record_id(token), finish)
    client.cookies.set(onboarding.COOKIE, token)
    return client
