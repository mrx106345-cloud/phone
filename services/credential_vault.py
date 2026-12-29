"""Encrypted credential vault (Fernet/AES-128-CBC + HMAC).

The master key is stored in `data_root()/.master_key` (chmod 0600 where possible),
separate from `.env`; set `CREDENTIAL_MASTER_KEY` to supply it externally (e.g. a
Windows DPAPI/secret manager). Values are Fernet tokens in `credentials.enc.json`.

Honest scope: this protects secrets at rest from casual copying/backup leaks. It
does not defend against malware running as the same user that can read the key.
"""
import os
import json
import stat
import logging

logger = logging.getLogger("phonebot.vault")

try:
    from cryptography.fernet import Fernet, InvalidToken
except Exception:  # pragma: no cover
    Fernet = None
    InvalidToken = Exception

import paths

VAULT_FILE = "credentials.enc.json"


def master_key_path() -> str:
    return os.path.join(paths.data_root(), ".master_key")


def vault_path() -> str:
    return os.path.join(paths.data_root(), VAULT_FILE)


def _chmod600(p: str):
    try:
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass


def load_key() -> bytes:
    env = os.getenv("CREDENTIAL_MASTER_KEY", "").strip()
    if env:
        return env.encode()
    p = master_key_path()
    if not os.path.exists(p):
        return b""
    with open(p, "rb") as f:
        return f.read().strip()


def ensure_key() -> bytes:
    key = load_key()
    if key:
        return key
    if Fernet is None:
        raise RuntimeError("cryptography is required for the credential vault")
    key = Fernet.generate_key()
    p = master_key_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(key)
    _chmod600(p)
    logger.info(f"Created credential master key: {p}")
    return key


def has_master_key() -> bool:
    return bool(load_key())


class CredentialVault:
    def __init__(self, key: bytes = None):
        if Fernet is None:
            raise RuntimeError("cryptography is required for the credential vault")
        self._key = key or ensure_key()
        self._fernet = Fernet(self._key)

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt((value or "").encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt((token or "").encode("ascii")).decode("utf-8")

    def _read(self) -> dict:
        p = vault_path()
        if not os.path.exists(p):
            return {}
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write(self, data: dict):
        p = vault_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, p)
        _chmod600(p)

    def set_secret(self, name: str, value: str):
        data = self._read()
        data[name] = self.encrypt(value)
        self._write(data)

    def get_secret(self, name: str):
        token = self._read().get(name)
        if not token:
            return None
        try:
            return self.decrypt(token)
        except InvalidToken:
            logger.error(f"Vault token for '{name}' cannot be decrypted with this master key")
            return None

    def names(self):
        return sorted(self._read().keys())
