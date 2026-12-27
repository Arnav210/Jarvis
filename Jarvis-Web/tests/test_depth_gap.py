"""Depth-gap endpoint and Depth checker page checks using synthetic captures and metric-depth artifacts."""
import colorsys
import importlib.util
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from jarvis.vision.object_gap import camera_intrinsics  # noqa: E402

spec = importlib.util.spec_from_file_location(
    'depth_gap_test_server', Path(__file__).resolve().parents[1] / 'backend' / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class DepthGapEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        server.RUNS_DIR = self.root / 'runs'
        self.run = server.RUNS_DIR / 'synthetic'
        masks = self.run / 'raw_masks'
        masks.mkdir(parents=True)
        Image.new('RGB', (100, 80)).save(self.run / 'original.png')
        first, second = Image.new('L', (100, 80)), Image.new('L', (100, 80))
        first.paste(255, (10, 10, 30, 70))
        second.paste(255, (40, 10, 60, 70))
        first.save(masks / 'person_0.png')
        second.save(masks / 'phone_0.png')
        manifest = {'saved_original': 'original.png', 'detections': [
            {'prompt': 'person', 'index': 0, 'score': .9, 'box': [10, 10, 30, 70],
             'raw_mask': 'raw_masks/person_0.png'},
            {'prompt': 'phone', 'index': 0, 'score': .8, 'box': [40, 10, 60, 70],
             'raw_mask': 'raw_masks/phone_0.png'}]}
        (self.run / 'manifest.json').write_text(json.dumps(manifest))
        intrinsics = camera_intrinsics(100, 80, 90)
        with (self.run / 'depth_gap.npz').open('wb') as stream:
            np.savez_compressed(stream, depth=np.full((80, 100), 2, dtype=np.float32),
                                intrinsics=intrinsics, diagonal_fov_degrees=90.)

    def test_selected_masks_return_surface_gap(self):
        result = server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        focal = camera_intrinsics(100, 80, 90)[0, 0]
        self.assertAlmostEqual(result['gap_m'], 26 / focal, places=5)
        self.assertEqual([item['category'] for item in result['objects']], ['person', 'phone'])
        self.assertTrue(result['estimate'])
        self.assertEqual(result['diagonal_fov_degrees'], 90)

    def test_pair_must_contain_two_distinct_detections(self):
        with self.assertRaises(HTTPException) as error:
            server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 0]))
        self.assertEqual(error.exception.status_code, 400)

    def test_missing_depth_artifact_is_reported(self):
        (self.run / 'depth_gap.npz').unlink()
        with self.assertRaises(HTTPException) as error:
            server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        self.assertEqual(error.exception.status_code, 409)

    def test_corrupt_depth_artifact_is_reported(self):
        with patch('numpy.load', side_effect=zipfile.BadZipFile('corrupt archive')):
            with self.assertRaises(HTTPException) as error:
                server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1]))
        self.assertEqual(error.exception.status_code, 409)

    def test_each_pair_of_three_picks_uses_the_same_endpoint(self):
        third = Image.new('L', (100, 80))
        third.paste(255, (75, 10, 95, 70))
        third.save(self.run / 'raw_masks/person_1.png')
        manifest = json.loads((self.run / 'manifest.json').read_text())
        manifest['detections'].append({'prompt': 'person', 'index': 1, 'score': .7, 'box': [75, 10, 95, 70],
                                       'raw_mask': 'raw_masks/person_1.png'})
        (self.run / 'manifest.json').write_text(json.dumps(manifest))
        gaps = {pair: server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=list(pair)))['gap_m']
                for pair in itertools.combinations(range(3), 2)}
        self.assertEqual(len(gaps), 3)
        self.assertLess(gaps[0, 1], gaps[0, 2])
        self.assertLess(gaps[1, 2], gaps[0, 2])
        # The endpoint itself still measures exactly one pair.
        with self.assertRaises(HTTPException) as error:
            server.measure_depth_gap('synthetic', server.DepthGapRequest(detection_ids=[0, 1, 2]))
        self.assertEqual(error.exception.status_code, 400)


