import pytest

from security.totp import heartbeat_signature, token_for_window, verify
from services.qr_service import sticker

SECRET = "12345678901234567890123456789012"


@pytest.mark.parametrize(
    ("epoch", "expected"),
    [
        (59, "119246"),
        (1111111109, "084774"),
        (1234567890, "819424"),
        (2000000000, "698825"),
        (20000000000, "737706"),
    ],
)
def test_vectors(epoch, expected):
    assert token_for_window(SECRET, epoch // 30) == expected
    assert verify(SECRET, expected, epoch + 30) == epoch // 30
    assert verify(SECRET, expected, epoch + 60) is None
    assert verify(SECRET, expected, epoch - 30) is None


def test_heartbeat_signature():
    assert (
        heartbeat_signature(SECRET, "TEST-01", "192.168.1.250", 2000000000)
        == "347390cf53fd61f7a7fe5f1527741226784daddd905591da6905ea28d95b5fd2"
    )


def test_qr():
    assert b"<svg" in sticker("192.168.1.250")
    with pytest.raises(ValueError):
        sticker("8.8.8.8")
