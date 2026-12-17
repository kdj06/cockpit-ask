"""Test users for the PoC, kept in a JSON file of salted password hashes (never plain passwords).

Add or change a user:   python users.py add <username>    (asks for the password)
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

ITERATIONS = 200_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)


def load_users(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "add":
        sys.exit("Usage: python users.py add <username>")
    path = Path(os.environ.get("USERS_FILE", Path(__file__).with_name("users.json")))
    username = sys.argv[2]
    password = getpass.getpass(f"Password for {username}: ")
    if len(password) < 8:
        sys.exit("Use at least 8 characters.")
    users = load_users(path)
    users[username] = hash_password(password)
    path.write_text(json.dumps(users, indent=2), encoding="utf-8")
    print(f"Saved {username} in {path}")


if __name__ == "__main__":
    main()
