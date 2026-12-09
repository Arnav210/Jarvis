import importlib.util
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
spec=importlib.util.spec_from_file_location('rule_test_server',Path(__file__).resolve().parents[1]/'backend/server.py')
server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)


class RuleDashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.config=json.loads((Path(__file__).resolve().parents[2]/'config/object-rules.json').read_text())
        server.OBJECT_RULES_CONFIG=self.root/'rules.json';server.OBJECT_RULES_CONFIG.write_text(json.dumps(self.config))
        server.SAM3_SOURCE=self.root/'sam3_process.py';server.SAM3_SOURCE.write_text("prompts=['person']\n")
        server.RUNS_DIR=self.root/'runs';self.run=server.RUNS_DIR/'2026-10-28_09-40-00_123456';self.run.mkdir(parents=True)
        Image.new('RGB',(80,60),'gray').save(self.run/'original.jpg')
        self.manifest=dict(saved_original='original.jpg',prompts=['person'],detections=[],captured_at='2026-10-28T09:40:00.123456-07:00')

    def save(self):
        (self.run/'manifest.json').write_text(json.dumps(self.manifest))

    def test_current_schedule_uses_wednesday_and_reports_status_without_loading_model(self):
        clock=SimpleNamespace(now=lambda zone:datetime(2026,10,28,16,35,tzinfo=timezone.utc))
        with patch.object(server,'datetime',clock):result=server.get_object_rules()
        self.assertTrue(result['checks'][0]['active']);self.assertEqual(result['checks'][0]['period'],'Period 1')
        self.assertEqual(result['timezone'],'America/Los_Angeles')

    def test_bad_config_reports_unavailable_without_breaking_archive(self):
        server.OBJECT_RULES_CONFIG.write_text('invalid')
        result=server.get_object_rules();self.assertIsNone(result['schedule'])
        self.assertEqual(result['checks'][0]['status'],'unavailable')

    def test_configured_paper_category_has_short_label(self):
        self.assertIn('paper', server.get_mask_categories()['categories'])
        self.assertNotIn('loose sheets of paper', server.get_mask_categories()['categories'])
        self.assertEqual(server.canonical_category('litter'), 'garbage')

    def test_capture_carries_actual_saved_rule_result(self):
        checks=[dict(id='paper',status='flagged',active=True,period='Period 1',detection_count=1)]
        self.manifest['scheduled_checks']=checks;self.save()
        result=server.get_latest_runs(limit=50,day=None)
        self.assertEqual(result['runs'][0]['scheduled_checks'],checks)

    def test_legacy_capture_is_not_labeled_clear_or_recomputed(self):
        self.save();result=server.get_latest_runs(limit=50,day=None)
        self.assertEqual(result['runs'][0]['scheduled_checks'],[])


if __name__=='__main__':unittest.main()
