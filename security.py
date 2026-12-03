"""Passwords and tokens: no HTTP, only cryptography."""

from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()  # Argon2id
DUMMY_HASH = password_hash.hash("not-a-real-password")