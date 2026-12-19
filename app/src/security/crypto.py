from cryptography.fernet import Fernet

from config import settings


def encrypt(token: str) -> str:
    return Fernet(settings().app_encryption_key).encrypt(token.encode()).decode()


def decrypt(value: str) -> str:
    return Fernet(settings().app_encryption_key).decrypt(value.encode()).decode()
