import sys
import unittest
import wave
from array import array
from io import BytesIO
from unittest import mock

from secure_p2p.voice.audio import SAMPLE_RATE_HZ, Clip, decode_wav, encode_wav
from secure_p2p.voice.voice_test_support import FAKE_SOUND_CARD, make_clip

# The real sounddevice can't load on a computer without a sound server.
with mock.patch.object(sys, "path", [str(FAKE_SOUND_CARD), *sys.path]):
    from secure_p2p.voice.audio_process import ClipPlayer


class WavTest(unittest.TestCase):
    def test_a_recording_becomes_a_16_bit_mono_clip(self):
        samples = array("h", [0, 1, -1, 32767, -32768]).tobytes()
        with wave.open(BytesIO(encode_wav(samples))) as clip:
            self.assertEqual(clip.getparams()[:4], (1, 2, SAMPLE_RATE_HZ, 5))
            self.assertEqual(clip.readframes(5), samples)

    def test_round_trips_a_recording(self):
        samples = array("h", range(-32768, 32768, 7)).tobytes()
        self.assertEqual(decode_wav(encode_wav(samples)), Clip(samples, "int16", 1, SAMPLE_RATE_HZ, len(samples) // 2))

    def test_opens_a_clip_with_8_bit_samples(self):
        clip = decode_wav(make_clip(bytes([0, 128, 255]), sample_bytes=1, sample_rate_hz=8000))
        self.assertEqual(clip, Clip(bytes([0, 128, 255]), "uint8", 1, 8000, 3))

    def test_keeps_stereo_frames_together(self):
        clip = decode_wav(make_clip(bytes(8), channels=2))
        self.assertEqual((clip.channels, clip.frame_count), (2, 2))
        with self.assertRaises(ValueError):
            decode_wav(make_clip(bytes(8), channels=2)[:-2])


class ClipPlayerTest(unittest.TestCase):
    def test_silence_follows_the_clip_for_as_long_as_the_stream_runs(self):
        for sample_type, code, silence in (("int16", "h", 0), ("uint8", "B", 128)):
            with self.subTest(sample_type=sample_type):
                fill = ClipPlayer(Clip(array(code, [1, 2, 3]).tobytes(), sample_type, 1, SAMPLE_RATE_HZ, 3))
                played = array(code)
                for _ in range(3):
                    output = memoryview(array(code, [99, 99])).cast("B")
                    fill(output, 2, None, None)
                    played.frombytes(output)
                self.assertEqual(played.tolist(), [1, 2, 3, silence, silence, silence])


if __name__ == "__main__":
    unittest.main()
