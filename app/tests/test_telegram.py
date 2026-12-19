from unittest.mock import Mock, patch

import pytest
from cryptography.fernet import Fernet

from security.crypto import encrypt
from services.telegram_service import deliver


@pytest.mark.parametrize("images", [True, False])
async def test_notifications(images, caplog):
    with patch("security.crypto.settings") as config, patch("httpx.AsyncClient") as session:
        config.return_value.app_encryption_key = Fernet.generate_key()
        org = {
            "telegram_bot_token_enc": encrypt("123:test"),
            "telegram_chat_id": "42",
            "telegram_send_selfie": images,
        }
        assert "123:test" not in org["telegram_bot_token_enc"]
        post = session.return_value.__aenter__.return_value.post
        post.return_value = Mock()
        post.return_value.json.return_value = {"ok": True}
        assert await deliver(org, "Hello", b"test")
        args, kwargs = post.call_args
        assert args[0].endswith("sendPhoto" if images else "sendMessage")
        assert kwargs["data"]["caption" if images else "text"] == "Hello"
        assert bool(kwargs["files"]) == images
        post.side_effect = RuntimeError("123:test")
        assert not await deliver(org, "Test")
        assert "123:test" not in caplog.text
