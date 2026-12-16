"""Conversation-scoped object counts, backed by the local camera and saved analyses."""
import json
import os
import re
import socket
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jarvis.assistant import room_info

ROOT = Path.home() / "Jarvis/Masks"
ZONE = ZoneInfo("America/Los_Angeles")
NAMES = {s:s+"s" for s in "chair laptop monitor phone backpack book bottle cup keyboard table clock".split()}
NAMES.update(person="people", mouse="mice")
WORDS = {w:k for k,v in NAMES.items() for w in (k,v)}
WORDS.update({"persons":"person", "students":"person", "screens":"monitor", "screen":"monitor",
              "cell phone":"phone", "cell phones":"phone", "anyone":"person", "anybody":"person",
              "someone":"person",})
ITEM = "(" + "|".join(sorted(WORDS, key=len, reverse=True)) + ")"
PLACE = r"(?: (?:in (?:the |this |our )?(?:room|classroom|image|frame)|here|in here|around you|on camera))?"
TAIL = r"(?: (?:are there|are|there are|can you see|do you see|can you count|are visible|can you detect|are present))?"
BAD = (ValueError, TypeError, OSError, KeyError, OverflowError, AttributeError)


def context():
    path = os.getenv("JARVIS_VOICE_CONTEXT") or os.getenv("JARVIS_INTERRUPT_DIR")
    return Path(path)/"vision.json" if path and Path(path).is_dir() else None


def valid(obs):
    return (isinstance(obs, dict) and type(obs.get("at")) in (int,float)
            and 0 <= time.time()-obs["at"] and obs["at"] > 0
            and isinstance(obs.get("counts"),dict) and bool(obs["counts"])
            and all(type(v) is int and v >= 0 for v in obs["counts"].values()))


def previous():
    path = context()
    if path:
        try:
            obs = json.loads(path.read_text())
            if valid(obs):
                return obs
        except BAD:
            pass


def parse(text, prior):
    q = re.sub(r"[^a-z0-9' ]"," ",text.lower().replace("’","'"))
    q = " ".join(q.split())
    q = re.sub(r"^(?:(?:hey )?jarvis |darn this )","",q)
    q = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?(?:tell me )?(?=how many|what |is |are |count |describe |check )","",q)
    q = re.sub(r" please$","",q)
    q = re.sub(r"^(?:please |tell me )","",q)
    force = bool(re.search(r"\b(?:right now|now|currently|at the moment|again|live)\b", q))
    q = " ".join(re.sub(r"\b(?:right now|now|currently|at the moment|again|live)\b","",q).split())
    if prior and q in ("what about", "how about", "check", "look", "and", "how many", "count them", "refresh", "what about them", "how many are there") and (force or q in ("refresh","how many","how many are there")):
        key = prior.get("topic","person")
        if force and prior.get("kind") and q not in ("how many","count them","how many are there"):
            return prior["kind"],prior["keys"],True
        return ("count", [key], force or q=="refresh")
    if re.fullmatch(r"(?:what (?:can|do) you see|what can you see around you|describe (?:the |this )?(?:scene|room|image)|scene summary|what's visible)"+PLACE,q):
        return "scene", [], force
    if q in ("is the room empty","is this room empty","is the classroom empty"):
        return "empty", ["person"], force
    m = re.fullmatch(r"(?:are there|do you see|can you see) (more|fewer|less) "+ITEM+" than "+ITEM+PLACE,q)
    if m:
        return ("more" if m[1]=="more" else "fewer"), [WORDS[m[2]],WORDS[m[3]]], force
    if prior:
        m = re.fullmatch(r"(?:what about |how about |and )(?:the )?"+ITEM+PLACE,q)
        if m:
            return "count",[WORDS[m[1]]],force
    m = re.fullmatch(r"(?:how many |count (?:the )?|give me (?:the )?number of )"+ITEM+PLACE+TAIL+PLACE,q)
    if m:
        return "count",[WORDS[m[1]]],force
    m = re.fullmatch(r"(?:is there|are there|is|are|do you see|can you see) (?:any |a |an )?"+ITEM+PLACE,q)
    if m:
        return "presence",[WORDS[m[1]]],force
    if room_info.intent(text)=="current" or q in ("what is the occupancy", "what is the people count", "how many are in the room"):
        return "count",["person"],force


def request(force):
    address = Path(os.environ.get("XDG_RUNTIME_DIR",f"/run/user/{os.getuid()}"))/"jarvis-vision/count.sock"
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(address))
        sock.sendall(b"fresh\n" if force else b"auto\n")
        with sock.makefile("rb") as f:
            obs = json.loads(f.readline(8192))
    if not valid(obs) or time.time()-obs["at"]>15:
        raise ValueError("bad observation")
    return obs


