import os
import hashlib
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305


class SharedSecretCipher:
    """
    Authenticated symmetric payload wrapper (ChaCha20-Poly1305) using a
    SHA-256 derived key. Note: This is a lightweight symmetric wrapper,
    not standard NIP-44 secp256k1 ECDH + HKDF.
    """

    VERSION_BYTE = 0x02

    @staticmethod
    def derive_key(secret_a: str, secret_b: str) -> bytes:
        combined = f"{secret_a}:{secret_b}".encode("utf-8")
        return hashlib.sha256(combined).digest()

    @classmethod
    def seal(cls, payload: str, shared_key: bytes) -> bytes:
        chacha = ChaCha20Poly1305(shared_key)
        nonce = os.urandom(12)
        ciphertext = chacha.encrypt(nonce, payload.encode("utf-8"), None)
        return bytes([cls.VERSION_BYTE]) + nonce + ciphertext

    @classmethod
    def unseal(cls, data: bytes, shared_key: bytes) -> str:
        if not data or data[0] != cls.VERSION_BYTE:
            raise ValueError("Unsupported ciphertext version header")
        nonce = data[1:13]
        ciphertext = data[13:]
        chacha = ChaCha20Poly1305(shared_key)
        return chacha.decrypt(nonce, ciphertext, None).decode("utf-8")