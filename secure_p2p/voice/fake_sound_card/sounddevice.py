import json
import os
import threading
import time
from array import array

BLOCK_FRAMES = 441
BLOCK_SECONDS = 0.01
BEHAVIOR = os.environ.get("FAKE_SOUND_CARD", "")


class PortAudioError(Exception):
    pass


class _Stream:
    def __init__(self, samplerate, channels, dtype, callback, dither_off=False):
        self._format = {"rate": samplerate, "channels": channels, "type": dtype}
        self._block_bytes = BLOCK_FRAMES * channels * {"uint8": 1, "int16": 2, "float32": 4}[dtype]
        self._callback = callback
        self._dither = 0 if dither_off else 1

    def start(self):
        if BEHAVIOR == "never answers":
            time.sleep(60)
        if BEHAVIOR == "is missing":
            raise PortAudioError("No such device")
        threading.Thread(target=self._run, daemon=True).start()


class RawInputStream(_Stream):
    def _run(self):
        position = 0
        block = array("h", bytes(self._block_bytes))
        while BEHAVIOR != "is silent":
            for index in range(BLOCK_FRAMES):
                block[index] = -32 * ((position + index) % 1000) + self._dither
            # A sound card's buffer is only there during the callback.
            with memoryview(block).cast("B") as microphone:
                self._callback(microphone, BLOCK_FRAMES, None, None)
            position += BLOCK_FRAMES
            time.sleep(BLOCK_SECONDS)


class RawOutputStream(_Stream):
    def _run(self):
        with open(os.environ["FAKE_SOUND_CARD_OUTPUT"], "ab", buffering=0) as output:
            output.write(json.dumps(self._format).encode() + b"\n")
            while True:
                block = bytearray(b"\x63" * self._block_bytes)
                self._callback(memoryview(block), BLOCK_FRAMES, None, None)
                output.write(block)
                time.sleep(BLOCK_SECONDS)
