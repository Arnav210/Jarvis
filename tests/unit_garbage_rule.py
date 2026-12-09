import sys
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from jarvis.vision.object_rules import load_config,evaluate_rules,complete_checks,inventory_detections
class GarbageRuleTests(unittest.TestCase):
    def test_class_hours_threshold_and_inventory_exclusion(self):
        config=load_config();config['rules']=[dict(id='garbage',label='Garbage',enabled=True,prompt='litter',min_score=.6)]
        checks=evaluate_rules(datetime(2026,11,2,9,0,tzinfo=ZoneInfo('America/Los_Angeles')),config=config)
        self.assertTrue(checks[0]['active'])
        detections=[dict(prompt='litter',score=True),dict(prompt='litter',score=float('nan')),dict(prompt='litter',score=.59),dict(prompt='litter',score=.60),dict(prompt='litter',score=.9),dict(prompt='person',score=.8)]
        saved=complete_checks(checks,detections)
        self.assertEqual(saved[0]['detection_count'],2)
        self.assertEqual(saved[0]['status'],'flagged')
        self.assertEqual(inventory_detections(dict(scheduled_checks=saved,detections=detections)),[detections[-1]])
        self.assertEqual(complete_checks(checks,[])[0]['status'],'clear')
    def test_weekends_and_breaks_are_off(self):
        config=load_config();config['rules']=[dict(id='garbage',label='Garbage',enabled=True,prompt='litter',min_score=.6)]
        for stamp in ['2026-11-01T09:00','2026-11-02T12:50']:
            check=evaluate_rules(datetime.fromisoformat(stamp).replace(tzinfo=ZoneInfo('America/Los_Angeles')),config=config)[0]
            self.assertFalse(check['active']);self.assertIsNone(check['detection_count'])
if __name__=='__main__':unittest.main()
