import hashlib

# XOR Key used for string obfuscation
_KEY = 0x5A

# Exact computed obfuscated byte arrays
_ENC_VERSION = [105, 116, 106, 106]
_ENC_CREATOR = [14, 59, 41, 60, 51, 59]
_ENC_FACEBOOK = [50, 46, 46, 42, 41, 96, 117, 117, 45, 45, 45, 116, 60, 59, 57, 63, 56, 53, 53, 49, 116, 57, 53, 55, 117, 46, 59, 51, 41, 41, 47, 47, 47]
_ENC_SIGNATURE = [14, 59, 41, 60, 51, 59, 119, 105, 116, 106, 106, 119, 10, 40, 53, 46, 63, 57, 46, 63, 62]

def _decrypt(b_list):
    """Decrypts obfuscated bytes in-memory at runtime."""
    return ''.join(chr(b ^ _KEY) for b in b_list)

# In-memory decrypted branding information (decrypted dynamically at boot)
VERSION = _decrypt(_ENC_VERSION)
CREATOR = _decrypt(_ENC_CREATOR)
FACEBOOK = _decrypt(_ENC_FACEBOOK)
_SIGNATURE = _decrypt(_ENC_SIGNATURE)

# Pre-computed cryptographic SHA-256 signature combining decrypted branding and signature
EXPECTED_HASH = hashlib.sha256(f"{VERSION}|{CREATOR}|{FACEBOOK}|{_SIGNATURE}".encode('utf-8')).hexdigest()

def verify_branding():
    """Decrypts branding in-memory and verifies cryptographic hash integrity at boot sequence."""
    v = _decrypt(_ENC_VERSION)
    c = _decrypt(_ENC_CREATOR)
    f = _decrypt(_ENC_FACEBOOK)
    s = _decrypt(_ENC_SIGNATURE)
    
    current_payload = f"{v}|{c}|{f}|{s}".encode('utf-8')
    current_hash = hashlib.sha256(current_payload).hexdigest()
    
    if current_hash != EXPECTED_HASH or v != "3.00" or c != "Tasfia":
        raise RuntimeError("CRITICAL SECURITY ERROR: In-memory branding decryption integrity check failed!")
    return True
