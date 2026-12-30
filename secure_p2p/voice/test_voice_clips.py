import subprocess
import sys
import time
import unittest
from unittest import mock

import numpy as np

from secure_p2p.voice.audio import START_LIMIT_SECONDS, AudioError, VoicePlayer, VoiceRecorder, decode_wav, encode_wav
from secure_p2p.voice.voice_test_support import WAIT_SECONDS, SoundCardTest, wait_until


class RecordingTest(SoundCardTest):
    def test_a_recording_holds_every_sample_in_order(self):
        recorder = VoiceRecorder()
        self.assertEqual(recorder.loudness, 0.0)
        recorder.start()
        wait_until(lambda: recorder.loudness)
        self.assertAlmostEqual(recorder.loudness, 0.999, places=3)
        samples, sample_rate_hz = decode_wav(recorder.stop())
        self.assertEqual((sample_rate_hz, samples.shape[1]), (44_100, 1))
        self.assertGreater(len(samples), 2000)
        expected = [int(np.float32(-(index % 1000 / 1000)) * 32767) for index in range(len(samples))]
        self.assertEqual(samples[:, 0].tolist(), expected)
        self.assertIsNotNone(self.processes[0].poll())

    def test_the_loudness_is_the_latest_sound(self):
        recorder = VoiceRecorder()
        for level, expected in ((0.25, 0.25), (0.75, 0.75), (0.5, 0.5), (3.0, 1.0)):
            recorder._blocks.append(np.full(100, level, np.float32).tobytes())
            self.assertEqual(recorder.loudness, expected)

    def test_the_window_never_waits_long_for_a_sound_card(self):
        self.assertLessEqual(START_LIMIT_SECONDS, 10)

    def test_a_recording_without_sound_is_nothing(self):
        self.sound_card("is silent")
        recorder = VoiceRecorder()
        recorder.start()
        self.assertIsNone(recorder.stop())

    def test_a_missing_microphone_is_explained(self):
        self.sound_card("is missing")
        with self.assertRaises(AudioError) as caught:
            VoiceRecorder().start()
        self.assertEqual(str(caught.exception), "Check that a microphone is plugged in and allowed. (No such device)")
        self.assertIsNotNone(self.processes[0].poll())

    @mock.patch("secure_p2p.voice.audio.START_LIMIT_SECONDS", 0.5)
    def test_a_sound_card_that_never_answers_is_given_up_on(self):
        self.sound_card("never answers")
        started = time.monotonic()
        with self.assertRaisesRegex(AudioError, r"The sound card did not answer\.\)$"):
            VoiceRecorder().start()
        self.assertLess(time.monotonic() - started, WAIT_SECONDS)

    @mock.patch("secure_p2p.voice.audio.START_LIMIT_SECONDS", 1.5)
    def test_the_start_limit_does_not_cut_off_a_recording(self):
        recorder = VoiceRecorder()
        recorder.start()
        time.sleep(1.7)
        self.assertIsNone(self.processes[0].poll())
        recorder.stop()

    def test_the_process_ends_when_the_window_is_gone(self):
        program = [sys.executable, "-m", "secure_p2p.voice.audio_process", "record"]
        with subprocess.Popen(program, stdout=subprocess.PIPE) as process:
            self.assertEqual(process.stdout.read(1), b"\0")
            process.stdout.close()
            self.assertEqual(process.wait(WAIT_SECONDS), 0)


class PlayingTest(SoundCardTest):
    CLIP = np.array([[0.5, -0.5], [0.25, -0.25], [1.0, -1.0]], dtype=np.float32)

    def test_a_clip_plays_whole_and_then_the_process_ends(self):
        VoicePlayer().play(encode_wav(self.CLIP, 22_050))
        self.assertEqual(self.processes[0].wait(WAIT_SECONDS), 0)
        settings, samples = self.played()
        self.assertEqual(settings, {"rate": 22_050, "channels": 2, "type": "int16"})
        self.assertEqual(samples[:6], [16383, -16383, 8191, -8191, 32767, -32767])
        self.assertGreater(len(samples), 6)
        self.assertEqual(set(samples[6:]), {0})

    def test_a_long_clip_is_not_cut_off(self):
        VoicePlayer().play(encode_wav(np.zeros((44_100, 1))))
        with self.assertRaises(subprocess.TimeoutExpired):
            self.processes[0].wait(1.2)

    def test_a_new_clip_stops_the_one_playing(self):
        player, long_clip = VoicePlayer(), encode_wav(np.zeros((441_000, 1)))
        player.play(long_clip)
        self.assertIsNone(self.processes[0].poll())
        started = time.monotonic()
        player.play(long_clip)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIsNotNone(self.processes[0].poll())
        self.assertIsNone(self.processes[1].poll())
        player.stop()
        self.assertIsNotNone(self.processes[1].poll())
        player.stop()

    def test_a_damaged_clip_is_explained(self):
        for damaged in (b"", b"RIFF", encode_wav(self.CLIP)[:30]):
            with self.subTest(size=len(damaged)), self.assertRaisesRegex(AudioError, r"^This voice clip is damaged\.$"):
                VoicePlayer().play(damaged)
        self.assertEqual(self.processes, [])

    def test_a_missing_speaker_is_explained(self):
        self.sound_card("is missing")
        with self.assertRaises(AudioError) as caught:
            VoicePlayer().play(encode_wav(self.CLIP))
        self.assertEqual(str(caught.exception), "Check that a speaker is plugged in. (No such device)")


if __name__ == "__main__":
    unittest.main()
