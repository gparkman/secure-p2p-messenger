import json
import os
import shutil
import subprocess
import time
import unittest
import wave
from array import array
from io import BytesIO
from pathlib import Path
from tempfile import mkdtemp
from unittest import mock

FAKE_SOUND_CARD = Path(__file__).parent / "fake_sound_card"
WAIT_SECONDS = 10


def wait_until(is_done):
    deadline = time.monotonic() + WAIT_SECONDS
    while not is_done():
        if time.monotonic() > deadline:
            raise AssertionError("it never happened")
        time.sleep(0.01)


def make_clip(samples, channels=1, sample_bytes=2, sample_rate_hz=44_100):
    clip = BytesIO()
    with wave.open(clip, "wb") as wav_file:
        wav_file.setparams((channels, sample_bytes, sample_rate_hz, 0, "NONE", None))
        wav_file.writeframes(samples)
    return clip.getvalue()


class SoundCardTest(unittest.TestCase):
    def setUp(self):
        folder = Path(mkdtemp())
        # On Windows, a killed process can keep its file open a little longer, so this tries until the folder is gone.
        self.addCleanup(wait_until, lambda: shutil.rmtree(folder, ignore_errors=True) or not folder.exists())
        self.output = folder / "played"
        environment = {"PYTHONPATH": str(FAKE_SOUND_CARD), "FAKE_SOUND_CARD_OUTPUT": str(self.output)}
        self.start_patch(mock.patch.dict(os.environ, environment))
        self.processes = []
        real_popen = subprocess.Popen

        def start_process(*arguments, **options):
            self.processes.append(real_popen(*arguments, **options))
            return self.processes[-1]

        self.start_patch(mock.patch("secure_p2p.voice.audio.subprocess.Popen", start_process))
        self.addCleanup(self.end_processes)

    def start_patch(self, patch):
        patch.start()
        self.addCleanup(patch.stop)

    def end_processes(self):
        for process in self.processes:
            process.kill()
            process.wait()
            process.stdout.close()

    def sound_card(self, behavior):
        self.start_patch(mock.patch.dict(os.environ, {"FAKE_SOUND_CARD": behavior}))

    def played(self):
        header, _, samples = self.output.read_bytes().partition(b"\n")
        settings = json.loads(header)
        played = array({"uint8": "B", "int16": "h", "float32": "f"}[settings["type"]])
        played.frombytes(samples[: len(samples) // played.itemsize * played.itemsize])
        return settings, played.tolist()