@unittest.skipUnless(shutil.which('node'), 'Node.js is not installed')
class DepthPickPageTests(unittest.TestCase):
    """Runs the Depth checker functions from app.js in Node, without a browser or a server."""
    FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'
    # Stand-ins for the page: one capture with seven people, and a fetch that answers when told to.
    PAGE = """
let gapDetectionIds=[],gapResults=[],gapError='',gapPending=false,gapTicket=0,gapClickTicket=0,gapHoverPair=null;
const inspectionData={run_id:'synthetic',detections:[0,1,2,3,4,5,6].map(id=>({id,mask_available:true}))};
const selectedRun=()=>({folder:'synthetic'});
function clearGapPair() {gapDetectionIds=[];gapResults=[];gapError='';gapPending=false;gapHoverPair=null;gapTicket++;gapClickTicket++;}
function renderGapTool() {} function renderDepthChecker() {}
const requests=[];
const fetch=(url,options)=>new Promise(resolve=>requests.push({url,ids:JSON.parse(options.body).detection_ids,
  answer:(status,data)=>resolve({ok:status===200,status,json:async()=>data})}));
const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
const state=()=>({picks:gapDetectionIds,results:gapResults,error:gapError,pending:gapPending});
"""

    def run_page(self, script):
        """Run app.js's own code with the stand-ins above and return what the script passes to out()."""
        source = (self.FRONTEND / 'app.js').read_text()

        def section(start, end):
            return source[source.index(start):source.index(end)]
        code = section('// ---- Depth checker settings', 'function renderGapTool() {')
        code += section('function toggleGapObject(id) {', 'function renderDepthChecker() {')
        code += section('function boxCenter(item) {', 'function renderDepthOverlay() {')
        program = f'{self.PAGE}\n{code}\nconst out=value=>console.log(JSON.stringify(value));\n(async()=>{{{script}}})();'
        result = subprocess.run(['node', '-e', program], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def shades(self):
        colors = self.run_page('out(Array.from({length:MAX_PICKS},(_,index)=>pickColor(index+1)))')
        return [tuple(map(int, re.fullmatch(r'hsl\((\d+) (\d+)% (\d+)%\)', color).groups())) for color in colors]

    def test_each_pick_is_five_percent_further_from_the_base_color(self):
        base, step = self.run_page('out([PICK_BASE,PICK_STEP])')
        self.assertEqual(step, .05)
        shades = self.shades()
        self.assertEqual(shades[0], (base['hue'], base['saturation'], base['lightness']))
        for index, shade in enumerate(shades):  # 0%, 5%, 10%, 15%, 20% of the color wheel
            shift = abs(shade[0] - base['hue']) % 360
            self.assertEqual(min(shift, 360 - shift), round(360 * .05 * index))
            self.assertEqual(shade[1:], shades[0][1:])
        self.assertEqual(len(set(shades)), len(shades))

    def test_bubble_numbers_stay_readable_on_every_shade(self):
        def luminance(rgb):
            linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
            return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]

        ink = re.search(r'--pick-ink:#([0-9a-f]{6})', (self.FRONTEND / 'style.css').read_text()).group(1)
        dark = luminance([int(ink[i:i + 2], 16) / 255 for i in (0, 2, 4)])
        for hue, saturation, lightness in self.shades():
            light = luminance(colorsys.hls_to_rgb(hue / 360, lightness / 100, saturation / 100))
            # 4.5 to 1 is the WCAG AA minimum for normal text.
            self.assertGreaterEqual((light + .05) / (dark + .05), 4.5, hue)

    def test_pick_limit_keeps_the_first_picks_and_explains_why(self):
        result = self.run_page("""
          for(const id of [0,1,2,3,4])toggleGapObject(id);const full=state();
          toggleGapObject(5);const refused=state();
          toggleGapObject(2);toggleGapObject(5);out({max:MAX_PICKS,full,refused,swapped:state()});""")
        self.assertEqual(result['max'], 5)
        self.assertEqual(result['full']['picks'], [0, 1, 2, 3, 4])
        self.assertEqual(result['refused']['picks'], [0, 1, 2, 3, 4])
        self.assertIn('Only 5', result['refused']['error'])
        self.assertEqual(result['swapped']['picks'], [0, 1, 3, 4, 5])
        self.assertEqual(result['swapped']['error'], '')

    def test_every_pair_is_measured_once_and_one_failure_does_not_hide_the_rest(self):
        result = self.run_page("""
          for(const id of [0,2,4])toggleGapObject(id);const done=measureGap();
          await settle();const atOnce=requests.length;
          requests[0].answer(200,{gap_m:2.31});await settle();
          requests[1].answer(409,{detail:'Too few depth pixels'});await settle();
          requests[2].answer(200,{gap_m:.4});await done;
          out({atOnce,asked:requests.map(r=>r.ids),url:requests[0].url,labels:[gapAmount(2.31),gapAmount(.4)],...state()});""")
        self.assertEqual(result['atOnce'], 1)
        self.assertEqual(result['asked'], [[0, 2], [0, 4], [2, 4]])
        self.assertEqual(result['url'], '/api/depth-gap/synthetic')
        self.assertEqual(result['results'], [{'gap_m': 2.31, 'pair': [0, 2]}, {'pair': [0, 4], 'error': 'Too few depth pixels'},
                                             {'gap_m': .4, 'pair': [2, 4]}])
        self.assertEqual((result['error'], result['pending']), ('', False))
        self.assertEqual(result['labels'], ['2.31 m', '40.0 cm'])

    def test_two_picks_send_one_request_and_five_picks_make_ten_pairs(self):
        result = self.run_page("""
          toggleGapObject(3);toggleGapObject(1);const done=measureGap();await settle();
          requests[0].answer(200,{gap_m:1});await done;
          out({asked:requests.map(r=>r.ids),pairs:pickPairs([0,1,2,3,4]).length,...state()});""")
        self.assertEqual(result['asked'], [[3, 1]])
        self.assertEqual(result['results'], [{'gap_m': 1, 'pair': [3, 1]}])
        self.assertEqual(result['pairs'], 10)

    def test_late_results_are_ignored_after_the_picks_change(self):
        result = self.run_page("""
          for(const id of [0,1,2])toggleGapObject(id);const done=measureGap();await settle();
          toggleGapObject(2);requests[0].answer(200,{gap_m:9});await done;
          out({sent:requests.length,...state()});""")
        self.assertEqual(result, {'sent': 1, 'picks': [0, 1], 'results': [], 'error': '', 'pending': False})

    def test_bubbles_of_overlapping_people_do_not_cover_each_other(self):
        spots, radius = self.run_page("""
          const same=Array.from({length:MAX_PICKS},()=>({box:[100,100,200,300]}));
          out([bubblePositions(same,640,1),BUBBLE_RADIUS]);""")
        for first, second in itertools.combinations(spots, 2):
            distance = ((first['x'] - second['x']) ** 2 + (first['y'] - second['y']) ** 2) ** .5
            self.assertGreaterEqual(distance, 2 * radius)


if __name__ == '__main__':
    unittest.main()
