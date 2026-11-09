import unittest
from unittest.mock import patch
from jarvis.ui import jarvis_spotify_panel as panel
from jarvis.ui import jarvis_console_layout as layout
from jarvis.assistant import jarvis_assistant as assistant

class SpotifyTests(unittest.TestCase):
    def test_read_only_status_and_display(self):
        status={'stopped':False,'paused':False,'track':{'name':'Song','artist_names':['Artist'],'position':12000,'duration':180000}}
        with patch.object(panel,'request_json',return_value=(200,status)) as request:
            data=panel.snapshot()
        request.assert_called_once_with(panel.PLAYER_API+'/status',timeout=.5)
        self.assertEqual((data['state'],data['elapsed'],data['duration']),('playing',12,180))
        self.assertTrue(any('SPOTIFY' in line for line,_ in layout.music_lines(data,49)))
        status['paused']=True
        with patch.object(panel,'request_json',return_value=(200,status)):
            self.assertEqual(panel.snapshot()['state'],'paused')
    def test_stopped_offline_and_bad_responses(self):
        for payload,state in [({'stopped':True},'stopped'),({'track':None},'stopped'),([], 'unavailable')]:
            with patch.object(panel,'request_json',return_value=(200,payload)):
                self.assertEqual(panel.snapshot(),{'state':state})
        with patch.object(panel,'request_json',side_effect=panel.SpotifyError('offline')):
            self.assertEqual(panel.snapshot(),{'state':'unavailable'})
        with patch.object(panel,'request_json',return_value=(200,{'track':{'position':'NaN','duration':None}})):
            data=panel.snapshot()
        self.assertEqual((data['elapsed'],data['duration']),(0,0))
    def test_voice_music_commands_route_only_to_spotify(self):
        for text,call in [('play a test song',('play','a test song')),('pause music',('pause',)),('stop music',('pause',)),('resume music',('resume',)),('what is playing',('now-playing',))]:
            with patch.object(assistant,'load_state',return_value={}),patch.object(assistant,'spotify_command') as spotify,patch.object(assistant,'speak'),patch.object(assistant,'status_emit'):
                assistant.route(text)
                spotify.assert_called_once_with(*call)

if __name__=='__main__':unittest.main()
