#!/usr/bin/env python3
"""Fast checks for the cockpit window and its rejection cases."""

import unittest

from perf_meter import parse_cockpit


def cockpit_log():
    lines = ["DEMO 90 3"]
    shown = 500
    for flip in range(1, 28):
        field = 100 + 10 * flip
        if flip != 13:
            shown += 1
            lines.append(f"SHOWN {field - 2 if flip == 12 else field}")
        copies = 3 if flip < 3 else 5
        lines.append(f"FLIP {field} {shown} {copies}")
    return lines + ["SWITCH 380", "COM_PERF_OK"]


class CockpitMeter(unittest.TestCase):
    def test_matched_flips_and_display_gaps(self):
        result = parse_cockpit(cockpit_log())
        self.assertEqual(result["first_flip_field"], 200)
        self.assertEqual(result["last_flip_field"], 350)
        self.assertEqual(result["cockpit_elapsed"], 150)
        self.assertEqual(result["handoffs"], 14)
        self.assertEqual(result["handoff_fields"][:3], [210, 218, 240])
        self.assertEqual(result["handoff_fields"][-1], 350)
        self.assertAlmostEqual(result["cockpit_mean"], 140 / 13)
        self.assertEqual(result["cockpit_median"], 10)

    def test_planted_bad_windows(self):
        good = cockpit_log()
        plants = {
            "no demo open": (good[1:], "guest flips"),
            "window unreached": (good[:good.index("FLIP 350 524 5")], "guest flips"),
            "switch partway through": (
                ["SWITCH 302" if line == "SHOWN 310" else line for line in good], "guest flips"),
            "no switch open": (good[:-2], "guest flips"),
            "no startup copies": (["DEMO 90 5", *good[1:]], "bank copies"),
            "late bank copy": (
                ["FLIP 350 524 6" if line == "FLIP 350 524 5" else line for line in good], "bank copies"),
            "handoff tap lost an event": (
                [line for line in good if line != "SHOWN 218"], "display handoffs"),
            "handoff fields go backwards": (
                ["SHOWN 209" if line == "SHOWN 218" else line for line in good], "display handoffs"),
        }
        for name, (lines, diagnostic) in plants.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, diagnostic):
                parse_cockpit(lines)


if __name__ == "__main__":
    unittest.main()
