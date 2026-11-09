"""Read-only, bounded telemetry from Spotify Connect."""
import math
import threading
from jarvis.music.jarvis_spotify import PLAYER_API,SpotifyError,request_json

def seconds(value):
    try:
        value=float(value)
        return max(0,value) if math.isfinite(value) else 0
    except (ValueError,TypeError):return 0

def clean(value):
    return ' '.join(''.join(c for c in str(value) if c.isprintable() or c.isspace()).split())

def snapshot():
    """GET only; never start a service or change playback."""
    try:
        _,status=request_json(PLAYER_API+'/status',timeout=.5)
        if not isinstance(status,dict):return {'state':'unavailable'}
        if status.get('stopped'):return {'state':'stopped'}
        track=status.get('track')
        if not isinstance(track,dict):return {'state':'stopped'}
        artists=track.get('artist_names',[])
        if isinstance(artists,list):artists=', '.join(str(x) for x in artists)
        return {'state':'paused' if status.get('paused') else 'playing','title':clean(track.get('name','Unknown track')),'artist':clean(artists or 'Unknown artist'),'elapsed':seconds(track.get('position',0))/1000,'duration':seconds(track.get('duration',0))/1000}
    except (SpotifyError,OSError,ValueError,TypeError):return {'state':'unavailable'}

class MusicMonitor:
    def __init__(self):
        self.data={'state':'checking'}
        self.stop_event=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def run(self):
        while not self.stop_event.is_set():
            self.data=snapshot()
            self.stop_event.wait(.6)
    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=1)
