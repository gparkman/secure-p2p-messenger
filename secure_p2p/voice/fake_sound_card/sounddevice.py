import json
import os
import threading
import time

import numpy as np

BLOCK_FRAMES = 441
BLOCK_SECONDS = 0.01
BEHAVIOR = os.environ.get("FAKE_SOUND_CARD", "")


class PortAudioError(Exception):
    pass


class _Stream:
    def __init__(self, samplerate, channels, dtype, callback):
        self._format = {"rate": samplerate, "channels": channels, "type": np.dtype(dtype).name}
        self._shape = (BLOCK_FRAMES, channels)
        self._callback = callback

    def start(self):
        if BEHAVIOR == "never answers":
            time.sleep(60)
        if BEHAVIOR == "is missing":
            raise PortAudioError("No such device")
        threading.Thread(target=self._run, daemon=True).start()


class InputStream(_Stream):
    def _run(self):
        position = 0
        while BEHAVIOR != "is silent":
            block = -(np.arange(position, position + BLOCK_FRAMES) % 1000 / 1000)
            self._callback(block.astype(self._format["type"]).reshape(self._shape), BLOCK_FRAMES, None, None)
            position += BLOCK_FRAMES
            time.sleep(BLOCK_SECONDS)


class OutputStream(_Stream):
    def _run(self):
        with open(os.environ["FAKE_SOUND_CARD_OUTPUT"], "ab", buffering=0) as output:
            output.write(json.dumps(self._format).encode() + b"\n")
            while True:
                block = np.full(self._shape, 99, self._format["type"])
                self._callback(block, BLOCK_FRAMES, None, None)
                output.write(block.tobytes())
                time.sleep(BLOCK_SECONDS)
