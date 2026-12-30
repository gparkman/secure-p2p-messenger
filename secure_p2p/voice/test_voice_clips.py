import subprocess
import sys
import time
import unittest
from array import array
from unittest import mock

from secure_p2p.voice.audio import START_LIMIT_SECONDS, AudioError, VoicePlayer, VoiceRecorder, decode_wav, encode_wav
from secure_p2p.voice.voice_test_support import WAIT_SECONDS, SoundCardTest, make_clip, wait_until


class RecordingTest(SoundCardTest):
    def test_a_recording_holds_every_sample_in_order(self):
        recorder = VoiceRecorder()
        self.assertEqual(recorder.loudness, 0.0)
        recorder.start()
        wait_until(lambda: recorder.loudness)
        self.assertAlmostEqual(recorder.loudness, 0.976, places=3)
        clip = decode_wav(recorder.stop())
        self.assertEqual((clip.sample_rate_hz, clip.channels), (44_100, 1))
        self.assertGreater(clip.frame_count, 2000)
        expected = array("h", [-32 * (index % 1000) for index in range(clip.frame_count)])
        self.assertEqual(clip.samples, expected.tobytes())
        self.assertIsNotNone(self.processes[0].poll())

    def test_the_loudness_is_the_latest_sound(self):
        recorder = VoiceRecorder()
        for level, expected in ((0, 0.0), (32767, 1.0), (4681, 1 / 7), (-32768, 1.0), (-4681, 1 / 7)):
            half_a_sample = b"\x7f"
            recorder._blocks.append(array("h", [0, level, 0]).tobytes() + half_a_sample)
            self.assertEqual(recorder.loudness, expected)

    def test_the_window_never_waits_long_for_a_sound_card(self):
        self.assertLessEqual(START_LIMIT_SECONDS, 10)

    def test_a_recording_without_sound_is_nothing(self):
        self.sound_card("is silent")
        recorder = VoiceRecorder()
        recorder.start()
        self.assertIsNone(recorder.stop())

    def test_a_recording_that_stops_inside_a_sample_keeps_the_whole_ones(self):
        self.sound_card("is silent")
        recorder = VoiceRecorder()
        recorder.start()
        recorder._blocks += [b"\1\0\2", b"\0\3"]
        self.assertEqual(recorder.stop(), encode_wav(b"\1\0\2\0"))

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
    SAMPLES = [16383, -16383, 8191, -8191, 32767, -32767]
    CLIP = make_clip(array("h", SAMPLES).tobytes(), channels=2, sample_rate_hz=22_050)
    LONG_CLIP = encode_wav(bytes(882_000))

    def test_a_clip_plays_whole_and_then_the_process_ends(self):
        VoicePlayer().play(self.CLIP)
        self.assertEqual(self.processes[0].wait(WAIT_SECONDS), 0)
        settings, samples = self.played()
        self.assertEqual(settings, {"rate": 22_050, "channels": 2, "type": "int16"})
        self.assertEqual(samples[:6], self.SAMPLES)
        self.assertGreater(len(samples), 6)
        self.assertEqual(set(samples[6:]), {0})

    def check_a_clip_plays(self, sample_type, code, silence):
        clip = array(code, [1, 2, 3])
        VoicePlayer().play(make_clip(clip.tobytes(), sample_bytes=clip.itemsize))
        self.assertEqual(self.processes[0].wait(WAIT_SECONDS), 0)
        settings, samples = self.played()
        self.assertEqual(settings["type"], sample_type)
        self.assertEqual(samples[:3], [1, 2, 3])
        self.assertEqual(set(samples[3:]), {silence})

    def test_a_clip_with_8_bit_samples_plays(self):
        self.check_a_clip_plays("uint8", "B", 128)

    def test_a_clip_with_32_bit_samples_plays(self):
        self.check_a_clip_plays("float32", "f", 0)

    def test_a_long_clip_is_not_cut_off(self):
        VoicePlayer().play(encode_wav(bytes(88_200)))
        with self.assertRaises(subprocess.TimeoutExpired):
            self.processes[0].wait(1.2)

    def test_a_new_clip_stops_the_one_playing(self):
        player = VoicePlayer()
        player.play(self.LONG_CLIP)
        self.assertIsNone(self.processes[0].poll())
        started = time.monotonic()
        player.play(self.LONG_CLIP)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIsNotNone(self.processes[0].poll())
        self.assertIsNone(self.processes[1].poll())
        player.stop()
        self.assertIsNotNone(self.processes[1].poll())
        player.stop()

    def test_a_damaged_clip_is_explained(self):
        for damaged in (b"", b"RIFF", self.CLIP[:30], self.CLIP[:-1]):
            with self.subTest(size=len(damaged)), self.assertRaisesRegex(AudioError, r"^This voice clip is damaged\.$"):
                VoicePlayer().play(damaged)
        self.assertEqual(self.processes, [])

    def test_a_missing_speaker_is_explained(self):
        self.sound_card("is missing")
        with self.assertRaises(AudioError) as caught:
            VoicePlayer().play(self.CLIP)
        self.assertEqual(str(caught.exception), "Check that a speaker is plugged in. (No such device)")


if __name__ == "__main__":
    unittest.main()
