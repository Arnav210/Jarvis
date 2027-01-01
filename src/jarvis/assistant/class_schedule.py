"""What the class is doing on a day, read from the OCS calendar.

Read-only. Calendar text is treated as data: it is spoken and displayed, never
executed or sent to AI. When OCS can't be read, Jarvis says so and never guesses.
"""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import argparse
import calendar
from datetime import date, datetime, timedelta
import html
from http.client import HTTPException
import json
import os
import re
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

DEFAULT_URL = 'https://spring.opencodingsociety.com/api/jarvis/schedule'
SCHOOL_ZONE = ZoneInfo('America/Los_Angeles')
TIMEOUT = 5
MAX_BYTES = 256 * 1024
MAX_SPOKEN = 8
MAX_TITLE = 120
COURSES = ('CSSE', 'CSA', 'CSP', 'CSH')
WEEKDAYS = [name.lower() for name in calendar.day_name]


class ScheduleError(RuntimeError):
    """The message is what Jarvis says."""


class Question(NamedTuple):
    day: date
    course: str = ''


def school_today():
    return datetime.now(SCHOOL_ZONE).date()


# ----- understanding the question ---------------------------------------------

def spelled(course):
    """Whisper writes a course as one word or letter by letter: csa, c s a."""
    return ' ?'.join(course.lower())


COURSE = re.compile(r"(?:^| )(?:(?:in|for|at) )?(?:a ?p ?)?(" + '|'.join(spelled(c) for c in COURSES) + r")(?:'?s)?(?= |$)")
# The "on" in "what's going on today" and "what are we working on today" belongs to the question, not to the day.
DAY = re.compile(r"(?:(?<!going)(?<!working)(?<!what's)(?<!what s)(?<!what is) on| for)?(?:^| )(?:(this|next) )?"
                 r"(today|tomorrow|" + '|'.join(WEEKDAYS) + r")(?:'s| s)?(?= |$)")
OPENING = re.compile(r"^(?:(?:so|ok|okay|hey) )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?(?:(?:tell|give|show|read)(?: me| us)? )?")
CLOSING = re.compile(r"(?: (?:please|jarvis))+$")
WHATS = r"what(?:'s| s| is| are|'re)?"
CLASS = r"(?: we| the class| everyone| students)?"
DOING = r"(?:doing|learning|covering|working on|(?:going to|gonna|supposed to) do)"
THINGS = r"(?:(?:a |any )?(?:class|school|lessons?|meetings?)|anything)"
IN_CLASS = r"(?: (?:(?:in|for) )?class)?"
# What is left of a schedule question once the day and the course are taken out of it.
SCHEDULE_QUESTIONS = re.compile('|'.join((
    rf"(?:{WHATS} )?(?:on )?(?:the |our |my )?(?:class )?(?:schedule|calendar|agenda)",
    rf"(?:{WHATS} )?(?:the |our )?(?:class )?(?:lesson|lesson plan|plan|topic)",
    rf"{WHATS}{CLASS} {DOING}{IN_CLASS}",
    rf"what (?:we're|we are|we re) {DOING}{IN_CLASS}",
    rf"what lesson (?:is it|do we have|are we {DOING})",
    rf"{WHATS} (?:happening|going on|planned|scheduled|on){IN_CLASS}",
    rf"what (?:do|does){CLASS} have(?: going on| planned| scheduled| to do)?{IN_CLASS}",
    rf"(?:do|does){CLASS} have {THINGS}|(?:is|are) there {THINGS}|any (?:lessons?|meetings?)",
    r"who(?:'s| s| is) (?:teaching|presenting)(?: the lesson)?",
)))
# These only mean the schedule when a day is named: "what's CSA class?" is a different question.
NEED_A_DAY = re.compile(rf"{WHATS}(?: the (?:plan|agenda|topic|lesson)(?: for)?)? class|who teaches")


def question(text, today=None):
    """Normalized lowercase text, as the router passes it. None when it isn't about the class schedule."""
    today = today or school_today()
    rest = CLOSING.sub('', OPENING.sub('', text))
    found_course = COURSE.search(rest)
    rest = COURSE.sub('', rest, count=1)
    found_day = DAY.search(rest)
    rest = ' '.join(DAY.sub('', rest, count=1).split())
    # "What are we doing?" alone is small talk, so something has to say it is about class.
    about_class = found_day or found_course or re.search(r'schedule|calendar|agenda|(?:in|for) class', rest)
    if not (about_class and SCHEDULE_QUESTIONS.fullmatch(rest)) and not (found_day and NEED_A_DAY.fullmatch(rest)):
        return None
    course = found_course[1].replace(' ', '').upper() if found_course else ''
    return Question(named_day(found_day[2], found_day[1] == 'next', today) if found_day else today, course)


def named_day(word, following, today):
    if word in ('today', 'tomorrow'):
        return today + timedelta(days=word == 'tomorrow')
    ahead = (WEEKDAYS.index(word) - today.weekday()) % 7
    return today + timedelta(days=7 if following and ahead == 0 else ahead)


# ----- reading the calendar ---------------------------------------------------

