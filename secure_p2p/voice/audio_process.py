import os
import queue
import sys
import time

import sounddevice as sd

from secure_p2p.voice.audio import RECORDING_CHANNELS, RECORDING_SAMPLE_TYPE, SAMPLE_RATE_HZ, STARTED, Clip, decode_wav

# The end of a clip is still in the sound card's buffer when its length is up.
CLIP_END_SECONDS = 0.5
UINT8_SILENCE = 128


class ClipPlayer:
    """A stream callback that follows the clip with silence, because ending the stream could deadlock too."""

    def __init__(self, clip: Clip):
        self._samples = clip.samples
        self._silence = bytes([UINT8_SILENCE if clip.sample_type == "uint8" else 0])
        self._position = 0

    def __call__(self, output, frame_count: int, time_info, status) -> None:
        piece = self._samples[self._position : self._position + len(output)]
        output[:] = piece.ljust(len(output), self._silence)
        self._position += len(piece)


def report_started() -> None:
    sys.stdout.buffer.write(STARTED)
    sys.stdout.buffer.flush()


def play() -> None:
    clip = decode_wav(sys.stdin.buffer.read())
    stream = sd.RawOutputStream(
        samplerate=clip.sample_rate_hz, channels=clip.channels, dtype=clip.sample_type, callback=ClipPlayer(clip)
    )
    stream.start()
    report_started()
    time.sleep(clip.frame_count / clip.sample_rate_hz + CLIP_END_SECONDS)


def record() -> None:
    blocks: queue.SimpleQueue[bytes] = queue.SimpleQueue()
    stream = sd.RawInputStream(
        samplerate=SAMPLE_RATE_HZ,
        channels=RECORDING_CHANNELS,
        dtype=RECORDING_SAMPLE_TYPE,
        dither_off=True,
        callback=lambda block, *_: blocks.put(bytes(block)),
    )
    stream.start()
    report_started()
    while True:
        sys.stdout.buffer.write(blocks.get())
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        {"play": play, "record": record}[sys.argv[1]]()
    except sd.PortAudioError as error:
        sys.stdout.buffer.write(str(error).encode())
        sys.stdout.buffer.flush()
    except OSError:
        pass
    # A normal exit would stop the streams first.
    os._exit(0)
