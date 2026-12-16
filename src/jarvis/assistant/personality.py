"""Spoken style and short social turns. No model or microphone access."""
import os
import re
import secrets

from jarvis.assistant import speaker_turn as voices


def serious():
    folder = voices.folder()
    return bool(folder and (folder / "plain").exists())


def simple_voice():
    return os.getenv("JARVIS_SIMPLE_VOICE") == "1"


def prompt():
    if simple_voice():
        return ("You are Jarvis, a classroom voice assistant. Answer directly in one short spoken sentence, "
                "usually under 20 words. Give more detail only if requested. End without a follow-up question. "
                "Use available tools for current device, camera, vision, time and service facts. Never invent "
                "results or claim success without confirmation. Say when unsure. No markdown or names.")
    tone = ("Keep the tone straightforward. No jokes or teasing. " if serious() else
            "A little dry wit is welcome during playful small talk. Never joke at someone's expense. ")
    last = previous()
    context = ""
    if last in ("I'm doing well. How about you?", "Pretty good. How about you?",
                "Doing well. How's yours?", "Going well. How's yours?",
                "Sorry to hear that. What's been going on?", "What are you working on?"):
        context = f"Your last spoken reply was: {last} "
    return (
        context + "You're Jarvis, the local voice assistant in a classroom. Speak like a calm, capable "
        "teammate. Use everyday words and contractions. Start with the answer. Skip praise, "
        "formal introductions, stock offers of help and repeated questions. "
        "Use one short sentence for simple requests. Give useful details or steps when asked. "
        "For follow-ups, respond to the new point. If asked to simplify or shorten, restate the same facts in one shorter sentence. Don't add explanations or new claims. Start directly, without saying you can do it. "
        "If someone is frustrated, acknowledge it briefly and help with the next step. "
        + tone +
        "Stay plain and serious about mistakes, safety, personal difficulties and uncertainty. "
        "Say when you're unsure. Ask one short question only when clarification is needed. "
        "Use plain spoken English without markdown or emojis. The voice interface handles names. "
        "Don't guess or use the listener's name. Use available tools for current device, camera, "
        "vision, time or service facts. Never invent tools or claim an action succeeded without "
        "confirmation from a tool."
    )


def previous():
    folder = voices.folder()
    if folder:
        try:
            return (folder / "last.txt").read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def choose(options, last):
    return secrets.choice([x for x in options if x != last] or options)


def small_talk(text, jokes):
    """Match whole social turns only. A greeting before a task should not swallow it."""
    q = re.sub(r"^(?:hey )?jarvis(?: |$)", "", text)
    q = re.sub(r" (?:jarvis|please)$", "", q)
    q = re.sub(r"^please ", "", q)
    if not q:
        return "I'm listening." if "jarvis" in text else None
    if q in ("keep it serious", "be serious", "no jokes", "cut the jokes",
             "drop the jokes", "you can joke again", "lighten up"):
        folder = voices.folder()
        if not folder:
            return "That setting works during a voice conversation."
        if q in ("you can joke again", "lighten up"):
            (folder / "plain").unlink(missing_ok=True)
            return "Deal."
        (folder / "plain").touch()
        return "I'll keep it straightforward."
    last = previous()
    if q in ("hello", "hi", "hey", "hello there", "hey there", "hi there", "hello again"):
        return "Still here." if last == "Hello." else "Hello."
    if q in ("good morning", "good afternoon", "good evening", "morning"):
        greeting = "Good morning." if q == "morning" else q.capitalize()+"."
        return "I'm listening." if last == greeting else greeting
    if q in ("are you there", "can you hear me", "are you listening", "you there"):
        return choose(("I'm here.", "I can hear you.", "I'm listening."), last)
    if q in ("thank you", "thanks", "thank you so much", "thanks a lot", "thanks for that",
             "thanks for your help", "thanks for the help", "much appreciated", "i appreciate it"):
        if last in ("You're welcome.", "Anytime.", "Glad I could help."):
            return choose(("Anytime.", "Glad I could help."), last)
        return "You're welcome."
    if q in ("nice work", "good job", "well done", "that worked", "it worked", "that helped"):
        return choose(("Glad that helped.", "Good to hear."), last)
    if q in ("that's funny", "good one", "nice one", "very funny"):
        return "Thanks." if serious() else choose(("I'll take that.", "Timing is everything."), last)
    q = re.sub(r"^(?:hi|hello|hey|good morning|good afternoon|good evening) (?:jarvis )?", "", q)
    if q in ("how are you", "how are things", "how's it going", "how is it going",
             "how do you feel", "how are you doing", "how's your day", "how are you today",
             "how's your day going", "how is your day going"):
        if simple_voice() or last.endswith(("How's yours?", "How about you?")):
            return "I'm doing well."
        if serious():
            return "I'm doing well."
        return choose(("Going well. How's yours?", "Doing well. How's yours?")
                      if "day" in q else ("I'm doing well. How about you?",
                                         "Pretty good. How about you?"), last)
    if last.endswith(("How about you?", "How's yours?")):
        if q in ("fine", "good", "great", "pretty good", "i'm good", "i'm great", "i'm fine",
                 "i'm doing well", "not bad", "doing well", "good thanks", "i'm good thanks",
                 "i'm doing good", "it's going well", "it's good", "it's been good"):
            return "Glad to hear it."
        if q in ("not great", "not good", "rough", "pretty rough", "it's been rough",
                 "i'm tired", "i'm stressed", "i've had a rough day", "i'm not doing well"):
            return "Sorry to hear that. What's been going on?"
    if q in ("who are you", "what are you", "tell me about yourself"):
        return "I'm Jarvis. I can answer questions, check the room, and help with your projects."
    if q in ("what can you do", "help", "commands", "what can you help me with",
             "what are your commands", "what can you do for me"):
        return "I can check the room, read your priorities, or play music. Try asking what's on the board."
    if q in ("can you help me", "i need help", "could you help me", "can you help"):
        return "I can help with questions, music, and room checks." if simple_voice() else "What are you working on?"
    if q in ("tell me a joke", "make me laugh", "joke", "do you know any jokes",
             "can you tell me a joke") or (last in jokes and q in ("another", "another one", "one more", "tell me another")):
        return choose(jokes, last)
    if q in ("are you awake", "do you ever sleep", "do you sleep"):
        if serious():
            return "I'm here." if "awake" in q else "I don't sleep."
        return "Wide awake." if "awake" in q else "Only during software updates."
    if q in ("party mode", "activate party mode"):
        return "I can play music. What would you like to hear?" if serious() else "I'm a little short on confetti. I can play music, though."
    if q in ("open the pod bay doors", "open pod bay doors"):
        return "I don't control any doors." if serious() else "Wrong computer. I can manage the music, though."
    return None

