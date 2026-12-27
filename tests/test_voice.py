"""Local synthesis only. No access to speakers, files or microphone."""
import io
import unittest
import wave

from voice import Voice


class VoiceTest(unittest.TestCase):
    def test_local_clips_are_in_memory_pcm_or_explicitly_unavailable(self):
        voice = Voice()
        if not voice.clips:
            self.assertIn("仅文字", voice.name)
            self.skipTest("System.Speech lacks a compatible local voice")
        self.assertEqual(set(voice.clips), {"preview", "morning"})
        for role, raw in voice.clips.items():
            with wave.open(io.BytesIO(raw), "rb") as source:
                self.assertEqual((source.getnchannels(), source.getsampwidth(), source.getframerate()), (1, 2, 22050))
                seconds = source.getnframes() / source.getframerate()
                self.assertTrue(2 < seconds < 24)
                self.assertTrue(any(source.readframes(source.getnframes())))
                print(f"{role} PCM {seconds:.3f}s")
