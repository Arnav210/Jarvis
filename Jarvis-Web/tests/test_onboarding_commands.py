"""Training command checks. Learner text is matched, never executed.

The parity test runs the real assistant router with every side effect replaced,
so a command the training accepts is one Jarvis would route to Spotify.
"""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Jarvis-Web' / 'backend'))
sys.path.insert(0, str(ROOT / 'src'))

import onboarding_commands as commands  # noqa: E402
from onboarding_missions import SONGS  # noqa: E402

PLAY = {'intent': 'spotify_play', 'song': SONGS['challenge']}  # Orbit Lines by Glass Signal
STOP = {'intent': 'spotify_pause'}


def expected_call(text):
    """What the training interpreter says Jarvis would send to Spotify."""
    result = commands.interpret(text)
    return {'spotify_play': ('play', result.query), 'spotify_pause': ('pause',), 'spotify_resume': ('resume',),
            'spotify_next': ('next',), 'spotify_previous': ('previous',),
            'spotify_now_playing': ('now-playing',)}.get(result.intent)


class CommandTests(unittest.TestCase):
    def test_supported_variations_succeed(self):
        for text in ['play Orbit Lines', 'Play orbit lines', '  play   ORBIT lines  ', 'play Orbit Lines!',
                     'play the song Orbit Lines', 'play song orbit lines', 'play track Orbit Lines',
                     'play Orbit Lines by Glass Signal', 'play orbit lines on Spotify',
                     'Hey Jarvis, play Orbit Lines', 'jarvis play orbit lines by glass signal', 'please play Orbit Lines']:
            with self.subTest(text=text):
                self.assertTrue(commands.check_step(text, PLAY, playing=False)['passed'])
        for text in ['stop the music', 'Pause the music.', 'stop spotify', 'pause song', 'STOP THE SONG']:
            with self.subTest(text=text):
                self.assertTrue(commands.check_step(text, STOP, playing=True)['passed'])

    def test_wrong_arguments_fail(self):
        for text in ['play Neon Harbor', 'play Orbit', 'play Orbit Lines please', 'play Orbit Lines by Static Wave',
                     'play the Orbit Lines', 'play Glass Signal', 'play Orbit Lines Glass Signal']:
            with self.subTest(text=text):
                result = commands.check_step(text, PLAY, playing=False)
                self.assertFalse(result['passed'])
                self.assertIn('Jarvis would search Spotify for', result['message'])
        self.assertIn('Words after the song name', commands.check_step('play orbit lines please', PLAY, playing=False)['message'])

    def test_keywords_alone_or_in_the_wrong_intent_fail(self):
        cases = {
            'orbit lines': 'local AI',
            'play': 'local AI',
            '': 'Type a command',
            'stop the music': 'request a song',
            'play the next orbit lines': 'skip command',
            'play orbit lines last': 'skip command',
            'resume the music': 'resumes music',
            'play music': 'resumes music',
        }
        for text, message in cases.items():
            with self.subTest(text=text):
                result = commands.check_step(text, PLAY, playing=False)
                self.assertFalse(result['passed'])
                self.assertIn(message, result['message'])
        stops = {'jarvis stop': 'cancel', 'pause jarvis': 'pauses Jarvis itself', 'stop listening': 'end the conversation',
                 'stop': 'local AI', 'play orbit lines': 'another song', 'skip': 'elsewhere'}
        for text, message in stops.items():
            with self.subTest(text=text):
                result = commands.check_step(text, STOP, playing=True)
                self.assertFalse(result['passed'])
                self.assertIn(message, result['message'])

    def test_stop_requires_something_playing_in_the_simulation(self):
        result = commands.check_step('stop the music', STOP, playing=False)
        self.assertFalse(result['passed'])
        self.assertIn('nothing is playing', result['message'])

    def test_replies_are_labeled_as_simulated(self):
        for text, step, playing in [('play orbit lines', PLAY, False), ('stop the music', STOP, True),
                                    ('play orbit', PLAY, False), ('jarvis stop', STOP, True)]:
            with self.subTest(text=text):
                self.assertTrue(commands.check_step(text, step, playing)['simulated'])
        self.assertEqual(commands.check_step('play orbit lines', PLAY, playing=False)['reply'], 'Playing Orbit Lines by Glass Signal.')
        self.assertEqual(commands.check_step('stop spotify', STOP, playing=True)['reply'], 'Music paused.')

    def test_overlong_and_hostile_input_is_only_text(self):
        self.assertFalse(commands.check_step('play ' + 'x' * 300, PLAY, playing=False)['passed'])
        for text in ['play orbit lines; rm -rf ~', '$(reboot)', "__import__('os').system('id')", '<script>alert(1)</script>']:
            with self.subTest(text=text):
                self.assertFalse(commands.check_step(text, PLAY, playing=False)['passed'])

    def test_training_songs_avoid_router_trigger_words(self):
        for song in SONGS.values():
            for query in commands.song_queries(song):
                with self.subTest(query=query):
                    self.assertEqual(commands.interpret('play ' + query).intent, 'spotify_play')


class RouterParityTests(unittest.TestCase):
    """Run the real router with no side effects and compare Spotify calls."""

    CORPUS = [
        'play Orbit Lines', 'play the song Orbit Lines', 'play track orbit lines by glass signal', 'play Orbit Lines on Spotify',
        'Hey Jarvis, play Paper Satellites by The Calibrators', 'please play Neon Harbor', 'can you play Neon Harbor please',
        'play the Orbit Lines', 'play next orbit lines', 'play orbit lines last', 'play music', 'resume the music',
        'stop the music', 'pause the music', 'stop spotify', 'pause the song', 'jarvis stop', 'stop', 'pause jarvis',
        'stop listening', 'next song', 'skip', 'go back', "what's playing", 'play the latest log', 'play iron man',
        'play halloween', 'play orbit lines in class mode', 'say that again play orbit lines', 'orbit lines', 'play',
        'mission briefing', 'how many people are in the room', 'tell me a joke', 'open the latest image',
    ]

    def run_router(self, text):
        import jarvis.assistant.jarvis_assistant as assistant
        calls = []
        harmless = MagicMock(return_value=None)
        names = ['status_emit', 'status_attention', 'speak', 'set_paused', 'captains_log_command', 'room_info_answer',
                 'present_briefing', 'disable_birthday', 'present_birthday', 'run_ironman_show', 'repeat_last_message',
                 'set_audio_mode', 'take_picture', 'system_status', 'scene_summary', 'sound_alarm', 'ask_ai']
        with patch.multiple(assistant, **{name: harmless for name in names if hasattr(assistant, name)}), \
             patch.object(assistant, 'load_state', return_value={'paused': False}), \
             patch.object(assistant, 'spotify_command', side_effect=lambda *args: calls.append(args)), \
             patch.object(assistant, 'run', side_effect=AssertionError('No external commands')), \
             patch.object(assistant.subprocess, 'run', side_effect=AssertionError('No external commands')), \
             patch.object(assistant.subprocess, 'Popen', side_effect=AssertionError('No external commands')), \
             patch.dict(sys.modules, {'jarvis.ui.jarvis_image_view': MagicMock(), 'jarvis.ui.jarvis_halloween': MagicMock()}), \
             redirect_stdout(io.StringIO()):
            assistant.route(text)
        return calls[0] if calls else None

    def test_training_interpretation_matches_the_real_router(self):
        for text in self.CORPUS:
            with self.subTest(text=text):
                self.assertEqual(expected_call(text), self.run_router(text))


if __name__ == '__main__':
    unittest.main()
