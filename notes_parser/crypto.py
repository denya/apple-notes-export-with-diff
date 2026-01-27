"""Cryptographic helpers for Notes decryption."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.keywrap import aes_key_unwrap

EMPTY_IV = bytes([0] * 16)


@dataclass
class AppleDecrypter:
    passwords: list[str] = field(default_factory=list)
    successful_passwords: list[str] = field(default_factory=list)
    logger: Any | None = None
    _warned_about_empty_password_list: bool = False

    def add_passwords_from_file(self, password_file: str | None) -> int:
        if not password_file:
            return len(self.passwords)
        self.passwords = [line.rstrip("\n") for line in open(password_file, encoding="utf-8")]
        return len(self.passwords)

    def add_password(self, password: str | None) -> None:
        if password:
            self.passwords.append(password)

    def _log(self, msg: str) -> None:
        if self.logger:
            try:
                self.logger.debug(msg)
            except Exception:
                pass

    def generate_key_encrypting_key(
        self,
        password: str | bytes,
        salt: bytes,
        iterations: int,
        key_size: int = 16,
        hash_function: hashes.HashAlgorithm | None = None,
    ) -> bytes | None:
        hash_function = hash_function or hashes.SHA256()
        try:
            if isinstance(password, str):
                password_bytes = password.encode("utf-8")
            else:
                password_bytes = password
            kdf = PBKDF2HMAC(
                algorithm=hash_function,
                length=key_size,
                salt=salt,
                iterations=iterations,
            )
            return kdf.derive(password_bytes)
        except Exception:
            return None

    def aes_key_unwrap(self, wrapped_key: bytes, key_encrypting_key: bytes) -> bytes | None:
        try:
            return aes_key_unwrap(key_encrypting_key, wrapped_key)
        except Exception:
            return None

    def aes_cbc_decrypt(
        self,
        key: bytes,
        encrypted_data: bytes,
        iv: bytes = EMPTY_IV,
    ) -> bytes | None:
        if not key or not iv or not encrypted_data:
            return None
        try:
            cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
            decryptor = cipher.decryptor()
            return decryptor.update(encrypted_data) + decryptor.finalize()
        except Exception:
            return None

    def aes_gcm_decrypt(
        self,
        key: bytes,
        iv: bytes,
        tag: bytes,
        encrypted_data: bytes,
    ) -> bytes | None:
        if not key or not iv or not tag or encrypted_data is None:
            return None
        try:
            aesgcm = AESGCM(key)
            return aesgcm.decrypt(iv, encrypted_data + tag, None)
        except Exception:
            return None

    def decrypt_with_password(
        self,
        password: str,
        salt: bytes,
        iterations: int,
        wrapped_key: bytes,
        iv: bytes,
        tag: bytes,
        data: bytes,
        debug_text: str | None = None,
    ) -> dict[str, Any] | None:
        self._log(f"Apple Decrypter: {debug_text} Attempting decryption.")
        kek = self.generate_key_encrypting_key(password, salt, iterations)
        if not kek:
            return None
        unwrapped_key = self.aes_key_unwrap(wrapped_key, kek)
        if not unwrapped_key:
            return None
        plaintext = self.aes_gcm_decrypt(unwrapped_key, iv, tag, data)
        if plaintext is None:
            return None
        return {"plaintext": plaintext, "password": password}

    def check_cryptographic_settings(
        self,
        password: str,
        salt: bytes,
        iterations: int,
        wrapped_key: bytes,
    ) -> bool:
        kek = self.generate_key_encrypting_key(password, salt, iterations)
        if not kek:
            return False
        unwrapped_key = self.aes_key_unwrap(wrapped_key, kek)
        if unwrapped_key and password not in self.successful_passwords:
            self.successful_passwords.append(password)
        return unwrapped_key is not None

    def decrypt(
        self,
        salt: bytes,
        iterations: int,
        wrapped_key: bytes,
        iv: bytes,
        tag: bytes,
        data: bytes,
        debug_text: str | None = None,
    ) -> dict[str, Any] | None:
        if not self.passwords and not self._warned_about_empty_password_list:
            self._warned_about_empty_password_list = True
        # try known good passwords first
        for password in list(self.successful_passwords):
            result = self.decrypt_with_password(
                password, salt, iterations, wrapped_key, iv, tag, data, debug_text
            )
            if result:
                return result
        for password in list(self.passwords):
            result = self.decrypt_with_password(
                password, salt, iterations, wrapped_key, iv, tag, data, debug_text
            )
            if result:
                if password not in self.successful_passwords:
                    self.successful_passwords.append(password)
                return result
        return None
