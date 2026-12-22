from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError

from services.storage_service import LocalStorage, S3Storage


async def test_local(tmp_path):
    store = LocalStorage(tmp_path / "custom")
    key = "orgs/1/2026/01/image.jpg"
    await store.put(key, b"photo", "image/jpeg")
    assert await store.get(key) == b"photo"
    await store.delete(key)
    assert not (store.root / key).exists()
    for bad in ["../file", "orgs/../file", "/absolute", "C:/file", r"..\secret"]:
        with pytest.raises(ValueError):
            await store.put(bad, b"x", "image/jpeg")
        with pytest.raises(ValueError):
            await store.get(bad)
        with pytest.raises(ValueError):
            await store.delete(bad)


@patch("services.storage_service.boto3.client")
async def test_private_s3(client):
    store = S3Storage(
        SimpleNamespace(
            s3_bucket="private",
            s3_key_prefix="/org/",
            s3_presigned_expires_sec=300,
            s3_endpoint_url="",
            s3_region="auto",
            s3_access_key_id="",
            s3_secret_access_key="",
            s3_addressing_style="auto",
        )
    )
    sdk = client.return_value
    await store.put("1.jpg", b"test", "image/jpeg")
    params = {"Bucket": "private", "Key": "org/1.jpg"}
    sdk.put_object.assert_called_once_with(**params, Body=b"test", ContentType="image/jpeg")
    sdk.get_object.return_value["Body"].read.return_value = b"test"
    assert await store.get("1.jpg") == b"test"
    await store.presign("1.jpg")
    sdk.generate_presigned_url.assert_called_once_with("get_object", Params=params, ExpiresIn=300)
    await store.delete("1.jpg")
    sdk.delete_object.assert_called_once_with(**params)
    sdk.get_object.side_effect = ClientError(
        {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "GetObject",
    )
    with pytest.raises(FileNotFoundError):
        await store.get("missing.jpg")
    sdk.get_object.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
        "GetObject",
    )
    with pytest.raises(ClientError):
        await store.get("denied.jpg")
