import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panda_credentials as creds
import panda_projects


class MemoryBackend:
    def __init__(self):
        self.value = None
        self.failed = False

    def set_password(self, service, account, value):
        assert service == creds.SERVICE and account == creds.ACCOUNT
        if self.failed:
            raise OSError("sensitive backend data")
        self.value = value

    def get_password(self, service, account):
        assert service == creds.SERVICE and account == creds.ACCOUNT
        if self.failed:
            raise OSError("sensitive backend data")
        return self.value

    def delete_password(self, service, account):
        assert service == creds.SERVICE and account == creds.ACCOUNT
        self.value = None


class CredentialsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "openrouter_key.txt"
        self.backend = MemoryBackend()
        self.backend_patch = patch.object(creds, "_windows_backend", return_value=self.backend)
        self.backend_patch.start()
        self.addCleanup(self.backend_patch.stop)
        self.secret = "sk-synthetic-key"

    def test_migration_preserves_until_matching_confirmed(self):
        self.path.write_text(self.secret)
        creds.save_stored_key(creds.read_legacy(self.path))
        self.assertEqual(self.backend.value, self.secret)
        self.assertTrue(self.path.exists())
        self.backend.value = "different key"
        with self.assertRaises(creds.CredentialError):
            creds.remove_matching_legacy(self.path)
        self.assertEqual(self.path.read_text(), self.secret)
        self.backend.value = self.secret
        creds.remove_matching_legacy(self.path)
        self.assertFalse(self.path.exists())
        self.assertEqual(creds.get_stored_key(), self.secret)

    def test_failed_save_or_verification_keeps_legacy(self):
        self.path.write_text(self.secret)
        self.backend.failed = True
        with self.assertRaises(creds.CredentialError) as error:
            creds.save_stored_key(self.secret)
        self.assertNotIn(self.secret, str(error.exception))
        with self.assertRaises(creds.CredentialError):
            creds.remove_matching_legacy(self.path)
        self.assertEqual(self.path.read_text(), self.secret)
        self.backend.failed = False
        with patch.object(self.backend, "get_password", return_value="not the saved value"):
            with self.assertRaises(creds.CredentialError):
                creds.save_stored_key(self.secret)
        self.assertEqual(self.path.read_text(), self.secret)

    def test_resolution_priority_and_provider_isolation(self):
        self.path.write_text("old-key")
        self.backend.value = self.secret
        with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL}, clear=True):
            creds.configure_openrouter(self.path)
            self.assertEqual(os.environ["PANDA_API_KEY"], self.secret)
        with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL, "PANDA_API_KEY": "explicit"}, clear=True):
            creds.configure_openrouter(self.path)
            self.assertEqual(os.environ["PANDA_API_KEY"], "explicit")
        with patch.dict(os.environ, {"PANDA_BASE_URL": "http://localhost:1337/v1"}, clear=True):
            creds.configure_openrouter(self.path)
            self.assertNotIn("PANDA_API_KEY", os.environ)
        self.backend.value = None
        with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL}, clear=True):
            creds.configure_openrouter(self.path)
            self.assertEqual(os.environ["PANDA_API_KEY"], "old-key")

    def test_failing_backend_does_not_silently_fall_back(self):
        self.path.write_text(self.secret)
        self.backend.failed = True
        with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL}, clear=True):
            with self.assertRaises(creds.CredentialError):
                creds.configure_openrouter(self.path)
            self.assertNotIn("PANDA_API_KEY", os.environ)
        self.assertEqual(self.path.read_text(), self.secret)

    def test_remove_and_invalid_input(self):
        with self.assertRaises(creds.CredentialError):
            creds.save_stored_key("x\ny")
        self.assertFalse(creds.remove_stored_key())
        creds.save_stored_key(self.secret)
        self.assertTrue(creds.remove_stored_key())
        self.assertIsNone(creds.get_stored_key())

    def test_non_windows_legacy_support(self):
        self.path.write_text(self.secret)
        with patch.object(creds, "_windows_backend", return_value=None):
            with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL}, clear=True):
                creds.configure_openrouter(self.path)
                self.assertEqual(os.environ["PANDA_API_KEY"], self.secret)
            with self.assertRaises(creds.CredentialError):
                creds.save_stored_key(self.secret)

    def test_project_settings_switch_do_not_send_key_to_local_server(self):
        with patch.dict(os.environ, {"PANDA_BASE_URL": creds.OPENROUTER_URL, "PANDA_API_KEY": self.secret}, clear=True):
            panda_projects.apply_model_settings({"provider": "Jan", "model": "example"})
            self.assertEqual(os.environ["PANDA_API_KEY"], "jan")
            creds.configure_openrouter(self.path)
            self.assertEqual(os.environ["PANDA_API_KEY"], "jan")


if __name__ == "__main__":
    unittest.main()
