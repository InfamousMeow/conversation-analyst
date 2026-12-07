"""Local project indexes and GUI preferences. Datasets stay in the agent's memory."""

import json
import hashlib
import copy
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import panda_vault

APP_DIR = Path(__file__).resolve().parent
PROJECTS = APP_DIR / "panda_projects"
SETTINGS = APP_DIR / "panda_settings.json"
PROVIDERS = {
    "OpenRouter": ("https://openrouter.ai/api/v1", "openrouter/free", "32768"),
    "Jan": ("http://localhost:1337/v1", "", "16384"),
    "Ollama": ("http://localhost:11434/v1", "qwen3:8b", "16384"),
}


KINDS = ("research", "documents", "events")
_vault = None


def vault_path():
    return PROJECTS / ".project-vault.panda"


def vault_exists():
    return vault_path().exists()


def vault_enabled():
    return _vault is not None


def _current_vault():
    if _vault is None and vault_exists():
        raise panda_vault.VaultError("Unlock the project vault before using projects.")
    return _vault


def _valid_project(key):
    return key == "default" or (len(key) == 32 and all(c in "0123456789abcdef" for c in key))


def _legacy_snapshot():
    result = {"projects": {"default": {"name": "Personal desk", **{kind: [] for kind in KINDS}}},
              "legacy_hashes": {}}
    if not PROJECTS.exists():
        return result
    for folder in PROJECTS.iterdir():
        if not _valid_project(folder.name):
            continue
        if folder.is_symlink() or not folder.is_dir():
            raise panda_vault.VaultError("A project folder cannot be safely read. The old files were kept.")
        item = {"name": "Personal desk" if folder.name == "default" else None,
                **{kind: [] for kind in KINDS}}
        names = ("name", *KINDS) if folder.name != "default" else KINDS
        for kind in names:
            path = folder / (kind + ".json")
            if path.is_symlink():
                raise panda_vault.VaultError("A project record is a symbolic link. The old files were kept.")
            if not path.exists():
                continue
            try:
                with path.open("rb") as stream:
                    raw = stream.read(panda_vault.MAX_BYTES + 1)
                if len(raw) > panda_vault.MAX_BYTES:
                    raise ValueError()
                value = json.loads(raw)
                if (kind == "name" and not isinstance(value, str)) or (kind != "name" and not isinstance(value, list)):
                    raise ValueError()
            except (OSError, ValueError, UnicodeError, RecursionError) as exc:
                raise panda_vault.VaultError("A project record is unreadable or invalid. The old files were kept.") from exc
            item[kind] = value
            result["legacy_hashes"][folder.name + "/" + kind + ".json"] = hashlib.sha256(raw).hexdigest()
        result["projects"][folder.name] = item
    return result


def enable_vault(password):
    global _vault
    if _vault is not None or vault_exists():
        raise panda_vault.VaultError("A project vault already exists.")
    snapshot = _legacy_snapshot()
    _vault = panda_vault.Vault.create(vault_path(), password, snapshot)


def unlock_vault(password):
    global _vault
    _vault = panda_vault.Vault.open(vault_path(), password)


def remove_legacy_records():
    vault = _current_vault()
    if vault is None:
        raise panda_vault.VaultError("Protect projects before removing old copies.")
    vault.verify_current()
    entries = vault.data["legacy_hashes"]
    paths = []
    for name, expected in entries.items():
        parts = name.split("/")
        if (len(parts) != 2 or not _valid_project(parts[0]) or
                parts[1] not in {"name.json", *(kind + ".json" for kind in KINDS)} or
                not isinstance(expected, str)):
            raise panda_vault.VaultError("Invalid cleanup record. No old files were removed.")
        folder = PROJECTS / parts[0]
        path = folder / parts[1]
        if folder.is_symlink() or path.is_symlink():
            raise panda_vault.VaultError("An old record is a symbolic link. No old files were removed.")
        if not path.exists():
            continue
        try:
            with path.open("rb") as stream:
                raw = stream.read(panda_vault.MAX_BYTES + 1)
        except OSError as exc:
            raise panda_vault.VaultError("An old record could not be checked. No old files were removed.") from exc
        if hashlib.sha256(raw).hexdigest() != expected:
            raise panda_vault.VaultError("An old record has changed since migration. No old files were removed.")
        paths.append(path)
    removed = 0
    try:
        for path in paths:
            path.unlink()
            removed += 1
    except OSError as exc:
        raise panda_vault.VaultError(f"Only {removed} old records were removed. Check file permissions and retry.") from exc
    return removed


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".panda-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def projects():
    vault = _current_vault()
    if vault:
        return {key: item["name"] for key, item in vault.data["projects"].items()
                if isinstance(item["name"], str) and item["name"]}
    result = {"default": "Personal desk"}
    if PROJECTS.is_dir():
        for folder in sorted(PROJECTS.iterdir()):
            if folder.is_dir() and len(folder.name) == 32 and all(c in "0123456789abcdef" for c in folder.name):
                name = read_json(folder / "name.json", None)
                if isinstance(name, str) and name:
                    result[folder.name] = name
    return result


def create_project(name):
    key = uuid4().hex
    vault = _current_vault()
    if vault:
        data = vault.data
        data["projects"][key] = {"name": name, **{kind: [] for kind in KINDS}}
        vault.update(data)
    else:
        write_json(PROJECTS / key / "name.json", name)
    return key


def index(project, kind):
    if kind not in KINDS or not _valid_project(project):
        raise ValueError("Invalid project or record type.")
    vault = _current_vault()
    if vault:
        item = vault.data["projects"].get(project)
        return copy.deepcopy(item[kind]) if item else []
    data = read_json(PROJECTS / project / (kind + ".json"), [])
    return data if isinstance(data, list) else []


def add_record(project, kind, value):
    items = [item for item in index(project, kind) if item != value]
    vault = _current_vault()
    if vault:
        data = vault.data
        if project not in data["projects"]:
            raise panda_vault.VaultError("The active project is unavailable.")
        data["projects"][project][kind] = [value, *items][:100]
        vault.update(data)
    else:
        write_json(PROJECTS / project / (kind + ".json"), [value, *items][:100])


def chat_folder(project):
    # Preserve existing saved sessions in the original default folder.
    return APP_DIR / "sessions" if project == "default" else PROJECTS / project / "sessions"


def model_settings():
    value = read_json(SETTINGS, {})
    return value if isinstance(value, dict) else {}


def apply_model_settings(settings):
    provider = settings.get("provider")
    if provider not in PROVIDERS:
        return
    url, default_model, context = PROVIDERS[provider]
    previous_url = os.environ.get("PANDA_BASE_URL")
    model = settings.get("model") or default_model
    key = provider.lower()
    if provider == "OpenRouter":
        key = os.environ.get("PANDA_API_KEY", "") if previous_url == url else ""
    os.environ.update(PANDA_BASE_URL=url, PANDA_MODEL=model, PANDA_API_KEY=key, PANDA_CONTEXT_WINDOW=context)
    if previous_url != url:
        os.environ["PANDA_REASONING"] = "low" if provider == "OpenRouter" else ""
        os.environ["PANDA_TURN_SECONDS"] = "300" if provider == "OpenRouter" else "1200"
