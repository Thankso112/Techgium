"""AES-256-GCM per-node crypto provider supporting crypto-shredding."""

from __future__ import annotations

import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from contextforge.domain.interfaces import EncryptedPayload


class AESGCMCryptoProvider:
    """Symmetric authenticated encryption using one 256-bit key per logical node."""

    KEY_BYTES = 32
    NONCE_BYTES = 12

    def generate_key(self) -> bytes:
        """Generate a fresh 256-bit random AES-GCM key."""
        return AESGCM.generate_key(bit_length=256)

    def hash_text(self, text: str) -> str:
        """Return SHA-256 hex digest of UTF-8 text."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def encrypt(
        self,
        key: bytes,
        plaintext: str,
        associated_data: bytes = b"",
    ) -> EncryptedPayload:
        """Encrypt UTF-8 plaintext with a random 96-bit nonce."""
        aesgcm = AESGCM(key)
        nonce = os.urandom(self.NONCE_BYTES)
        ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), associated_data)
        return EncryptedPayload(
            ciphertext=ciphertext,
            nonce=nonce,
            plaintext_hash=self.hash_text(plaintext),
        )

    def decrypt(
        self,
        key: bytes,
        ciphertext: bytes,
        nonce: bytes,
        associated_data: bytes = b"",
    ) -> str:
        """Decrypt AES-GCM ciphertext back to UTF-8 text."""
        aesgcm = AESGCM(key)
        plaintext_bytes = aesgcm.decrypt(nonce, ciphertext, associated_data)
        return plaintext_bytes.decode("utf-8")
