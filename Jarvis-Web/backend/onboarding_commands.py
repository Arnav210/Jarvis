"""Deterministic interpretation of typed training commands.

Learner input is treated only as text. It is never executed, never sent to a
shell, Python, JavaScript, Spotify, or an AI model.

The patterns below are copied, in order, from route() in
src/jarvis/assistant/jarvis_assistant.py (with the fullmatch intents it imports
from mission_briefing.py, jarvis_birthday.py and jarvis_ironman.py), so that a
command accepted here would reach the same handler on the real assistant.
Jarvis-Web/tests/test_onboarding_commands.py runs the real route() with every
side effect replaced to detect drift. Update both if the router changes.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

MAX_COMMAND_LENGTH = 200


def normalize(transcript: str) -> str:
    """The router's own normalization: lowercase, punctuation to spaces."""
    text = re.sub(r"[^a-z0-9' ]+", " ", transcript.lower())
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class Interpretation:
    intent: str
    query: str | None = None
    route: str = ''


F, S = 'fullmatch', 'search'
# (intent, match type, pattern, description of the real route)
ROUTES = [
    ('jarvis_resume', F, r"(?:hey )?(?:please )?(?:resume jarvis|jarvis resume|wake up jarvis|unpause jarvis)(?: please)?", 'resumes Jarvis after it was paused'),
    ('jarvis_pause', F, r"(?:hey )?(?:please )?(?:pause jarvis|jarvis pause|go to sleep jarvis|stop responding)(?: please)?", 'pauses Jarvis itself, so it ignores commands until you say “resume Jarvis”'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:end|stop|finish) (?:the )?(?:(?:captain'?s|captain s|personal) )?log", "stops a Captain's Log recording"),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?(?:(?:give|show|read)(?: me)? |(?:begin|start) )?(?:the )?(?:mission briefing|daily (?:mission )?briefing|today(?:'s| s) (?:mission|briefing))(?: please)?", 'reads the mission briefing'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:disable|deactivate) (?:the )?birthday protocol", 'turns off the birthday protocol'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:please )?(?:(?:activate|start|run|begin) (?:the )?)?birthday protocol(?: please)?", 'starts the birthday protocol'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:please )?(?:play|start|run|show(?: me)?|activate) (?:the )?(?:iron ?man|skyfall)(?: (?:show|film|movie|animation))?(?: please)?", 'plays the Iron Man animation'),
    ('other', F, r"(?:hey )?(?:jarvis )?daddy(?:'?s| s| is) home", 'plays a welcome greeting'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:begin|start) (?:a |the )?(?:(?:captain'?s|captain s|personal) )?log", "starts a Captain's Log recording"),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:captain'?s log status|log status)", "reports Captain's Log status"),
    ('other', F, r"(?:hey )?(?:jarvis )?play (?:the )?(?:latest|last) (?:(?:captain'?s|captain s|personal) )?log", "plays the latest Captain's Log"),
    ('other', S, r"\b(?:repeat that|repeat your last (?:message|response)|say that again|what did you say)\b", 'repeats its last message'),
    ('other', S, r"\b(?:enter |activate |enable )?class mode\b", 'switches to class audio mode'),
    ('other', S, r"\b(?:enter |activate |enable )?normal mode\b|\b(?:exit|leave|disable) class mode\b", 'switches to normal audio mode'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?(?:open|display|show(?: me)?) (?:the )?(?:latest|last|most recent) (?:masked|segmented|analyzed|annotated) (?:image|photo|picture)(?: for me)?(?: please)?", 'opens the latest masked image on the Jarvis computer'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?(?:open|display|show(?: me)?) (?:the )?(?:latest|last|most recent) (?:(?:saved|camera) )?(?:image|photo|picture)(?: for me)?(?: please)?", 'opens the latest saved image on the Jarvis computer'),
    ('other', F, r"(?:hey )?(?:jarvis )?(?:(?:can|could|would) you )?(?:please )?(?:play|start|run|activate|show(?: me)?) (?:(?:a|the) )?(?:halloween|spooky)(?: (?:show|animation|mode))?(?: please)?", 'plays the Halloween show'),
    ('spotify_now_playing', S, r"\b(?:what(?:'s| is) playing|what song is (?:this|playing)|now playing)\b", 'asks Spotify what is playing'),
    ('spotify_pause', S, r"\b(?:pause|stop) (?:the )?(?:music|song|spotify)\b", 'pauses Spotify'),
    ('spotify_resume', S, r"\b(?:resume|continue|play) (?:the )?(?:music|spotify)\b", 'resumes paused Spotify music'),
    ('spotify_next', S, r"\b(?:next|skip)(?: song| track)?\b", 'skips to the next track'),
    ('spotify_previous', S, r"\b(?:previous|last|go back)(?: song| track)?\b", 'goes back to the previous track'),
]
PLAY = re.compile(r"\bplay (?:the song |song |track )?(.+?)(?: on spotify)?$")
CANCEL = re.compile(r"\b(?:jarvis\s+(?:please\s+)?(?:stop|cancel|be\s+quiet|quiet|shut\s+up)"
                    r"|cancel\s+(?:that|it|this)|never\s+mind|be\s+quiet)\b")
END_SESSION = re.compile(r"\b(?:that's all|that is all|goodbye|bye jarvis|end (?:the )?conversation|"
                         r"stop listening|no thanks|nothing else)\b")


def interpret(transcript: str) -> Interpretation:
    text = normalize(transcript)
    if not text or text in {'blank audio', 'silence'}:
        return Interpretation('empty')
    for intent, kind, pattern, description in ROUTES:
        if (re.fullmatch if kind == F else re.search)(pattern, text):
            return Interpretation(intent, route=description)
    if match := PLAY.search(text):
        query = match.group(1).strip()
        return Interpretation('spotify_play', query=query, route='searches Spotify and plays the first match')
    if CANCEL.search(text):
        return Interpretation('cancel', route='cancels the current Jarvis response; music keeps playing')
    if END_SESSION.search(text):
        return Interpretation('end_session', route='ends the conversation; music keeps playing')
    return Interpretation('ai', route='has no dedicated route, so it would go to the local AI instead of Spotify')


def song_queries(song: dict) -> set[str]:
    """Accepted Spotify search phrases for a training song."""
    title, artist = normalize(song['title']), normalize(song['artist'])
    return {title, f'{title} by {artist}'}


TRIGGER_WORDS = ('next', 'skip', 'previous', 'last', 'go back', 'music', 'spotify', 'pause', 'stop')


def simulated_reply(result: Interpretation, song: dict | None = None) -> str:
    """Wording mirrors jarvis_spotify.py. Responses carry simulated=True and the
    page labels them; nothing is sent to Spotify or a speaker."""
    if result.intent == 'spotify_play' and song:
        return f"Playing {song['title']} by {song['artist']}."
    if result.intent == 'spotify_pause':
        return 'Music paused.'
    return ''


def outcome(passed: bool, message: str, reply: str = '') -> dict:
    return {'passed': passed, 'message': message, 'reply': reply, 'simulated': True}


def check_step(transcript: str, step: dict, playing: bool) -> dict:
    """Compare one typed command with the expected step.

    Returns {'passed', 'message', 'reply', 'simulated'}. Messages say what the
    real router would do without revealing the expected command.
    """
    if len(transcript) > MAX_COMMAND_LENGTH:
        return outcome(False, 'That’s too long. Jarvis listens for one short command at a time.')
    result = interpret(transcript)
    expected = step['intent']
    if result.intent == 'empty':
        return outcome(False, 'Type a command first.')
    if expected == 'spotify_play':
        song = step['song']
        if result.intent == 'spotify_play':
            if result.query in song_queries(song):
                return outcome(True, 'Jarvis would search Spotify for that song and play the first match.',
                               simulated_reply(result, song))
            extra = ''
            if any(result.query.startswith(q + ' ') for q in song_queries(song)):
                extra = ' Words after the song name become part of the search.'
            return outcome(False, f'Jarvis would search Spotify for “{result.query}”, which isn’t the requested song.{extra}',
                           f'Searching Spotify for “{result.query}”…')
        if result.intent == 'spotify_pause':
            return outcome(False, 'That stops music. This step asks you to request a song.')
        if result.intent in {'spotify_next', 'spotify_previous'}:
            word = next((w for w in TRIGGER_WORDS if re.search(rf'\b{w}\b', normalize(transcript))), '')
            because = f' because it contains “{word}”' if word else ''
            return outcome(False, f'Jarvis would treat this as a skip command{because}. Skip commands are checked before play.')
        if result.intent == 'spotify_resume':
            return outcome(False, 'That resumes music that was paused; it doesn’t choose a song.')
    if expected == 'spotify_pause':
        if result.intent == 'spotify_pause':
            if not playing:
                return outcome(False, 'That stops music, but nothing is playing yet. Request the song first.')
            return outcome(True, 'That pauses Spotify.', simulated_reply(result))
        if result.intent == 'spotify_play':
            return outcome(False, 'That requests another song. This step asks you to stop the music.')
    if result.intent == 'jarvis_pause':
        return outcome(False, 'That pauses Jarvis itself, so it ignores commands until “resume Jarvis”. The music keeps playing.')
    if result.intent == 'cancel':
        return outcome(False, 'Jarvis would cancel its own reply; the music keeps playing. Name what to stop.')
    if result.intent == 'end_session':
        return outcome(False, 'That would end the conversation; the music keeps playing.')
    if result.intent == 'ai':
        return outcome(False, 'Jarvis has no music command for that, so it would send it to the local AI.')
    return outcome(False, f'Jarvis would route that elsewhere: it {result.route}.')
