"""Class schedule: offline checks with a stand-in OCS server on this machine; the real one is never contacted."""
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import unittest
from unittest.mock import patch

from jarvis.assistant import class_schedule as cs
from jarvis.assistant import jarvis_assistant as assistant

MONDAY = date(2026, 12, 14)
FRIDAY = date(2026, 12, 18)


def event(title, course='CSA', group='', period=''):
    return {'title': title, 'course': course, 'classPeriod': period, 'groupName': group}


def day(*events, break_name='', on=MONDAY):
    return {'date': on.isoformat(), 'breakName': break_name, 'events': list(events)}


class QuestionTests(unittest.TestCase):
    def ask(self, text, today=MONDAY):
        return cs.question(text, today)

    def test_ways_people_ask_about_today(self):
        for phrase in ['what are we doing today', 'hey jarvis what are we doing today', 'jarvis what are we doing in class today',
                       "what's happening today", 'what is going on today', "what's the schedule", "what's on the schedule today",
                       "what's today's schedule", 'what s today s schedule', "what is today's lesson", 'read me the schedule',
                       'can you tell me what we are doing today', "tell us what we're doing today please", 'what do we have today',
                       'what do we have going on today', "what's on the class calendar", "who's teaching today",
                       'who is presenting today', 'do we have class today', 'is there anything today', "today's schedule",
                       "what's the plan for today", 'what are we learning today', 'what are we doing in class',
                       'so what are we doing today', 'okay jarvis what are we doing today', 'what are we going to do today',
                       'what are we gonna do today', 'what are we supposed to do today', 'what are we working on today',
                       "what's the topic today", "what's the class doing today", 'what lesson are we doing today',
                       'what lesson is it today', 'do we have school today', 'are there any meetings today',
                       'do we have any meetings today', 'any lessons today', "who's teaching the lesson today", 'who teaches today',
                       'do we have a class today', 'is there a class today', 'what are we doing for class today',
                       "what's today's class", "what's the plan for today's class", "what's the plan for class today"]:
            self.assertEqual(self.ask(phrase), cs.Question(MONDAY, ''), phrase)

    def test_another_day(self):
        self.assertEqual(self.ask('what are we doing tomorrow').day, date(2026, 12, 15))
        self.assertEqual(self.ask("what's tomorrow's lesson").day, date(2026, 12, 15))
        self.assertEqual(self.ask('what are we doing on friday').day, FRIDAY)
        for phrase in ["what's on friday", "what's going on friday", "what's going on on friday", "friday's schedule"]:
            self.assertEqual(self.ask(phrase).day, FRIDAY, phrase)
        self.assertEqual(self.ask('what do we have monday', today=FRIDAY).day, date(2026, 12, 21))
        self.assertEqual(self.ask('what are we doing on monday').day, MONDAY)
        self.assertEqual(self.ask('what are we doing next monday').day, date(2026, 12, 21))

    def test_one_course_however_it_is_heard(self):
        for phrase in ['what is csa doing today', 'what are we doing in csa today', "what's the c s a schedule",
                       'what is ap csa doing today', 'what are we doing today in a p c s a', "what's csa's lesson today",
                       'what is csa doing', 'who is teaching csa today', 'what does csa have today',
                       'what are csa students doing today', 'does csa have anything today',
                       'csa schedule', "csa's lesson today", "tell me csa's schedule", 'what are we doing in csa class today']:
            self.assertEqual(self.ask(phrase), cs.Question(MONDAY, 'CSA'), phrase)
        self.assertEqual(self.ask('what is csse doing today').course, 'CSSE')
        self.assertEqual(self.ask('what do we have for c s p tomorrow'), cs.Question(date(2026, 12, 15), 'CSP'))

    def test_other_requests_are_left_alone(self):
        for phrase in ['what are we doing', 'what are you doing today', 'how are you today', 'what day is it today',
                       "what's the date today", "what's the weather today", 'mission briefing', "today's mission",
                       "today's briefing", "what's on the board today", 'what are my priorities today',
                       'how many people are in the room today', 'when was the room busiest today', 'play today by the smashing pumpkins',
                       'schedule a meeting for friday', 'what should i do today', 'what did we do today', 'what are they doing today', 'add a lesson to the calendar', 'clear the schedule', 'what is a schedule',
                       'next song', "what's up today", 'what is today', "what's tomorrow", 'what is csa', 'who teaches csa', 'what is csa class',
                       "what's the plan", "what's the topic", "what's the lesson", 'who is in the room today', '']:
            self.assertIsNone(self.ask(phrase), phrase)


