"""Rotate a leaked console token without printing secrets or losing encrypted keys."""
from __future__ import annotations

import base64
import datetime
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile

from dotenv import dotenv_values, set_key


def _cipher(secret, salt):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    key = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(secret.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def rotate(root: Path, backup_root: Path):
    root, backup_root = root.resolve(), backup_root.resolve()
    env_path, credentials = root / ".env", root / "data" / "credentials.enc"
    if not env_path.is_file():
        raise ValueError("Existing .env is required")
    values = dotenv_values(env_path)
    old_secret = values.get("AURA_SECRET_KEY") or values.get("AURA_SERVER_AUTH_TOKEN")
    new_secret = values.get("AURA_SECRET_KEY") or secrets.token_urlsafe(48)
    new_token = secrets.token_urlsafe(48)
    decoded = None
    document = None
    if credentials.is_file():
        if not old_secret:
            raise ValueError("Cannot rotate while the encrypted key-store secret is unavailable")
        document = json.loads(credentials.read_text(encoding="utf-8"))
        salt = base64.b64decode(document["salt"])
        # Strict decryption BEFORE mutation; CredentialStore's graceful-load path is inappropriate here.
        decoded = _cipher(old_secret, salt).decrypt(document["keys"].encode())
        if not isinstance(json.loads(decoded), dict):
            raise ValueError("Invalid credential document")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_root / stamp
    backup.mkdir(parents=True, exist_ok=False)
    shutil.copy2(env_path, backup / "env.backup")
    if credentials.is_file():
        shutil.copy2(credentials, backup / "credentials.enc.backup")
    env_fd, env_temp_name = tempfile.mkstemp(prefix=".aura-env-", dir=root)
    os.close(env_fd)
    env_temp = Path(env_temp_name)
    credential_temp = None
    try:
        env_temp.write_bytes(env_path.read_bytes())
        set_key(str(env_temp), "AURA_SERVER_AUTH_TOKEN", new_token)
        set_key(str(env_temp), "AURA_SECRET_KEY", new_secret)
        if decoded is not None and old_secret != new_secret:
            salt = secrets.token_bytes(16)
            document = {"version": 1, "salt": base64.b64encode(salt).decode(),
                        "keys": _cipher(new_secret, salt).encrypt(decoded).decode()}
            assert _cipher(new_secret, salt).decrypt(document["keys"].encode()) == decoded
            fd, name = tempfile.mkstemp(prefix=".aura-keys-", dir=credentials.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(document, handle)
                handle.flush()
                os.fsync(handle.fileno())
            credential_temp = Path(name)
            os.replace(credential_temp, credentials)
        os.replace(env_temp, env_path)
        report = {"rotated": True, "backup_directory": str(backup),
                  "encrypted_keys_preserved": decoded is not None,
                  "restart_required": True, "clients": "Launcher reads .env; re-pair external clients with the new token"}
        (backup / "rotation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    except Exception:
        shutil.copy2(backup / "env.backup", env_path)
        if (backup / "credentials.enc.backup").is_file():
            shutil.copy2(backup / "credentials.enc.backup", credentials)
        raise
    finally:
        env_temp.unlink(missing_ok=True)
        if credential_temp is not None:
            credential_temp.unlink(missing_ok=True)


if __name__ == "__main__":
    # Backups are private and outside the repository/HTTP-serving surface.
    target = Path(__file__).resolve().parents[1]
    backups = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aura" / "phase18-backups"
    print(json.dumps(rotate(target, backups), ensure_ascii=True))
