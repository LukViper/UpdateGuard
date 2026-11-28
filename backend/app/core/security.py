import hashlib
import hmac
import secrets


def new_device_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_token(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), token_hash)


def hash_author(salt: str, platform: str, author: str | None) -> str | None:
    """Pseudonymous, salted author identifier used only to count independent reporters."""
    if not author:
        return None
    return hashlib.sha256(f"{salt}:{platform}:{author.strip().lower()}".encode()).hexdigest()[:32]