class SpokenTests(unittest.TestCase):
    def say(self, schedule, asked=cs.Question(MONDAY), today=MONDAY):
        return cs.spoken(schedule, asked, today)

    def test_a_real_monday(self):
        schedule = day(event('[P2] Chat CRUD Operations - Ada, Alan, Grace', 'CSA', 'CSA'),
                       event('[P2] CSSE Lesson Week', 'CSSE', 'CSSE'),
                       event('[P2] Comm Team Mentor - Lovelace', 'CSA', 'OCS Comm and Cap'))
        self.assertEqual(self.say(schedule),
                         "Here's today. CSA has Chat CRUD Operations, with Ada, Alan and Grace. "
                         "OCS Comm and Cap has Comm Team Mentor, Lovelace. CSSE has CSSE Lesson Week.")

    def test_several_things_for_one_class_are_counted(self):
        schedule = day(event('[P2] 📅 Machine Learning Day 1 (Period 3)', 'CSP', '', 'P3,P4'),
                       event('[P2] 📅 N@tM - Customer Meeting', 'CSP', '', 'P4'))
        self.assertEqual(self.say(schedule), "Here's today. CSP has 2 things. Machine Learning Day 1 (Period 3). N@tM, Customer Meeting.")

    def test_something_for_everyone_comes_first(self):
        schedule = day(event('[P2] Customer Checkin', 'CSP'), event('[P2] Teacher Out, Sub', ''))
        self.assertEqual(self.say(schedule), "Here's today. Teacher Out, Sub. CSP has Customer Checkin.")

    def test_one_course_still_hears_what_is_for_everyone(self):
        schedule = day(event('[P2] Customer Checkin', 'CSP'), event('[P2] Teacher Out, Sub', ''), event('Quiz', 'CSA'))
        self.assertEqual(self.say(schedule, cs.Question(MONDAY, 'CSA')), "Here's today. Teacher Out, Sub. CSA has Quiz.")

    def test_an_empty_day_says_so(self):
        self.assertEqual(self.say(day()), "I don't see anything on the class calendar for today.")
        self.assertEqual(self.say(day(event('Quiz', 'CSP')), cs.Question(MONDAY, 'CSA')),
                         "I don't see anything for CSA on the class calendar for today.")

    def test_a_break(self):
        self.assertEqual(self.say(day(break_name='Winter Break')), "It's Winter Break today, so there's no class.")
        self.assertEqual(self.say(day(break_name='Winter Break', on=FRIDAY), cs.Question(FRIDAY)), "It's Winter Break on Friday, so there's no class.")

    def test_the_day_is_named(self):
        tomorrow = date(2026, 12, 15)
        self.assertTrue(self.say(day(event('Quiz'), on=tomorrow), cs.Question(tomorrow)).startswith("Here's tomorrow. "))
        self.assertTrue(self.say(day(event('Quiz'), on=FRIDAY), cs.Question(FRIDAY)).startswith("Here's Friday. "))
        next_monday = date(2026, 12, 21)
        self.assertTrue(self.say(day(event('Quiz'), on=next_monday), cs.Question(next_monday)).startswith("Here's Monday, December 21. "))

    def test_slack_formatting_is_not_read_out(self):
        for title in ['[P2] Review <https://docs.example.com/d/abc|the slides> &amp; *demo*', 'Review the slides & demo https://docs.example.com/d/abc']:
            self.assertEqual(self.say(day(event(title))), "Here's today. CSA has Review the slides & demo.", title)

    def test_the_same_event_twice_is_said_once(self):
        self.assertEqual(self.say(day(event('[P2] Quiz'), event('[P1] 📅 quiz'))), "Here's today. CSA has Quiz.")

    def test_a_long_day_stops_and_says_how_many_are_left(self):
        answer = self.say(day(*[event(f'Thing {number}') for number in range(1, 12)]))
        self.assertIn('Thing 8.', answer)
        self.assertNotIn('Thing 9.', answer)
        self.assertTrue(answer.endswith('There are 3 more on the class calendar.'))


