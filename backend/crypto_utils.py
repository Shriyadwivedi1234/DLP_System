"""Encryption + hashing utilities."""
import hashlib
import os
from cryptography.fernet import Fernet

_KEY = os.environ.get("ENCRYPTION_KEY", "").encode()
_fernet = Fernet(_KEY)


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet.encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    return _fernet.decrypt(data)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def keccak_like(data: str) -> str:
    """Used as pseudo tx/block hashes."""
    return "0x" + hashlib.sha256(data.encode()).hexdigest()
