"""Capture-time object checks. This module never imports an inference model."""
from copy import deepcopy
from datetime import date, datetime
import hashlib
import json
import math
from pathlib import Path
import re
from zoneinfo import ZoneInfo

CONFIG_PATH = Path(__file__).resolve().parents[3] / 'config/object-rules.json'


def minute(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value):
        raise ValueError('Times must use HH:MM')
    hour, part = map(int, value.split(':'))
    return hour * 60 + part


def validate(config):
    if not isinstance(config, dict) or not isinstance(config.get('weekdays'), dict) or not isinstance(config.get('date_overrides', {}), dict) or not isinstance(config.get('rules'), list):
        raise ValueError('Invalid schedule structure')
    if not isinstance(config.get('enabled', True), bool):
        raise ValueError('Enabled must be true or false')
    if config.get('version') != 1 or config.get('timezone') != 'America/Los_Angeles':
        raise ValueError('Unsupported schedule version or timezone')
    date.fromisoformat(config['effective_from'])
    for day, periods in config['weekdays'].items():
        if day not in {str(i) for i in range(7)}:
            raise ValueError('Invalid weekday')
        validate_periods(periods)
    for day, periods in config.get('date_overrides', {}).items():
        date.fromisoformat(day)
        validate_periods(periods)
    ids = set()
    for rule in config['rules']:
        if not isinstance(rule, dict) or not isinstance(rule.get('enabled', True), bool):
            raise ValueError('Invalid rule')
        if rule['id'] in ids or not isinstance(rule['id'], str):
            raise ValueError('Rule identifiers must be unique')
        ids.add(rule['id'])
        if not isinstance(rule['prompt'], str) or not rule['prompt'].strip():
            raise ValueError('Rule prompt is required')
        if not isinstance(rule['min_score'], (int, float)) or not 0 <= rule['min_score'] <= 1:
            raise ValueError('Invalid confidence threshold')
    return config


def validate_periods(periods):
    if not isinstance(periods, list):
        raise ValueError('Periods must be a list; use an empty list for a day off')
    previous = -1
    for row in periods:
        if len(row) != 3 or not isinstance(row[2], str) or not row[2]:
            raise ValueError('Each period needs start, end, and name')
        start, end = minute(row[0]), minute(row[1])
        if start >= end or start < previous:
            raise ValueError('Periods overlap or are out of order')
        previous = end


def load_config(path=None):
    return validate(json.loads(Path(path or CONFIG_PATH).read_text(encoding='utf-8')))


def configured_prompts(path=None):
    try:
        return [r['prompt'] for r in load_config(path)['rules'] if r.get('enabled', True)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def evaluate_rules(captured_at, *, path=None, config=None):
    try:
        config = validate(deepcopy(config)) if config is not None else load_config(path)
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise ValueError('Capture time must include a timezone')
        local = captured_at.astimezone(ZoneInfo(config['timezone']))
        applicable = local.date() >= date.fromisoformat(config['effective_from'])
        periods = config.get('date_overrides', {}).get(local.date().isoformat(),
                   config['weekdays'].get(str(local.weekday()), []))
        now = local.hour * 60 + local.minute + local.second / 60 + local.microsecond / 60000000
        period = next((name for start, end, name in periods if minute(start) <= now < minute(end)), None)
        digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        checks = []
        for rule in config['rules']:
            active = bool(applicable and config.get('enabled', True) and rule.get('enabled', True) and period)
            checks.append(dict(id=rule['id'], label=rule['label'], prompt=rule['prompt'],
                               active=active, status='active' if active else 'inactive',
                               period=period if active else None, min_score=rule['min_score'],
                               captured_local=local.isoformat(), timezone=config['timezone'],
                               schedule_version=config['version'], schedule_digest=digest,
                               reason='class_period' if active else 'before_activation' if not applicable else 'outside_class_periods',
                               detection_count=None, detection_ids=[]))
        return checks
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [dict(id='paper', label='Paper', prompt=None, active=False,
                     status='unavailable', period=None, detection_count=None,
                     detection_ids=[], reason='schedule_unavailable')]


def complete_checks(checks, detections):
    output = deepcopy(checks)
    for check in output:
        if not check['active']:
            continue
        matches = []
        for index, detection in enumerate(detections):
            score = detection.get('score')
            if (detection.get('prompt') == check['prompt'] and isinstance(score, (float, int))
                    and not isinstance(score, bool) and math.isfinite(score) and 0 <= score <= 1 and score >= check['min_score']):
                matches.append(index)
        check.update(status='flagged' if matches else 'clear', detection_count=len(matches),
                     detection_ids=matches)
    return output


def inventory_detections(manifest):
    """Scheduled objects are policy checks, not designated inventory objects."""
    scheduled = {check.get('prompt') for check in manifest.get('scheduled_checks', [])
                 if isinstance(check, dict) and check.get('prompt')}
    return [d for d in manifest.get('detections', []) if d.get('prompt') not in scheduled]
