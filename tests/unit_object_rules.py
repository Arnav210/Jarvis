import ast
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from jarvis.vision import object_rules as rules

PACIFIC = ZoneInfo('America/Los_Angeles')


class ScheduledRulesTests(unittest.TestCase):
    def setUp(self):
        self.config = rules.load_config(ROOT / 'config/object-rules.json')

    def check(self, stamp, config=None):
        return rules.evaluate_rules(datetime.fromisoformat(stamp).replace(tzinfo=PACIFIC), config=config or self.config)[0]

    def test_every_period_start_end_and_passing_boundary_on_all_five_days(self):
        for offset in range(5):
            day = datetime(2026, 11, 2, tzinfo=PACIFIC) + timedelta(days=offset)
            for start, end, label in self.config['weekdays'][str(offset)]:
                begin = day.replace(hour=int(start[:2]), minute=int(start[3:]))
                finish = day.replace(hour=int(end[:2]), minute=int(end[3:]))
                for stamp, expected in [(begin-timedelta(microseconds=1),False), (begin,True), (finish-timedelta(microseconds=1),True), (finish,False)]:
                    with self.subTest(day=day.date(), period=label, stamp=stamp):
                        result = rules.evaluate_rules(stamp,config=self.config)[0]
                        self.assertEqual(result['active'],expected)
                        if expected:self.assertEqual(result['period'],label)

    def test_office_hours_lunch_breaks_staff_time_and_weekends_are_off(self):
        stamps=['2026-11-02T10:55','2026-11-02T11:02','2026-11-02T11:31',
                '2026-11-02T12:43','2026-11-02T13:12','2026-11-02T15:35',
                '2026-11-04T08:35','2026-11-04T09:30','2026-11-04T11:38',
                '2026-11-04T11:48','2026-11-04T12:57','2026-11-04T13:27',
                '2026-10-31T09:40','2026-11-01T09:40']
        for stamp in stamps:
            with self.subTest(stamp=stamp):self.assertFalse(self.check(stamp)['active'])

    def test_wednesday_matches_supplied_late_start_schedule(self):
        self.assertFalse(self.check('2026-11-04T09:34')['active'])
        self.assertTrue(self.check('2026-11-04T09:35')['active'])
        self.assertEqual(self.check('2026-11-04T11:53')['period'],'Period 3')
        self.assertEqual(self.check('2026-11-04T14:36')['period'],'Period 5')

    def test_utc_captures_follow_pacific_across_daylight_saving_change(self):
        for stamp in ['2026-10-28T16:35:00+00:00','2026-11-04T17:35:00+00:00']:
            result=rules.evaluate_rules(datetime.fromisoformat(stamp),config=self.config)[0]
            self.assertTrue(result['active']);self.assertEqual(result['period'],'Period 1')
        self.assertFalse(rules.evaluate_rules(datetime.fromisoformat('2026-11-04T16:35:00+00:00'),config=self.config)[0]['active'])

    def test_delayed_processing_uses_capture_time_and_preserves_schedule_snapshot(self):
        checks=rules.evaluate_rules(datetime(2026,11,2,9,0,tzinfo=PACIFIC),config=self.config)
        self.assertTrue(checks[0]['active'])
        result=rules.complete_checks(checks,[dict(prompt='loose sheets of paper',score=.9)])
        self.assertEqual(result[0]['captured_local'],checks[0]['captured_local'])
        self.assertEqual(result[0]['schedule_digest'],checks[0]['schedule_digest'])
        self.assertEqual(result[0]['status'],'flagged')

    def test_old_captures_are_not_retroactively_flagged(self):
        result=self.check('2026-10-27T09:00')
        self.assertFalse(result['active']);self.assertEqual(result['reason'],'before_activation')

    def test_special_day_override_can_disable_or_replace_periods(self):
        config=deepcopy(self.config);config['date_overrides']['2026-11-02']=[]
        self.assertFalse(self.check('2026-11-02T09:00',config)['active'])
        config['date_overrides']['2026-11-02']=[['10:00','10:30','Special class']]
        self.assertEqual(self.check('2026-11-02T10:05',config)['period'],'Special class')

    def test_settings_changes_are_read_without_rewriting_or_reloading_python(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'rules.json';path.write_text(json.dumps(self.config))
            captured=datetime(2026,11,2,9,0,tzinfo=PACIFIC)
            self.assertTrue(rules.evaluate_rules(captured,path=path)[0]['active'])
            self.config['enabled']=False;path.write_text(json.dumps(self.config))
            self.assertFalse(rules.evaluate_rules(captured,path=path)[0]['active'])

    def test_malformed_or_missing_settings_are_unavailable_not_clear(self):
        for config in [[],{},dict(self.config,weekdays=[]),dict(self.config,rules=None),dict(self.config,enabled='false')]:
            with self.subTest(config=config):
                self.assertEqual(rules.evaluate_rules(datetime.now(PACIFIC),config=config)[0]['status'],'unavailable')
        self.assertEqual(rules.evaluate_rules(datetime.now(PACIFIC),path='/missing/rules.json')[0]['status'],'unavailable')
        self.assertEqual(rules.evaluate_rules(datetime(2026,11,2,9,0),config=self.config)[0]['status'],'unavailable')

    def test_threshold_and_invalid_scores_do_not_generate_false_flags(self):
        self.config["rules"][0]["min_score"] = .70
        checks=rules.evaluate_rules(datetime(2026,11,2,9,0,tzinfo=PACIFIC),config=self.config)
        detections=[dict(prompt='loose sheets of paper',score=value) for value in [.69,.70,float('nan'),float('inf'),'bad']]
        result=rules.complete_checks(checks,detections)[0]
        self.assertEqual(result['detection_count'],1);self.assertEqual(result['detection_ids'],[1])
        self.assertEqual(rules.complete_checks(checks,[])[0]['status'],'clear')
        inactive=rules.evaluate_rules(datetime(2026,11,2,12,50,tzinfo=PACIFIC),config=self.config)
        result=rules.complete_checks(inactive,detections)[0]
        self.assertEqual(result['status'],'inactive');self.assertIsNone(result['detection_count'])

    def test_paper_never_enters_designated_inventory_tracking(self):
        phone=dict(prompt='phone',score=.9)
        manifest=dict(scheduled_checks=[dict(prompt='loose sheets of paper')],detections=[phone,dict(prompt='loose sheets of paper',score=.95)])
        self.assertEqual(rules.inventory_detections(manifest),[phone])
        self.assertEqual(rules.inventory_detections(dict(detections=[phone])),[phone])


class SyntheticPipelineTests(unittest.TestCase):
    def test_cached_pipeline_changes_only_scheduled_prompt_and_records_inactive_state(self):
        try:
            import numpy as np
            from PIL import Image,ImageDraw
        except ImportError:
            self.skipTest("Run the synthetic image test in the SAM3 environment with Pillow and NumPy")
        source=ast.parse((ROOT/'src/jarvis/vision/sam3_process.py').read_text())
        funcs=[n for n in source.body if isinstance(n,ast.FunctionDef) and n.name in ('get_capture_timestamp','process_image')]
        base=next(ast.literal_eval(n.value) for n in source.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='prompts' for t in n.targets))
        seen=[]
        class Processor:
            def __init__(self,*args,**kwargs):pass
            def set_image(self,image):return {}
            def set_text_prompt(self,state,prompt):seen.append(prompt);return dict(masks=[],boxes=[],scores=[])
        config=rules.load_config(ROOT/'config/object-rules.json')
        scope=dict(Path=Path,ZoneInfo=ZoneInfo,datetime=datetime,timezone=timezone,re=re,shutil=shutil,os=os,json=json,
                   np=np,Image=Image,ImageDraw=ImageDraw,Sam3Processor=Processor,prompts=base,
                   evaluate_rules=lambda captured:rules.evaluate_rules(captured,config=config),complete_checks=rules.complete_checks)
        exec(compile(ast.Module(body=funcs,type_ignores=[]),'synthetic-sam3','exec'),scope)
        with tempfile.TemporaryDirectory() as folder,patch.object(Path,'home',return_value=Path(folder)),redirect_stdout(StringIO()):
            for stamp,active in [('2026-11-02_08-35-00_000001',True),('2026-11-02_12-43-00_000001',False),('2026-11-04_09-35-00_000001',True)]:
                image=Path(folder)/(stamp+'.jpg');Image.new('RGB',(80,60),'gray').save(image)
                seen.clear();scope['process_image'](image,object(),1008)
                manifest=json.loads((Path(folder)/'Jarvis/Masks/latest/manifest.json').read_text())
                self.assertEqual('loose sheets of paper' in seen,active)
                self.assertEqual(manifest['scheduled_checks'][0]['active'],active)
                self.assertEqual(manifest['prompts'],seen)
                self.assertEqual(manifest['scheduled_checks'][0]['status'],'clear' if active else 'inactive')
                self.assertEqual(scope['prompts'],base)
            previous = Processor.set_text_prompt
            def fail_paper(self, state, prompt):
                if prompt == 'loose sheets of paper':raise RuntimeError('synthetic scheduled detector failure')
                return previous(self, state, prompt)
            with patch.object(Processor, 'set_text_prompt', fail_paper):
                image=Path(folder)/'2026-11-04_10-40-00_000002.jpg';Image.new('RGB',(80,60),'gray').save(image)
                scope['process_image'](image,object(),1008)
                manifest=json.loads((Path(folder)/'Jarvis/Masks/latest/manifest.json').read_text())
                self.assertEqual(manifest['scheduled_checks'][0]['status'],'unavailable')
                self.assertEqual(manifest['scheduled_checks'][0]['reason'],'detector_error')
                self.assertTrue((Path(folder)/'Jarvis/Masks/latest/combined_overlay.png').is_file())
        self.assertEqual(len(base),6)


if __name__=='__main__':unittest.main()
