import os
import tempfile
import unittest
import cv2
import numpy as np
import scipy.io.wavfile as wav
from audio_engine import AudioStegEngine
from engine import HeaderCorruptedError, StegEngine, calculate_invisibility_metrics
from nostr_sync import NostrRelayClient, verify_event


class TestStegstrSuite(unittest.TestCase):
    def test_image_v2_roundtrip_and_wrong_key(self):
        with tempfile.TemporaryDirectory() as d:
            cover = os.path.join(d, "cover.png")
            stego = os.path.join(d, "stego.jpg")
            rng = np.random.RandomState(7)
            img = rng.randint(40, 220, (1080, 1080, 3), dtype=np.uint8)
            cv2.imwrite(cover, img)

            eng = StegEngine(key="unit-test-key")
            payload = b"Verified v2 payload with protected header"
            eng.embed(cover, stego, payload)
            self.assertEqual(eng.extract(stego), payload)

            metrics = calculate_invisibility_metrics(cover, stego)
            self.assertIn("q95_control_psnr_db", metrics)

            wrong = StegEngine(key="wrong-key")
            with self.assertRaises(HeaderCorruptedError):
                wrong.extract(stego)

    def test_audio_v2_roundtrip_and_dtype_check(self):
        with tempfile.TemporaryDirectory() as d:
            c_wav = os.path.join(d, "c.wav")
            s_wav = os.path.join(d, "s.wav")
            bad_wav = os.path.join(d, "bad.wav")
            sr = 44100
            samples = (np.sin(2 * np.pi * 440 * np.arange(sr * 4) / sr) * 16000).astype(np.int16)
            wav.write(c_wav, sr, samples)
            wav.write(bad_wav, sr, samples.astype(np.float32))

            eng = AudioStegEngine(key="audio-unit-key")
            eng.embed(c_wav, s_wav, b"Audio unit test")
            self.assertEqual(eng.extract(s_wav), b"Audio unit test")

            with self.assertRaises(ValueError):
                eng.embed(bad_wav, s_wav, b"Should fail")

    def test_nostr_event_signing_and_verification(self):
        client = NostrRelayClient(private_key_hex="11" * 32)
        ev = client._create_and_sign_event(1063, "hello", [["t", "stegstr"]])
        self.assertTrue(verify_event(ev))
        tampered = dict(ev, content="tampered")
        self.assertFalse(verify_event(tampered))


if __name__ == "__main__":
    unittest.main()
