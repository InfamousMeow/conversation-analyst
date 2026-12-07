import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import panda_projects as projects
import panda_vault


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.patches = [patch.object(projects, "PROJECTS", self.root / "projects"),
                        patch.object(projects, "APP_DIR", self.root),
                        patch.object(projects, "_vault", None)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.password = "a synthetic strong password"
        self.secret = "sensitive sample research and contact"

    def old_data(self):
        project = projects.create_project("Private project")
        projects.add_record(project, "research", {"query": self.secret, "sources": []})
        projects.add_record(project, "events", {"label": self.secret})
        projects.add_record("default", "documents", self.secret)
        return project

    def test_migrate_reopen_and_new_updates(self):
        pid = self.old_data()
        legacy = projects.PROJECTS / pid / "research.json"
        before = legacy.read_bytes()
        projects.enable_vault(self.password)
        self.assertNotIn(self.secret.encode(), projects.vault_path().read_bytes())
        self.assertEqual(legacy.read_bytes(), before)
        self.assertEqual(projects.index(pid, "research")[0]["query"], self.secret)
        projects.add_record(pid, "events", {"label": "new event"})
        projects.create_project("New secure project")
        projects._vault = None
        with self.assertRaises(panda_vault.VaultError):
            projects.projects()
        with self.assertRaises(panda_vault.VaultError):
            projects.unlock_vault("wrong password")
        projects.unlock_vault(self.password)
        self.assertEqual(projects.index(pid, "events")[0]["label"], "new event")
        self.assertEqual(projects.projects()[pid], "Private project")
        self.assertEqual(projects.index("default", "documents"), [self.secret])
        self.assertEqual(projects.remove_legacy_records(), 4)
        self.assertFalse(legacy.exists())
        self.assertEqual(projects.index(pid, "research")[0]["query"], self.secret)

    def test_migration_bad_json_leaves_everything(self):
        path = projects.PROJECTS / "default" / "research.json"
        path.parent.mkdir(parents=True)
        path.write_text("invalid")
        with self.assertRaises(panda_vault.VaultError):
            projects.enable_vault(self.password)
        self.assertFalse(projects.vault_exists())
        self.assertEqual(path.read_text(), "invalid")

    def test_changed_old_file_refuses_all_cleanup(self):
        pid = self.old_data()
        projects.enable_vault(self.password)
        changed = projects.PROJECTS / pid / "research.json"
        changed.write_text("new external data")
        with self.assertRaises(panda_vault.VaultError):
            projects.remove_legacy_records()
        self.assertEqual(changed.read_text(), "new external data")
        self.assertTrue((projects.PROJECTS / pid / "name.json").exists())

    def test_stale_instance_cannot_overwrite(self):
        pid = self.old_data()
        projects.enable_vault(self.password)
        first = projects._vault
        second = panda_vault.Vault.open(projects.vault_path(), self.password)
        projects.add_record(pid, "events", {"label": "new"})
        snapshot = second.data
        snapshot["projects"][pid]["events"] = []
        with self.assertRaises(panda_vault.VaultError):
            second.update(snapshot)
        self.assertEqual(projects._vault, first)
        projects._vault = None
        projects.unlock_vault(self.password)
        self.assertEqual(projects.index(pid, "events")[0]["label"], "new")

    def test_failed_write_keeps_old_vault_and_memory(self):
        pid = self.old_data()
        projects.enable_vault(self.password)
        before = projects.vault_path().read_bytes()
        before_events = projects.index(pid, "events")
        with patch.object(panda_vault, "_replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                projects.add_record(pid, "events", {"label": "not saved"})
        self.assertEqual(projects.vault_path().read_bytes(), before)
        self.assertEqual(projects.index(pid, "events"), before_events)

    def test_tampered_vault_fails_closed(self):
        self.old_data()
        projects.enable_vault(self.password)
        obj = json.loads(projects.vault_path().read_text())
        cipher = obj["ciphertext"]
        obj["ciphertext"] = ("A" if cipher[0] != "A" else "B") + cipher[1:]
        projects.vault_path().write_text(json.dumps(obj))
        projects._vault = None
        with self.assertRaises(panda_vault.VaultError):
            projects.unlock_vault(self.password)
        with self.assertRaises(panda_vault.VaultError):
            projects.add_record("default", "events", {"label": "lost"})

    def test_other_instance_and_duplicates_are_safe(self):
        projects.enable_vault(self.password)
        with self.assertRaises(panda_vault.VaultError):
            panda_vault.Vault.create(projects.vault_path(), self.password, projects._vault.data)
        projects.add_record("default", "events", {"label": "A"})
        projects.add_record("default", "events", {"label": "A"})
        self.assertEqual(projects.index("default", "events"), [{"label": "A"}])

    def test_lock_rejects_simultaneous_writer(self):
        if __import__("os").name == "nt":
            self.skipTest("The Linux lock check needs POSIX flock")
        projects.enable_vault(self.password)
        lock_path = projects.vault_path().with_suffix(".lock")
        with panda_vault._locked(lock_path):
            with self.assertRaises(panda_vault.VaultError):
                projects.add_record("default", "events", {"label": "blocked"})
        self.assertEqual(projects.index("default", "events"), [])
        projects.add_record("default", "events", {"label": "saved"})
        self.assertEqual(projects.index("default", "events")[0]["label"], "saved")

    def test_reject_symlink_in_migration(self):
        folder = projects.PROJECTS / "default"
        folder.mkdir(parents=True)
        target = self.root / "outside"
        target.write_text("[]")
        try:
            (folder / "research.json").symlink_to(target)
        except OSError:
            self.skipTest("Symlink support unavailable")
        with self.assertRaises(panda_vault.VaultError):
            projects.enable_vault(self.password)
        self.assertFalse(projects.vault_exists())
        self.assertTrue(target.exists())


if __name__ == "__main__":
    unittest.main()
