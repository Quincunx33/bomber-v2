import unittest
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from bomber.utils import validate_phone_number, sanitize_input, get_random_name, get_random_email, get_random_phone

class TestUtils(unittest.TestCase):
    def test_validate_phone_number_valid(self):
        self.assertTrue(validate_phone_number("01712345678"))
        self.assertTrue(validate_phone_number("+8801712345678"))
        self.assertTrue(validate_phone_number("8801812345678"))

    def test_validate_phone_number_invalid(self):
        self.assertFalse(validate_phone_number(""))
        self.assertFalse(validate_phone_number("123"))
        self.assertFalse(validate_phone_number(None))

    def test_sanitize_input(self):
        self.assertEqual(sanitize_input("  01712345678  "), "01712345678")
        self.assertEqual(sanitize_input("test@example.com"), "test@example.com")
        self.assertEqual(sanitize_input("invalid<script>"), "invalidscript")

    def test_random_generators(self):
        self.assertEqual(len(get_random_name()), 8)
        self.assertTrue(get_random_email().endswith("@gmail.com"))
        self.assertTrue(get_random_phone().startswith("01"))

if __name__ == '__main__':
    unittest.main()
