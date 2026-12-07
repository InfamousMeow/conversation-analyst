"""OpenRouter credentials backed by the current Windows user's Credential Manager."""

import hmac
import os
import sys
from pathlib import Path

SERVICE = "PANDA Conversation Analyst OpenRouter"
ACCOUNT = "OpenRouter API key"
OPENROUTER_URL = "https://openrouter.ai/api/v1"


class CredentialError(RuntimeError):
    """Safe, user-facing error without credential data."""


def _windows_backend():
    if sys.platform != "win32":
        return None
    try:
        from keyring.backends.Windows import WinVaultKeyring
        backend = WinVaultKeyring()
        # Do not allow configured third-party or plaintext keyring backends.
        backend.persist = "local machine"
        return backend
    except Exception as exc:
        raise CredentialError("Windows Credential Manager is unavailable. Restart PANDA and check Windows.") from exc


def get_stored_key():
    backend = _windows_backend()
    if backend is None:
        return None
    try:
        return backend.get_password(SERVICE, ACCOUNT)
    except Exception as exc:
        raise CredentialError("Could not read the key from Windows Credential Manager.") from exc


def save_stored_key(key):
    if not isinstance(key, str) or not key.strip() or len(key) > 2048 or "\n" in key or "\r" in key:
        raise CredentialError("Enter a single-line OpenRouter key.")
    backend = _windows_backend()
    if backend is None:
        raise CredentialError("Windows Credential Manager is available only on Windows.")
    key = key.strip()
    try:
        backend.set_password(SERVICE, ACCOUNT, key)
        retrieved = backend.get_password(SERVICE, ACCOUNT)
        if not isinstance(retrieved, str) or not hmac.compare_digest(retrieved.encode("utf-8"), key.encode("utf-8")):
            raise CredentialError("The stored key could not be verified. Keep the original key file.")
    except CredentialError:
        raise
    except Exception as exc:
        raise CredentialError("Could not save or verify the key in Windows Credential Manager.") from exc


def remove_stored_key():
    backend = _windows_backend()
    if backend is None:
        raise CredentialError("Windows Credential Manager is available only on Windows.")
    try:
        if backend.get_password(SERVICE, ACCOUNT) is None:
            return False
        backend.delete_password(SERVICE, ACCOUNT)
        return True
    except Exception as exc:
        raise CredentialError("Could not remove the key from Windows Credential Manager.") from exc


def read_legacy(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError) as exc:
        raise CredentialError("Could not read openrouter_key.txt.") from exc


def remove_matching_legacy(path):
    """Remove only a file whose bytes match the current verified stored credential."""
    path = Path(path)
    if not path.exists():
        raise CredentialError("There is no openrouter_key.txt to remove.")
    if path.is_symlink():
        raise CredentialError("The key file is a symbolic link. Remove it manually if appropriate.")
    legacy = read_legacy(path)
    stored = get_stored_key()
    if not legacy or not stored or not hmac.compare_digest(legacy.encode("utf-8"), stored.encode("utf-8")):
        raise CredentialError("The key file and stored key do not match. The key file was kept.")
    try:
        path.unlink()
    except OSError as exc:
        raise CredentialError("Could not remove openrouter_key.txt. Check its permissions.") from exc


def configure_openrouter(path):
    """Resolve the key only for the OpenRouter endpoint; explicit environment wins."""
    if os.environ.get("PANDA_BASE_URL", "").rstrip("/") != OPENROUTER_URL:
        return
    if os.environ.get("PANDA_API_KEY"):
        return
    if "PANDA_API_KEY" not in os.environ and os.environ.get("JAN_API_KEY"):
        return
    stored = get_stored_key()
    key = stored or read_legacy(path)
    if key:
        os.environ["PANDA_API_KEY"] = key
