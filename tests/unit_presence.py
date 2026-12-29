"""Check presence tracking with synthetic boxes; no camera, model, or real photos."""
from datetime import datetime, timedelta, timezone
import unittest

from jarvis.vision.presence import Capture, analyze_presence, box_iou

START = datetime(2026, 11, 2, 17, 50, tzinfo=timezone.utc)
SEAT_A = (100, 200, 200, 400)
SEAT_B = (600, 200, 700, 400)
NEXT_TO_A = (170, 200, 270, 400)  # Overlaps seat A, but not enough to match it.


def at(minutes):
    return START + timedelta(minutes=minutes)


def period(*photos, every=10):
    return [Capture(at(index * every), tuple(boxes)) for index, boxes in enumerate(photos)]


def minutes(track):
    return [tuple(int((time - START).total_seconds() // 60) for time in (stay.start, stay.end))
            for stay in track.intervals]


def present(report):
    return [point.present for point in report.headcount]


class PresenceTests(unittest.TestCase):
    def test_person_who_stays_all_period_is_one_track(self):
        shifted = [(100 + move, 200, 200 + move, 400) for move in (0, 15, 5, -10, 20, 0, 10)]
        report = analyze_presence(period(*[[box] for box in shifted]))
        self.assertEqual(len(report.tracks), 1)
        self.assertEqual(minutes(report.tracks[0]), [(0, 60)])
        self.assertEqual([sighting.box for sighting in report.tracks[0].sightings], shifted)
        self.assertEqual(present(report), [1] * 7)

    def test_person_who_leaves_and_returns_has_two_stays(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [], [], [SEAT_A], [SEAT_A], [SEAT_A]))
        self.assertEqual(len(report.tracks), 1)
        self.assertEqual(minutes(report.tracks[0]), [(0, 10), (40, 60)])
        self.assertEqual(present(report), [1, 1, 0, 0, 1, 1, 1])

    def test_one_frame_false_detection_is_ignored(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [SEAT_A, SEAT_B], [SEAT_A], [SEAT_A]))
        self.assertEqual(len(report.tracks), 1)
        self.assertEqual([point.detected for point in report.headcount], [1, 1, 2, 1, 1])
        self.assertEqual(present(report), [1] * 5)

    def test_false_detection_in_a_seat_someone_left_is_ignored(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [], [], [SEAT_A], []))
        self.assertEqual(minutes(report.tracks[0]), [(0, 10)])
        self.assertEqual(present(report), [1, 1, 0, 0, 0, 0])

    def test_one_missed_detection_does_not_end_a_stay(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [], [SEAT_A], [SEAT_A]))
        self.assertEqual(minutes(report.tracks[0]), [(0, 40)])
        self.assertEqual([point.detected for point in report.headcount], [1, 1, 0, 1, 1])
        self.assertEqual(present(report), [1] * 5)

    def test_camera_outage_is_not_counted_as_presence(self):
        report = analyze_presence([Capture(at(minute), (SEAT_A,)) for minute in (0, 10, 40, 50)])
        self.assertEqual(minutes(report.tracks[0]), [(0, 10), (40, 50)])

    def test_return_after_a_long_absence_is_a_new_track(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [], [], [], [], [SEAT_A], [SEAT_A]))
        self.assertEqual([minutes(track) for track in report.tracks], [[(0, 10)], [(60, 70)]])

    def test_brief_visit_is_ignored_when_captures_are_frequent(self):
        report = analyze_presence(period([SEAT_A], [SEAT_A], [SEAT_A], [], every=1))
        self.assertEqual(report.tracks, ())

    def test_overlapping_neighbors_stay_separate(self):
        self.assertGreater(box_iou(SEAT_A, NEXT_TO_A), 0)
        report = analyze_presence(period([SEAT_A, NEXT_TO_A], [NEXT_TO_A, SEAT_A], [SEAT_A, NEXT_TO_A]))
        self.assertEqual([{sighting.box for sighting in track.sightings} for track in report.tracks],
                         [{SEAT_A}, {NEXT_TO_A}])
        self.assertEqual(present(report), [2, 2, 2])

    def test_current_person_is_matched_before_someone_who_left(self):
        # The last box overlaps the empty seat more than the newcomer's own previous box.
        first, leaning = (160, 200, 260, 400), (120, 200, 220, 400)
        self.assertGreater(box_iou(SEAT_A, leaning), box_iou(first, leaning))
        report = analyze_presence(period([SEAT_A], [SEAT_A], [first], [leaning]))
        self.assertEqual([minutes(track) for track in report.tracks], [[(0, 10)], [(20, 30)]])

    def test_captures_may_arrive_out_of_order(self):
        captures = period([SEAT_A], [SEAT_A], [SEAT_A, SEAT_B], [SEAT_B], [SEAT_B])
        self.assertEqual(analyze_presence(reversed(captures)), analyze_presence(captures))

    def test_empty_room_and_no_captures(self):
        self.assertEqual(present(analyze_presence(period([], []))), [0, 0])
        self.assertEqual(analyze_presence([]).headcount, ())

    def test_ambiguous_capture_times_are_rejected(self):
        with self.assertRaises(ValueError):
            analyze_presence([Capture(datetime(2026, 11, 2, 9, 50))])
        with self.assertRaises(ValueError):
            analyze_presence([Capture(START), Capture(START)])


if __name__ == '__main__':
    unittest.main()
