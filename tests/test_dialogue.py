"""Deterministic regression tests using feature envelopes, no media fixtures."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

import dialogue


def envelope():
    t = np.arange(180)
    return -52 + 32*np.exp(-.5*((t-46)/7)**2) + 24*np.exp(-.5*((t-117)/8)**2)


class DialogueTests(unittest.TestCase):
    def test_voice_candidates_and_spacing(self):
        peaks, _, status = dialogue._candidates(envelope(), .01, lambda _: .7)
        self.assertEqual(status, "analyzed")
        self.assertEqual([peak[0] for peak in peaks], [46, 117])
        self.assertTrue(all(0 < peak[1] <= 1 for peak in peaks))

    def test_silence_and_constant_background(self):
        for level in (-100, -35):
            with self.subTest(level=level):
                peaks, _, _ = dialogue._candidates(np.full(180, level), .01, lambda _: .9)
                self.assertEqual(peaks, [])

    def test_noise_bursts_are_not_accents(self):
        peaks, _, status = dialogue._candidates(envelope(), .01, lambda _: .18)
        self.assertEqual(status, "no_reliable_accent")
        self.assertEqual(peaks, [])

    def test_isolated_click_is_not_an_accent(self):
        spikes = np.full(180, -75.0)
        spikes[70] = -4
        peaks, _, _ = dialogue._candidates(spikes, .01, lambda _: .9)
        self.assertEqual(peaks, [])

    def test_offset_is_applied_to_peaks_and_pauses(self):
        levels = envelope()
        frames = np.ones((len(levels), 32))
        with (patch.object(dialogue, "read_pcm", return_value=(np.zeros(14400), 8000)),
              patch.object(dialogue, "_features", return_value=(levels, frames, .01)),
              patch.object(dialogue, "periodicity", return_value=.7)):
            result = dialogue.analyze(Path("voice.wav"), 1.25)
        self.assertEqual([p["time"] for p in result["peaks"]], [1.71, 2.42])
        self.assertEqual(result["pauses"][0]["start"], 1.25)
        self.assertEqual(result["pauses"][-1]["end"], 3.05)
        json.dumps(result, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
