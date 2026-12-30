import unittest
from array import array
from unittest import mock

from secure_p2p.connection.peer_events import AttachmentReceived
from secure_p2p.connection.peer_test_support import wait_for
from secure_p2p.connection.protocol import Attachment
from secure_p2p.voice.audio import decode_wav, encode_wav
from secure_p2p.voice.voice_test_support import SoundCardTest
from secure_p2p.window.chat_window_test_support import ChatWindowTest
from secure_p2p.window.icons import draw_sound_bars


class VoiceInChatTest(ChatWindowTest, SoundCardTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.window.stop_audio)

    def record_button(self):
        return self.icon_buttons(self.icons["record"])

    def test_a_recording_is_attached_and_sent(self):
        self.start_chat()
        button = self.record_button()[0]
        button.invoke()
        self.assertEqual(self.record_button(), [])
        with mock.patch("secure_p2p.window.message_box.draw_sound_bars", wraps=draw_sound_bars) as draw:
            self.wait_until(lambda: draw.called and max(draw.call_args.args[0]) > 0)
        self.assertEqual(len(draw.call_args.args[0]), 7)
        button.invoke()
        self.assertEqual(self.record_button(), [button])
        self.assertIsNotNone(self.processes[0].poll())
        self.send("listen")
        received = wait_for(self.events, AttachmentReceived).attachment
        self.assertEqual((received.is_voice, received.caption), (True, "listen"))
        self.assertGreater(decode_wav(received.content).frame_count, 0)
        button.invoke()
        self.assertEqual((len(self.processes), self.record_button()), (2, []))

    def test_a_recording_without_sound_attaches_nothing(self):
        self.sound_card("is silent")
        button = self.record_button()[0]
        button.invoke()
        button.invoke()
        self.assertIsNone(self.window._message_box.staged)
        self.assertEqual(self.record_button(), [button])

    def test_a_missing_microphone_is_explained(self):
        self.sound_card("is missing")
        self.record_button()[0].invoke()
        expected = "Check that a microphone is plugged in and allowed. (No such device)"
        self.assertEqual(self.errors, [("Audio Error", expected)])
        self.assertEqual(len(self.record_button()), 1)

    def test_a_received_clip_plays(self):
        self.start_chat()
        self.other.send_attachment(Attachment.voice(encode_wav(array("h", [16383, 8191]).tobytes())))
        self.wait_until(lambda: self.icon_buttons(self.icons["play"], self.log))
        self.icon_buttons(self.icons["play"], self.log)[0].invoke()
        self.assertEqual(self.processes[0].wait(10), 0)
        self.assertEqual(self.played()[1][:2], [16383, 8191])

    def test_a_clip_that_cannot_play_is_explained(self):
        self.window._play_voice(Attachment.voice(b"junk"))
        self.assertEqual(self.errors, [("Playback Error", "This voice clip is damaged.")])

    def test_closing_the_window_stops_recording_and_playing(self):
        self.record_button()[0].invoke()
        self.window._play_voice(Attachment.voice(encode_wav(bytes(882_000))))
        self.assertEqual([process.poll() for process in self.processes], [None, None])
        self.window.stop_audio()
        self.assertNotIn(None, [process.poll() for process in self.processes])


if __name__ == "__main__":
    unittest.main()
