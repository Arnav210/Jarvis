"""Look up past room occupancy using saved capture metadata only."""
import calendar
from datetime import datetime, timedelta
import json
import re

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
NUM = {s:i for i,s in enumerate(ONES)}
for tens, word in enumerate(("twenty","thirty","forty","fifty"),2):
    NUM[word] = tens*10
    for i in range(1,10):
        NUM[word+" "+ONES[i]] = tens*10+i
DAYS = [s.lower() for s in calendar.day_name]
MONTHS = [s.lower() for s in calendar.month_name][1:]
ROOM = r"(?: (?:in (?:the |our |this )?(?:classroom|room|class)|here|there|present))?"
QUESTION = re.compile(
    r"(?:how many (?:people|persons|students|kids)(?: (?:were|are|did you (?:see|count)|were there|are there))?"
    + ROOM + r"|what(?: was| is|'s) (?:the )?(?:(?:room|classroom) )?(?:occupancy|head ?count|people count))"
    r"(?: (.*))?$")
FOLLOW = re.compile(r"(?:what about|how about|and|what was it|how many|what about at) (.+)")


def clock(s):
    s = re.sub(r"\b([ap]) m\b",r"\1m",s)
    s = re.sub(r"\bo'?clock\b","",s).strip()
    if s in ("noon","midday","midnight"):
        return [0 if s=="midnight" else 720]
    mer = re.search(r"([ap]m)$",s)
    if mer:
        s = s[:mer.start()].strip()
    digits = re.fullmatch(r"(\d{1,2})(?:[: ]?(\d\d))?",s)
    if digits:
        h,m = int(digits[1]),int(digits[2] or 0)
    else:
        hour,_,minute = s.partition(" ")
        h = NUM.get(hour,-1)
        m = NUM.get(re.sub(r"^(?:oh|o) ","",minute),-1) if minute else 0
    if not (0<=h<24 and 0<=m<60):
        return []
    if mer:
        if not 1<=h<=12:
            return []
        return [(h%12 + (12 if mer[1]=="pm" else 0))*60+m]
    if 1<=h<=12 and not s.startswith("0"):
        return [(h%12)*60+m,(h%12+12)*60+m]
    return [h*60+m]


def date_part(s,today,default):
    pattern = (r"\b(?:on )?(today|yesterday|(?:last )?(?:"+"|".join(DAYS)+
               r")|(?:"+"|".join(MONTHS)+r") \d{1,2}(?:st|nd|rd|th)?(?: \d{4})?)\b")
    match = re.search(pattern,s)
    if not match:
        return default,s
    word = match[1]
    if word in ("today","yesterday"):
        day = today-timedelta(days=int(word=="yesterday"))
    elif word.split()[-1] in DAYS:
        delta=(today.weekday()-DAYS.index(word.split()[-1]))%7
        day=today-timedelta(days=delta or (7 if word.startswith("last ") else 0))
    else:
        parts=word.split()
        year=int(parts[2]) if len(parts)==3 else today.year
        day=today.replace(year=year,month=1+MONTHS.index(parts[0]),day=int(re.match(r"\d+",parts[1])[0]))
    return day," ".join((s[:match.start()]+" "+s[match.end():]).split())


def label(minutes):
    return f"{minutes//60%12 or 12}:{minutes%60:02d} {'AM' if minutes<720 else 'PM'}"


def lookup(text, prior, context, root, zone, saved, now=None):
    now=now or datetime.now(zone)
    today=now.date()
    path=context.with_name("headcount.json") if context else None
    memo={}
    if path:
        try:
            memo=json.loads(path.read_text())
        except (ValueError,OSError):
            pass
    q=" ".join(re.sub(r"[^a-z0-9:' ]"," ",text.lower().replace("’","'")).split())
    q=re.sub(r"^(?:(?:hey )?jarvis |(?:can|could|would) you |please |tell me )+","",q)
    q=re.sub(r" (?:please|jarvis)$","",q)
    front = re.fullmatch(r"(?:at|around) (.+?) (how many .+|what was .+)",q)
    if front:
        q = front[2]+" at "+front[1]
    direct=QUESTION.fullmatch(q)
    follow=FOLLOW.fullmatch(q) if memo or (prior and prior.get("topic")=="person") else None
    if direct:
        s=direct[1] or ""
        if not s and not re.search(r"\b(?:were|was|did)\b",q):
            if path:
                path.unlink(missing_ok=True)
            return None
    elif follow:
        s=follow[1]
    elif "pending" in memo and (clock(q) or q in ("am","pm","a m","p m")):
        s=q
    else:
        return None
    try:
        default=today if direct or not memo else today.fromisoformat(memo["day"])
        day,s=date_part(s,today,default)
    except (ValueError,KeyError):
        return "I couldn't read that date. Which day did you mean?"
    if memo.get("pending") and s in ("am","pm","a m","p m"):
        s=memo["pending"]+" "+s
    s=re.sub(r"^(?:at|around|about|near|by) ","",s)
    if not s and not direct and memo.get("time"):
        s=memo["time"]
    if s in ("now","right now","currently","at the peak","at its peak","at its busiest","at the busiest"):
        return None
    if direct and not s and not re.search(r"\b(?:were|was|did|yesterday|today)\b",q):
        return None
    choices=clock(s)
    relative=re.fullmatch(r"(\d+|[a-z]+) (minutes?|hours?) ago",s)
    if relative:
        n=int(relative[1]) if relative[1].isdigit() else NUM.get(relative[1],-1)
        if 0<=n<=1440:
            at=now-timedelta(minutes=n*(60 if relative[2].startswith("hour") else 1))
            day=at.date()
            choices=[at.hour*60+at.minute]
    if not choices and s and not direct:
        return None
    if not choices and s and not re.search(r"\b(?:at|around|ago|yesterday|today|noon|midnight)\b|\d:",q):
        return None
    def remember(**fields):
        if path:
            try:
                path.write_text(json.dumps(dict(day=day.isoformat(),**fields)))
            except OSError:
                pass
    if not choices:
        remember(pending="")
        return "What time should I check? Try ten thirty AM."
    dateword="today" if day==today else day.strftime("on %A, %B %-d")
    points={}
    for file in (root/"runs").glob(day.isoformat()+"_*/manifest.json"):
        try:
            obs=saved(file)
            stamp=datetime.fromtimestamp(obs["at"],zone)
            if stamp.date()==day and stamp<=now:
                points[stamp.hour*60+stamp.minute]=obs["counts"]["person"]
        except (OSError,ValueError,TypeError,KeyError,OverflowError,AttributeError):
            continue
    available=[t for t in choices if any(abs(k-t)<=5 for k in points)]
    if len(available)>1:
        remember(pending=s)
        return f"Did you mean {label(choices[0])} or {label(choices[1])}?"
    if not available:
        remember(time=s)
        if not points:
            return f"I don't have any saved room counts for {day.strftime('%B %-d')}."
        return "I don't have a saved count within five minutes of that time."
    t=available[0]
    remember(time=label(t).lower())
    if day==today and t>now.hour*60+now.minute:
        return "That time hasn't come yet today."
    distance=min(abs(k-t) for k in points)
    def phrase(k):
        n=points[k]
        return f"{n} {'person' if n==1 else 'people'} at {label(k)}"
    matches=[phrase(k) for k in sorted(points) if abs(k-t)==distance]
    prefix="The closest estimates were " if len(matches)>1 else ("The closest estimate was " if distance else "The estimate was ")
    return prefix+" and ".join(matches)+" "+dateword+"."

