#!/usr/bin/python3
"""Passwort der Verwaltung (Port 8088). Direkt gestartet, fragt es ein neues ab."""
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

import web_auth

PASSWORD_FILE = Path(__file__).resolve().parent / "admin_password.json"
COOKIE = "RADIOADMIN"
SESSION_SECONDS = 90 * 24 * 3600
MIN_LENGTH = 8


class AdminPassword:
    def __init__(self, path=PASSWORD_FILE):
        self.path = Path(path)
        self.limiter = web_auth.RateLimiter()
        self._lock = threading.Lock()  # scrypt braucht Speicher: nur eine Prüfung zugleich

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if all(data.get(key) for key in ("salt", "hash", "secret")) else None
        except (OSError, ValueError, AttributeError):
            return None

    def is_set(self):
        return self._load() is not None

    def set(self, password):
        """Neues Passwort; der neue Schlüssel meldet alle Geräte ab."""
        if len(password) < MIN_LENGTH:
            raise ValueError(f"Bitte mindestens {MIN_LENGTH} Zeichen.")
        data = {**web_auth.hash_password(password), "secret": secrets.token_hex(32)}
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".admin_password_", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:  # mkstemp: nur Besitzer
                json.dump(data, output)
            os.replace(temporary, self.path)
        except BaseException:
            os.unlink(temporary)
            raise

    def check(self, password):
        data = self._load()
        if data is None:
            return False
        with self._lock:
            return web_auth.verify_password(password, data["salt"], data["hash"])

    @staticmethod
    def _sign(data, expiry):
        return hmac.new(data["secret"].encode(), str(expiry).encode(), hashlib.sha256).hexdigest()

    def token(self):
        data, expiry = self._load(), int(time.time()) + SESSION_SECONDS
        return f"{expiry}.{self._sign(data, expiry)}"

    def valid_token(self, token):
        data = self._load()
        expiry, _, signature = token.partition(".")
        if data is None or not (expiry.isascii() and expiry.isdigit()):
            return False
        return (hmac.compare_digest(signature.encode(), self._sign(data, expiry).encode())
                and int(expiry) > time.time())


def main():
    print("Neues Passwort für die Radio-Verwaltung (Eingabe bleibt unsichtbar).")
    first = getpass.getpass("Passwort: ")
    if first != getpass.getpass("Noch einmal: "):
        sys.exit("Die Eingaben sind verschieden, nichts geändert.")
    try:
        AdminPassword().set(first)
    except ValueError as error:
        sys.exit(f"{error} Nichts geändert.")
    print("Gespeichert. Alle Geräte müssen sich neu anmelden.")


if __name__ == "__main__":
    main()
