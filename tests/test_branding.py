import unittest
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from bomber.branding import VERSION, CREATOR, FACEBOOK, verify_branding

class TestBranding(unittest.TestCase):
    def test_branding_values(self):
        self.assertEqual(VERSION, "3.00")
        self.assertEqual(CREATOR, "Tasfia")
        self.assertEqual(FACEBOOK, "https://www.facebook.com/taissuuu")

    def test_verify_branding(self):
        self.assertTrue(verify_branding())

    def test_tamper_detection(self):
        import bomber.branding as branding_mod
        original_enc = list(branding_mod._ENC_VERSION)
        try:
            branding_mod._ENC_VERSION[0] = 0  # Tamper with obfuscated bytes
            with self.assertRaises(RuntimeError):
                branding_mod.verify_branding()
        finally:
            branding_mod._ENC_VERSION = original_enc

if __name__ == '__main__':
    unittest.main()