class NoRedirect(HTTPRedirectHandler):
    """A redirect would carry the key to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


def fetch(day):
    key = os.environ.get('JARVIS_API_KEY', '').strip()
    if not key:
        raise ScheduleError("I'm not connected to the class calendar yet. My OCS key isn't set.")
    url = os.environ.get('JARVIS_SCHEDULE_URL', DEFAULT_URL) + '?' + urlencode({'date': day.isoformat()})
    try:
        request = Request(url, headers={'X-API-Key': key, 'Accept': 'application/json'})
        with build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('response too large')
        return checked(json.loads(raw), day)
    except HTTPError as error:
        error.close()
        if error.code == 401:
            raise ScheduleError("OCS didn't accept my key, so I can't read the class calendar.") from error
        raise ScheduleError("I can't reach the class calendar right now.") from error
    except (OSError, HTTPException, ValueError) as error:
        raise ScheduleError("I can't reach the class calendar right now.") from error


def checked(schedule, day):
    """The answer for the day that was asked for, in the shape spoken() reads."""
    if not isinstance(schedule, dict) or schedule.get('date') != day.isoformat():
        raise ValueError('not the schedule for ' + day.isoformat())
    events = schedule.get('events')
    if not isinstance(schedule.get('breakName'), str) or not isinstance(events, list):
        raise ValueError('missing breakName or events')
    for event in events:
        if not isinstance(event, dict) or not all(isinstance(event.get(k), str) for k in ('title', 'course', 'groupName')):
            raise ValueError('unreadable event')
    return schedule


# ----- saying it --------------------------------------------------------------

def spoken_title(title):
    """'[P2] 📅 Cookies - Ada, Alan, Grace' is said 'Cookies, with Ada, Alan and Grace'."""
    title = re.sub(r'^\s*(?:\[P\d\]\s*)*', '', title)
    # A plan posted in Slack keeps Slack's formatting: <link|words>, *bold*, &amp;.
    title = re.sub(r'<[^<>|]*\|([^<>]*)>|<?https?://[^\s>]+>?', lambda link: link[1] or '', title)
    title = re.sub(r'[*`]', '', html.unescape(title))
    title = ' '.join(''.join(c if c.isprintable() and ord(c) < 0x2190 else ' ' for c in title).split())[:MAX_TITLE]
    names = re.search(r" - ([A-Z][\w'-]+(?:, [A-Z][\w'-]+)+)$", title)
    if names:
        *first, last = names[1].split(', ')
        title = title[:names.start()] + ', with ' + ', '.join(first) + ' and ' + last
    return title.replace(' - ', ', ')


def spoken(schedule, asked, today):
    when, name = day_words(asked.day, today)
    by_owner = {}
    said = set()
    for event in sorted(schedule['events'], key=lambda e: (e['course'], e['groupName'] not in ('', e['course']))):
        owner = event['groupName'] or event['course']
        title = spoken_title(event['title'])
        wanted = not asked.course or event['course'] in ('', asked.course)
        if title and wanted and (owner, title.lower()) not in said:
            said.add((owner, title.lower()))
            by_owner.setdefault(owner, []).append(title)
    break_name = spoken_title(schedule['breakName'])
    if break_name and not by_owner:
        return f"It's {break_name} {when}, so there's no class."
    if not by_owner:
        who = f' for {asked.course}' if asked.course else ''
        return f"I don't see anything{who} on the class calendar for {name}."
    parts = [f"It's {break_name} {when}." if break_name else f"Here's {name}."]
    left = MAX_SPOKEN
    for owner, titles in by_owner.items():
        now, left = titles[:left], left - len(titles[:left])
        if now:
            lead = '' if not owner else f'{owner} has ' if len(titles) == 1 else f'{owner} has {len(titles)} things. '
            parts.append(lead + '. '.join(now) + '.')
    more = len(said) - MAX_SPOKEN
    if more > 0:
        parts.append(f"There {'is' if more == 1 else 'are'} {more} more on the class calendar.")
    return ' '.join(parts)


def day_words(day, today):
    """How a day is said after a verb ('on Friday') and by itself ('Friday')."""
    ahead = (day - today).days
    if ahead in (0, 1):
        word = 'today' if ahead == 0 else 'tomorrow'
        return word, word
    name = day.strftime('%A') if 0 < ahead < 7 else f"{day.strftime('%A, %B')} {day.day}"
    return 'on ' + name, name


def answer(asked, *, today=None):
    """Produce text only. Callers decide whether to speak it."""
    try:
        return spoken(fetch(asked.day), asked, today or school_today())
    except ScheduleError as error:
        return str(error)


def main():
    parser = argparse.ArgumentParser(description='Print the answer to a class schedule question, without audio.')
    parser.add_argument('question', nargs='*', help='for example: what is csa doing tomorrow (default: today)')
    text = re.sub(r"[^a-z0-9' ]+", ' ', ' '.join(parser.parse_args().question).lower().replace('’', "'"))
    asked = question(' '.join(text.split())) if text.strip() else Question(school_today())
    if asked is None:
        print('Jarvis would not take that as a class schedule question.')
        return 2
    print(answer(asked))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
