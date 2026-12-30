"""shortcut: stopping a PortAudio stream on macOS can freeze the process for good (PortAudio issue 1174),
so the window never does it. Go back to streams in this process once sounddevice ships that fix.
"""

import io
import subprocess
import sys
import threading
import wave
from array import array
from pathlib import Path
from typing import NamedTuple

SAMPLE_RATE_HZ = 44_100
RECORDING_CHANNELS = 1
RECORDING_SAMPLE_TYPE = "int16"
PCM16_SAMPLE_BYTES = 2
RECORDING_READ_BYTES = SAMPLE_RATE_HZ // 20 * PCM16_SAMPLE_BYTES
PCM16_MAX = 32767
_SAMPLE_TYPE_BY_WIDTH = {1: ("uint8", 1), 2: ("int16", 2)}
STARTED = b"\0"
START_LIMIT_SECONDS = 10.0
PROJECT_FOLDER = Path(__file__).parent.parent.parent


class AudioError(Exception):
    pass


class VoiceRecorder:
    def __init__(self):
        self._blocks: list[bytes] = []

    def start(self) -> None:
        try:
            self._process = _start_audio_process("record")
        except AudioError as error:
            raise AudioError(f"Check that a microphone is plugged in and allowed. ({error})") from error
        self._reader = threading.Thread(target=self._keep_blocks, daemon=True)
        self._reader.start()

    def stop(self) -> bytes | None:
        self._process.kill()
        self._reader.join()
        self._process.wait()
        samples = _whole_samples(b"".join(self._blocks))
        return encode_wav(samples) if samples else None

    @property
    def loudness(self) -> float:
        latest = array("h", _whole_samples(self._blocks[-1])) if self._blocks else ()
        return min(1.0, max(map(abs, latest), default=0) / PCM16_MAX)

    def _keep_blocks(self) -> None:
        while block := self._process.stdout.read(RECORDING_READ_BYTES):
            self._blocks.append(block)


class VoicePlayer:
    def __init__(self):
        self._process: subprocess.Popen | None = None

    def play(self, wav_bytes: bytes) -> None:
        self.stop()
        try:
            decode_wav(wav_bytes)
        # A damaged clip can also make `wave` raise a bare RuntimeError.
        except (wave.Error, EOFError, ValueError, RuntimeError) as error:
            raise AudioError("This voice clip is damaged.") from error
        try:
            self._process = _start_audio_process("play", wav_bytes)
        except AudioError as error:
            raise AudioError(f"Check that a speaker is plugged in. ({error})") from error

    def stop(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.wait()
            self._process = None


def _start_audio_process(action: str, wav_bytes: bytes = b"") -> subprocess.Popen:
    process = subprocess.Popen(
        [sys.executable, "-m", "secure_p2p.voice.audio_process", action],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        cwd=PROJECT_FOLDER,
    )
    time_limit = threading.Timer(START_LIMIT_SECONDS, process.kill)
    time_limit.start()
    try:
        process.stdin.write(wav_bytes)
        process.stdin.close()
    except OSError:
        pass
    first_byte = process.stdout.read(1)
    time_limit.cancel()
    if first_byte != STARTED:
        problem = (first_byte + process.stdout.read()).decode(errors="replace")
        process.kill()
        process.wait()
        raise AudioError(problem or "The sound card did not answer.")
    return process


def _whole_samples(recorded: bytes) -> bytes:
    return recorded[: len(recorded) // PCM16_SAMPLE_BYTES * PCM16_SAMPLE_BYTES]


def encode_wav(samples: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(RECORDING_CHANNELS)
        wav_file.setsampwidth(PCM16_SAMPLE_BYTES)
        wav_file.setframerate(SAMPLE_RATE_HZ)
        wav_file.writeframes(samples)
    return buffer.getvalue()


class Clip(NamedTuple):
    samples: bytes
    sample_type: str
    channels: int
    sample_rate_hz: int
    frame_count: int


def decode_wav(wav_bytes: bytes) -> Clip:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_type, sample_bytes = _SAMPLE_TYPE_BY_WIDTH.get(wav_file.getsampwidth(), ("float32", 4))
        samples = wav_file.readframes(wav_file.getnframes())
        sample_rate_hz = wav_file.getframerate()
    frame_count, extra_bytes = divmod(len(samples), channels * sample_bytes)
    if extra_bytes:
        raise ValueError("the clip ends in the middle of a sample")
    return Clip(samples, sample_type, channels, sample_rate_hz, frame_count)