class Ocs(BaseHTTPRequestHandler):
    """What GET /api/jarvis/schedule does, as far as Jarvis can tell."""
    status, body, headers_sent, seen = 200, b'', {}, []

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get('X-API-Key')))
        self.send_response(self.status)
        for name, value in self.headers_sent.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class AnswerTests(unittest.TestCase):
    def setUp(self):
        Ocs.status, Ocs.body, Ocs.headers_sent, Ocs.seen = 200, json.dumps(day(event('[P2] Quiz'))).encode(), {}, []
        server = HTTPServer(('127.0.0.1', 0), Ocs)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}/api/jarvis/schedule'
        self.env = patch.dict(cs.os.environ, {'JARVIS_API_KEY': 'room-key', 'JARVIS_SCHEDULE_URL': self.url})
        self.env.start()
        self.addCleanup(self.env.stop)

    def answer(self, asked=cs.Question(MONDAY)):
        return cs.answer(asked, today=MONDAY)

    def test_asks_ocs_for_that_day_with_the_key(self):
        self.assertEqual(self.answer(), "Here's today. CSA has Quiz.")
        self.assertEqual(Ocs.seen, [('/api/jarvis/schedule?date=2026-12-14', 'room-key')])

    def test_without_a_key_it_never_calls_ocs(self):
        with patch.dict(cs.os.environ, {'JARVIS_API_KEY': ' '}):
            self.assertEqual(self.answer(), "I'm not connected to the class calendar yet. My OCS key isn't set.")
        self.assertEqual(Ocs.seen, [])

    def test_a_refused_key_is_not_called_an_outage(self):
        Ocs.status = 401
        self.assertEqual(self.answer(), "OCS didn't accept my key, so I can't read the class calendar.")

    def test_it_never_guesses_when_ocs_is_down_or_answers_nonsense(self):
        down = "I can't reach the class calendar right now."
        for status, body in [(500, b''), (200, b'<html>'), (200, b'[]'), (200, b'{"date": "2026-12-14"}'),
                             (200, json.dumps(day(event('Quiz'), on=FRIDAY)).encode()),
                             (200, json.dumps(day(event(5))).encode()),
                             (200, json.dumps(day(event('Quiz'))).encode() + b' ' * cs.MAX_BYTES)]:
            Ocs.status, Ocs.body = status, body
            self.assertEqual(self.answer(), down, (status, body[:40]))
        with patch.dict(cs.os.environ, {'JARVIS_SCHEDULE_URL': 'http://127.0.0.1:1/'}):
            self.assertEqual(self.answer(), down)

    def test_an_answer_cut_off_partway_is_not_a_crash(self):
        Ocs.headers_sent, Ocs.body = {'Transfer-Encoding': 'chunked'}, b'fff\r\n{"date"'
        self.assertEqual(self.answer(), "I can't reach the class calendar right now.")

    def test_the_key_does_not_follow_a_redirect(self):
        Ocs.status, Ocs.headers_sent = 302, {'Location': self.url + '/elsewhere'}
        self.assertEqual(self.answer(), "I can't reach the class calendar right now.")
        self.assertEqual(len(Ocs.seen), 1)

    def test_the_voice_route_answers_without_ai_or_music(self):
        said = []
        with patch.object(assistant, 'load_state', return_value={'paused': False}), \
                patch.object(assistant, 'speak', said.append), patch.object(assistant, 'status_emit'), \
                patch.object(assistant, 'vision_reply', return_value=None), patch.object(assistant, 'ask_ai') as ai, \
                patch.object(assistant, 'spotify_command') as music:
            Ocs.body = json.dumps(day(event('[P2] Quiz'), on=cs.school_today())).encode()
            assistant.route('Hey Jarvis, what are we doing today?')
            assistant.route("What's CSA doing next Monday?")
        self.assertEqual(said[0], "Here's today. CSA has Quiz.")
        self.assertEqual(len(said), 2)
        self.assertEqual(len(Ocs.seen), 2)
        ai.assert_not_called()
        music.assert_not_called()


if __name__ == '__main__':
    unittest.main()
