"""Test helpers for the onboarding gate. Everything uses temporary state."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

import onboarding  # noqa: E402
from onboarding_missions import REQUIRED_TASKS  # noqa: E402
from onboarding_store import Store, now_iso  # noqa: E402

CLASS_CODE = 'synthetic-class-code'
SERVICE_TOKEN = 'synthetic-service-token-for-tests'


def temporary_settings(testcase, **values):
    """Point the gate at a fresh state file for one test."""
    directory = tempfile.TemporaryDirectory()
    testcase.addCleanup(directory.cleanup)
    values.setdefault('enrollment_code', CLASS_CODE)
    values.setdefault('service_token', '')
    values.setdefault('dev_reset', False)
    values.setdefault('cookie_secure', False)
    return onboarding.configure(store=Store(Path(directory.name) / 'onboarding.json'), **values)


def sign_in_trained_learner(testcase, client, username='trained-learner'):
    """Give an HTTP client the session of a learner who finished training.

    For tests of existing dashboard features only. Completion is written to the
    server-side store, never sent by the client.
    """
    config = onboarding.settings()
    if not config.store.exists(username):
        config.store.create_learner(username, 'synthetic-password')

        def finish(progress):
            for task_id in REQUIRED_TASKS:
                progress['completed'][task_id] = now_iso()
        config.store.update_progress(username, finish)
    client.cookies.set(onboarding.COOKIE, config.store.create_session(username))
    return client
