"""Authenticated, password-protected project index storage."""

import base64
import copy
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT = "PANDA project vault"
AAD = b"PANDA project vault v1"
MAX_BYTES = 32 * 1024 * 1024


class VaultError(OSError):
    """A safe, user-facing failure. Never include decrypted content."""


@contextmanager
def _locked(path):
    """An OS lock, released automatically on process termination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise VaultError("Another PANDA instance is updating the project vault. Try again.") from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _derive(password, salt):
    if not isinstance(password, str) or len(password) > 1024:
        raise VaultError("Invalid project vault password.")
    try:
        return Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(password.encode("utf-8"))
    except UnicodeError as exc:
        raise VaultError("Invalid project vault password.") from exc


def _encode(data, salt, key):
    data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES // 2:
        raise VaultError("Project records are too large for the vault.")
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, data, AAD)
    b64 = lambda b: base64.b64encode(b).decode("ascii")
    return json.dumps({"format": FORMAT, "version": 1, "salt": b64(salt), "nonce": b64(nonce),
                       "ciphertext": b64(ciphertext)}, separators=(",", ":")).encode("utf-8")


def _read(path):
    with path.open("rb") as stream:
        contents = stream.read(MAX_BYTES + 1)
    if len(contents) > MAX_BYTES:
        raise VaultError("The project vault exceeds the size limit.")
    return contents


def _unpack(contents):
    try:
        obj = json.loads(contents)
        if not isinstance(obj, dict) or set(obj) != {"format", "version", "salt", "nonce", "ciphertext"}:
            raise ValueError()
        if obj["format"] != FORMAT or type(obj["version"]) is not int or obj["version"] != 1:
            raise ValueError()
        salt, nonce, cipher = [base64.b64decode(obj[k], validate=True) for k in ("salt", "nonce", "ciphertext")]
        if len(salt) != 16 or len(nonce) != 12 or len(cipher) < 16:
            raise ValueError()
        return salt, nonce, cipher
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise VaultError("The project vault is damaged or uses an unsupported format.") from exc


def _decode(contents, password):
    salt, nonce, cipher = _unpack(contents)
    key = _derive(password, salt)
    try:
        data = json.loads(AESGCM(key).decrypt(nonce, cipher, AAD))
    except (InvalidTag, ValueError, UnicodeError, RecursionError) as exc:
        raise VaultError("Wrong password or damaged project vault.") from exc
    if not isinstance(data, dict) or set(data) != {"projects", "legacy_hashes"}:
        raise VaultError("The project vault contains invalid records.")
    if not isinstance(data["projects"], dict) or "default" not in data["projects"] or not isinstance(data["legacy_hashes"], dict):
        raise VaultError("The project vault contains invalid records.")
    for pid, item in data["projects"].items():
        if not isinstance(pid, str) or not (pid == "default" or len(pid) == 32 and all(c in "0123456789abcdef" for c in pid)):
            raise VaultError("The project vault contains invalid records.")
        if not isinstance(item, dict) or set(item) != {"name", "events", "research", "documents"}:
            raise VaultError("The project vault contains invalid records.")
        if item["name"] is not None and not isinstance(item["name"], str):
            raise VaultError("The project vault contains invalid records.")
        if any(not isinstance(item[k], list) for k in ("events", "research", "documents")):
            raise VaultError("The project vault contains invalid records.")
    for name, digest in data["legacy_hashes"].items():
        parts = name.split("/")
        if (len(parts) != 2 or not (parts[0] == "default" or len(parts[0]) == 32 and
                all(c in "0123456789abcdef" for c in parts[0])) or
                parts[1] not in {"name.json", "research.json", "documents.json", "events.json"} or
                not isinstance(digest, str) or len(digest) != 64 or
                any(c not in "0123456789abcdef" for c in digest)):
            raise VaultError("The project vault contains invalid records.")
    return salt, key, data


def _replace(path, data):
    fd, temp = tempfile.mkstemp(prefix=".panda-vault-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


class Vault:
    def __init__(self, path, salt, key, data, disk_hash):
        self.path, self.salt, self._key = Path(path), salt, key
        self._data, self._disk_hash = data, disk_hash

    @property
    def data(self):
        return copy.deepcopy(self._data)

    @classmethod
    def create(cls, path, password, data):
        if not isinstance(password, str) or len(password) < 12:
            raise VaultError("Use a password with at least 12 characters.")
        path = Path(path)
        salt = os.urandom(16)
        key = _derive(password, salt)
        payload = _encode(data, salt, key)
        # Validate the serialized data before writing any vault.
        _decode(payload, password)
        with _locked(path.with_suffix(".lock")):
            if path.exists():
                raise VaultError("A project vault already exists. Unlock it instead.")
            _replace(path, payload)
            written = _read(path)
            if written != payload:
                raise VaultError("Could not verify the saved project vault.")
        return cls(path, salt, key, copy.deepcopy(data), hashlib.sha256(payload).digest())

    @classmethod
    def open(cls, path, password):
        path = Path(path)
        data = _read(path)
        salt, key, decoded = _decode(data, password)
        return cls(path, salt, key, decoded, hashlib.sha256(data).digest())

    def update(self, data):
        payload = _encode(data, self.salt, self._key)
        with _locked(self.path.with_suffix(".lock")):
            if hashlib.sha256(_read(self.path)).digest() != self._disk_hash:
                raise VaultError("Project vault changed in another PANDA window. Restart PANDA before saving.")
            _replace(self.path, payload)
        self._disk_hash = hashlib.sha256(payload).digest()
        self._data = copy.deepcopy(data)

    def verify_current(self):
        with _locked(self.path.with_suffix(".lock")):
            if hashlib.sha256(_read(self.path)).digest() != self._disk_hash:
                raise VaultError("Project vault changed in another PANDA window. Restart PANDA.")
