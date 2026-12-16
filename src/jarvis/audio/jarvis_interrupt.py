#!/usr/bin/env python3
"""Pause only this turn's player. Hand verified corrections back to the wake loop."""
from collections import deque
from difflib import SequenceMatcher
from pathlib import Path
import io
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
import urllib.request
import wave

import numpy as np

RATE = 16000
SAMPLES = 640  # 40 ms
CUE = re.compile(r"^(?:(?:hey )?jarvis |actually |wait |hold on |no i (?:meant|mean|said) |"
                 r"no (?:instead|please) |sorry i meant |correction |instead |let me (?:clarify|finish) |"
                 r"can you (?:just|please) |(?:make|keep) (?:it|that) (?:shorter|simpler|brief)|"
                 r"just (?:give|tell|show) me |skip (?:ahead|that)|stop )")
STOP = re.compile(r"(?:(?:hey )?jarvis )?(?:please )?(?:stop(?: talking| speaking| listening)?|"
                  r"be quiet|quiet|shut up|never mind|nevermind|cancel(?: that| it| this)?|"
                  r"that's all|that is all|goodbye)(?: please| jarvis)?")
WAIT = re.compile(r"(?:(?:hey )?jarvis )?(?:wait(?: a second)?|hold on|actually|no|"
                  r"one second|let me finish|pause|jarvis|hey jarvis)(?: please| jarvis)?")

def words(text):
    return " ".join(re.findall(r"[a-z0-9']+",text.lower().replace("’","'")))

def decide(transcript, reply):
    phrase, response = words(transcript), words(reply)
    if not phrase or f" {phrase} " in f" {response} ":
        return "resume"
    if STOP.fullmatch(phrase):
        return "stop"
    if WAIT.fullmatch(phrase):
        return "wait"
    if not CUE.match(phrase) or len(phrase.split()) < 2:
        return "resume"
    overlap = SequenceMatcher(None,phrase.split(),response.split()).get_matching_blocks()
    if sum(m.size for m in overlap) >= .8 * len(phrase.split()):
        return "resume"
    return "redirect"

def reference(path):
    with wave.open(str(path),"rb") as f:
        if f.getsampwidth()!=2:
            return np.empty(0)
        pcm=np.frombuffer(f.readframes(f.getnframes()),dtype="<i2")
        pcm=pcm.reshape(-1,f.getnchannels()).mean(axis=1)
        return np.interp(np.arange(0,len(pcm),f.getframerate()/RATE),np.arange(len(pcm)),pcm)

def echo(frame, ref, position):
    # Compare to the last part of the known reply, allowing for speaker delay.
    start=max(0, int((position-1.25)*RATE))
    seg=ref[start:int((position+.18)*RATE):4]
    x=frame[::4].astype(float)
    x-=x.mean()
    if len(seg)<len(x) or x@x<1:
        return False
    power=np.cumsum(np.r_[0.,seg*seg])
    energy=power[len(x):]-power[:-len(x)]
    scores=np.correlate(seg,x,"valid")
    return bool(np.any(scores*scores > .48**2*(x@x)*np.maximum(1,energy)))

def wave_bytes(frames):
    out=io.BytesIO()
    with wave.open(out,"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE",""))
        wav.writeframes(b"".join(frames))
    return out.getvalue()

def recognize(audio):
    # Use the normal speech router and its local fallback, without logging audio.
    url=os.environ.get("JARVIS_STT_URL","http://127.0.0.1:8178/inference")
    boundary=os.urandom(16).hex()
    fields=[b'Content-Disposition: form-data; name="file"; filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'+audio]
    for k,v in (("response_format","json"),("language","en"),("temperature","0.0"),("vad","true")):
        fields.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}'.encode())
    mark=b"--"+boundary.encode()
    data=b"".join(mark+b"\r\n"+f+b"\r\n" for f in fields)+mark+b"--\r\n"
    req=urllib.request.Request(url,data,{"Content-Type":"multipart/form-data; boundary="+boundary})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=5) as r:
        return json.load(r)["text"].strip()

def frames(mic,player):
    buf=bytearray()
    while player.poll() is None and mic.poll() is None:
        if not select.select([mic.stdout],[],[],.2)[0]:
            yield None
            continue
        part=os.read(mic.stdout.fileno(),2*SAMPLES-len(buf))
        if not part:
            break
        buf.extend(part)
        if len(buf)==2*SAMPLES:
            yield bytes(buf)
            buf.clear()

def monitor(player, stream, ref, reply, folder):
    started=time.monotonic()
    threshold=float(os.getenv("JARVIS_INTERRUPT_RMS",os.getenv("JARVIS_COMMAND_RMS_THRESHOLD","450")))
    recent=deque(maxlen=8)
    hits=deque(maxlen=5)
    paused=None
    ignore=0
    for raw in stream:
        now=time.monotonic()
        if paused is not None and now-paused>9:
            return False
        if raw is None or now<ignore:
            continue
        frame=np.frombuffer(raw,dtype="<i2").astype(float)
        level=np.sqrt(np.mean(frame*frame))
        voiced=level>=threshold
        if voiced and (paused is None or now-paused<.55):
            voiced=not echo(frame,ref,(paused if paused is not None else now)-started)
        if paused is None:
            recent.append(raw)
            hits.append(voiced)
            if sum(hits)<4:
                continue
            player.send_signal(signal.SIGSTOP)
            paused=now
            captured=list(recent)
            silence=0
            continue
        captured.append(raw)
        silence=0 if voiced else silence+1
        if silence<12 and len(captured)<200:
            continue
        audio=wave_bytes(captured)
        try:
            text=recognize(audio)
            action=decide(text,reply)
        except Exception:
            action="resume"
        if action!="resume":
            if action=="redirect":
                (folder/"next.wav").write_bytes(audio)
                (folder/"next.txt").write_text(text)
            (folder/"action").write_text(action)
            return True
        player.send_signal(signal.SIGCONT)
        started+=time.monotonic()-paused
        paused=None
        recent.clear()
        hits.clear()
        ignore=time.monotonic()+.25
    return False

def finish(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        proc.send_signal(signal.SIGCONT)
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

def open_mic():
    return subprocess.Popen(["arecord","-q","--device",os.environ.get("JARVIS_MIC_DEVICE","pipewire"),
                "-f","S16_LE","-r","16000","-c","1","-t","raw","--period-time=40000","--buffer-time=160000"],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)

def main():
    folder=Path(os.environ["JARVIS_INTERRUPT_DIR"])
    if (folder/"action").exists():
        return 0
    (folder/"playing").touch()
    path=sys.argv[1]
    reply=sys.argv[2]
    player=mic=None
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    try:
        try:
            ref=reference(path)
            mic=open_mic()
        except (OSError,wave.Error,ValueError):
            mic=None
        player=subprocess.Popen(["pw-play","--latency",os.getenv("JARVIS_INTERRUPT_LATENCY","60ms"),path])
        try:
            from jarvis_stream import playback_started
            playback_started()
        except Exception as exc:
            print("Playback status:", type(exc).__name__, file=sys.stderr)
        if mic:
            try:
                if monitor(player,frames(mic,player),ref,reply,folder):
                    return 0
            finally:
                if not (folder/"action").exists():
                    player.send_signal(signal.SIGCONT)
        return player.wait()
    finally:
        finish(mic)
        finish(player)

if __name__=="__main__":
    sys.exit(main())

