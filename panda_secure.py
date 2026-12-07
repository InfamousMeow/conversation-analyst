"""Password-protected chat files. Legacy JSON is never modified by this module."""

import base64
import json
import os
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT = "PANDA encrypted chat"
VERSION = 1
MAX_BYTES = 24 * 1024 * 1024
AAD = b"PANDA encrypted chat v1"


class InvalidChat(ValueError):
    """Invalid encrypted file, incorrect password, or damaged ciphertext."""


def chat_path(directory, name):
    import jan_chat
    return Path(directory) / (jan_chat._safe_name(name) + ".panda")


def _key(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str) or len(password) > 1024:
        raise ValueError("Invalid password.")
    return Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(password.encode("utf-8"))


def save_chat(directory, name, transcript, password):
    if not isinstance(password, str) or len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")
    payload = json.dumps(transcript, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_BYTES // 2:
        raise ValueError("Chat is too large to save.")
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = AESGCM(_key(password, salt)).encrypt(nonce, payload, AAD)
    envelope = {"format": FORMAT, "version": VERSION,
                "salt": base64.b64encode(salt).decode("ascii"),
                "nonce": base64.b64encode(nonce).decode("ascii"),
                "ciphertext": base64.b64encode(ciphertext).decode("ascii")}
    path = chat_path(directory, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".panda-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(envelope, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return path


def load_chat(directory, name, password):
    path = chat_path(directory, name)
    if not path.exists():
        return None
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    try:
        if len(data) > MAX_BYTES:
            raise ValueError()
        obj = json.loads(data)
        if not isinstance(obj, dict) or set(obj) != {"format", "version", "salt", "nonce", "ciphertext"}:
            raise ValueError()
        if obj["format"] != FORMAT or type(obj["version"]) is not int or obj["version"] != VERSION:
            raise ValueError()
        salt, nonce, ciphertext = [base64.b64decode(obj[key], validate=True) for key in ("salt", "nonce", "ciphertext")]
        if len(salt) != 16 or len(nonce) != 12 or len(ciphertext) < 16:
            raise ValueError()
        plaintext = AESGCM(_key(password, salt)).decrypt(nonce, ciphertext, AAD)
        result = json.loads(plaintext)
        if not isinstance(result, list):
            raise ValueError()
        return result
    except (ValueError, TypeError, KeyError, OverflowError, InvalidTag, UnicodeError, RecursionError) as exc:
        raise InvalidChat("Wrong password or damaged/unsupported encrypted chat.") from exc


def list_chats(directory):
    """Return (name, format) without exposing or reading chat contents."""
    path = Path(directory)
    if not path.is_dir():
        return []
    import jan_chat
    return sorted(((item.stem, "encrypted" if item.suffix == ".panda" else "legacy JSON")
                   for item in path.iterdir() if item.is_file() and not item.is_symlink()
                   and item.suffix in {".panda", ".json"} and jan_chat._safe_name(item.stem) == item.stem),
                  key=lambda x: (x[0].casefold(), x[1]))