def saved(path):
    m = json.loads(path.read_text())
    at = datetime.fromisoformat(m["captured_at"])
    if not at.tzinfo or not isinstance(m["detections"],list):
        raise ValueError("bad capture")
    counts = {k:0 for k in m["prompts"] if k in NAMES}
    for det in m["detections"]:
        if det["prompt"] in counts:
            counts[det["prompt"]] += 1
    obs = {"at":at.timestamp(),"counts":counts}
    if not valid(obs):
        raise ValueError("bad saved observation")
    return obs


def history(intent):
    try:
        return room_info.answer(intent,fetch=local_day)
    except BAD:
        return room_info.answer(intent)


def local_day(_):
    day = datetime.now(ZONE).date().isoformat()
    points = []
    warnings = []
    for path in (ROOT/"runs").glob(day+"_*"+"/manifest.json"):
        try:
            obs = saved(path)
            points.append(dict(time=datetime.fromtimestamp(obs["at"],ZONE).isoformat(),
                               count=obs["counts"]["person"],source="capture",run_id=path.parent.name))
        except BAD:
            warnings.append("missing")
    if not points:
        return room_info.fetch_json("/api/occupancy")
    return dict(day=day,timezone=ZONE.key,observations=points,warnings=warnings)


def ago(seconds):
    for unit,n in (("day",86400),("hour",3600),("minute",60),("second",1)):
        if seconds >= n:
            value = int(seconds/n)
            return f"{value} {unit}{'s' if value!=1 else ''} ago"
    return "a moment ago"


def describe(kind, keys, counts):
    def number(key):
        n = counts[key]
        return f"{n} {key if n==1 else NAMES[key]}"
    if kind=="scene":
        top = sorted((k for k in counts if counts[k] and k in NAMES),
                     key=lambda k:(k!="person",-counts[k]))[:3]
        if not top:
            return "I couldn't detect any familiar objects."
        labels = [number(k) for k in top]
        return "I spotted " + (", ".join(labels[:-1])+" and " if len(labels)>1 else "") + labels[-1]+"."
    key = keys[0]
    n = counts[key]
    if kind in ("more","fewer"):
        other = counts[keys[1]]
        prefix = "Yes" if (n>other if kind=="more" else n<other) else "No"
        return f"{prefix}, I counted {number(key)} and {number(keys[1])}."
    if kind in ("empty","presence"):
        if not n:
            return "I didn't spot anyone." if key=="person" else f"I didn't spot any {NAMES[key]}."
        return ("No" if kind=="empty" else "Yes")+f", I spotted {number(key)}."
    if not n:
        return "I didn't spot anyone." if key=="person" else f"I didn't spot any {NAMES[key]}."
    return f"I counted {'about ' if n>=5 else ''}{number(key)}."


def answer(query, prior=None, recorded=False):
    kind,keys,force = query
    obs = prior
    failed = False
    if recorded:
        obs = None
    elif force or not prior or time.time()-prior["at"]>=60 or not set(keys)<=prior["counts"].keys() or prior.get("fallback") or (time.time()-prior["at"]>=10 and kind in ("presence","empty")):
        try:
            obs = request(force)
        except BAD:
            failed = True
    if recorded or failed:
        try:
            archived = saved(ROOT/"latest/manifest.json")
            if set(keys)<=archived["counts"].keys() and (not obs or archived["at"]>obs["at"] or not set(keys)<=obs["counts"].keys()):
                obs = archived
        except BAD:
            pass
    if not obs or not set(keys)<=obs["counts"].keys():
        return "I couldn't find a saved count." if recorded else "I can't check the room right now."
    obs = dict(obs,kind=kind,keys=keys,topic=keys[0] if keys else "person",fallback=failed or recorded)
    path = context()
    if path:
        try:
            path.write_text(json.dumps(obs))
        except OSError:
            pass
    age = time.time()-obs["at"]
    result = describe(kind,keys,obs["counts"])
    if failed or recorded or age>=10:
        prefix = "I couldn't refresh. " if failed else ""
        return prefix + result + f" That was {ago(age)}."
    return result


def room_answer(intent):
    if intent == "current":
        return answer(("count",["person"],False),previous())
    if intent in ("peak","busiest","analyzed"):
        return history(intent)
    return room_info.answer(intent)


def route(text):
    prior = previous()
    from jarvis.assistant import headcount
    past = headcount.lookup(text, prior, context(), ROOT, ZONE, saved)
    if past is not None:
        return past
    query = parse(text,prior)
    historical = room_info.intent(text)
    if historical == "current" and re.search(r"\b(?:last recorded|latest|saved)\b",text,re.I):
        return answer(("count",["person"],False),recorded=True)
    if historical and (not query or not query[2]):
        if historical != "current" and prior:
            try:
                context().unlink(missing_ok=True)
            except OSError:
                pass
        return None
    if query:
        return answer(query,prior)
    if prior:
        try:
            context().unlink(missing_ok=True)
        except OSError:
            pass
    return None

