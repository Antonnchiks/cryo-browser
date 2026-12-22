"""Хранилище паролей: всё шифруется мастер-паролем (Fernet + PBKDF2-SHA256)."""
import base64
import json
import os
import time

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from state import VAULT_FILE

ITERATIONS = 600_000


def _bare(host):
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


class Vault:
    def __init__(self):
        self.key = None
        self.salt = None
        self.items = []

    @property
    def unlocked(self):
        return self.key is not None

    def exists(self):
        return VAULT_FILE.exists()

    @staticmethod
    def _derive(password, salt):
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
        return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))

    def create(self, password):
        self.salt = os.urandom(16)
        self.key = self._derive(password, self.salt)
        self.items = []
        self._write()

    def unlock(self, password):
        try:
            data = json.loads(VAULT_FILE.read_text(encoding="utf-8"))
            salt = base64.b64decode(data["salt"])
            key = self._derive(password, salt)
            items = json.loads(Fernet(key).decrypt(data["blob"].encode()))
        except (InvalidToken, KeyError, ValueError, OSError):
            return False
        self.salt, self.key, self.items = salt, key, items
        return True

    def lock(self):
        self.key = None
        self.items = []

    def _write(self):
        blob = Fernet(self.key).encrypt(json.dumps(self.items, ensure_ascii=False).encode()).decode()
        data = {"v": 1, "salt": base64.b64encode(self.salt).decode(), "blob": blob}
        tmp = VAULT_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, VAULT_FILE)

    def for_host(self, host):
        return [i for i in self.items if _bare(i["host"]) == _bare(host)]

    def add(self, host, user, password):
        for i in self.items:
            if _bare(i["host"]) == _bare(host) and i["user"] == user:
                i["password"], i["ts"] = password, int(time.time())
                break
        else:
            self.items.append({"host": host, "user": user, "password": password, "ts": int(time.time())})
        self._write()

    def remove(self, host, user):
        self.items = [i for i in self.items if not (i["host"] == host and i["user"] == user)]
        self._write()
