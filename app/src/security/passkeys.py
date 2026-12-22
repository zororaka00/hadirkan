"""WebAuthn for employee accounts. A live counter ticket owns each challenge."""

import json
from datetime import UTC, datetime
from urllib.parse import urlsplit

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    decode_credential_public_key,
    decoded_public_key_to_cryptography,
    parse_authentication_credential_json,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    COSEAlgorithmIdentifier,
    CredentialDeviceType,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from config import settings
from db import one
from security.dependencies import Problem
from security.scans import RESCAN, require_scan
from services.admin_service import audit

INVALID = "Passkey not verified. Choose your account for this branch and try again, or scan again."
ALGORITHMS = [
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]


def rp_id():
    return urlsplit(settings().public_origin).hostname


async def options(conn, scan, account=None):
    # Prepare options before the button tap so mobile browsers retain user activation.
    remaining = (scan["expires_at"] - datetime.now(UTC)).total_seconds()
    timeout = max(1, int(remaining * 1000))
    if account:
        public_key = generate_registration_options(
            rp_id=rp_id(),
            rp_name="Hadirkan",
            user_id=account["id"].bytes,
            user_name=f"{account['name']} ({scan['slug']})",
            user_display_name=account["name"],
            timeout=timeout,
            supported_pub_key_algs=ALGORITHMS,
            authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM,
                resident_key=ResidentKeyRequirement.REQUIRED,
                require_resident_key=True,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
        )
    else:
        public_key = generate_authentication_options(
            rp_id=rp_id(), timeout=timeout, user_verification=UserVerificationRequirement.REQUIRED
        )
    if not await one(
        conn,
        """UPDATE counter_scans SET challenge=%s,enrollment_id=%s,enrollment_version=%s
        WHERE nonce=%s AND employee_id IS NULL AND NOT opened AND expires_at>clock_timestamp()
        RETURNING nonce""",
        (
            public_key.challenge,
            account["id"] if account else None,
            account["session_version"] if account else None,
            scan["nonce"],
        ),
    ):
        raise Problem(403, RESCAN)
    return json.loads(options_to_json(public_key))


async def consume(conn, request, nonce, registering):
    scan = await require_scan(conn, request, nonce)
    # Autocommit the compare-and-clear before parsing untrusted data. Even a failed
    # verification spends this challenge, including across simultaneous workers.
    if bool(scan["enrollment_id"]) != registering or not await one(
        conn,
        """UPDATE counter_scans SET challenge=NULL,enrollment_id=NULL,enrollment_version=NULL
        WHERE nonce=%s AND challenge=%s AND employee_id IS NULL AND NOT opened
        AND expires_at>clock_timestamp() RETURNING nonce""",
        (nonce, scan["challenge"]),
    ):
        raise Problem(403, RESCAN)
    return scan


def parse_credential(raw, registering):
    try:
        if not isinstance(raw, dict):
            raise ValueError
        parse = (
            parse_registration_credential_json
            if registering
            else parse_authentication_credential_json
        )
        credential = parse(raw)
        client = parse_client_data_json(credential.response.client_data_json)
        if client.cross_origin or not 1 <= len(credential.raw_id) <= 1023:
            raise ValueError
        return credential
    except (WebAuthnException, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise Problem(401, INVALID) from exc


def verify(credential, scan, employee):
    expected = dict(
        credential=credential,
        expected_rp_id=rp_id(),
        expected_origin=settings().public_origin,
        expected_challenge=scan["challenge"],
        require_user_verification=True,
    )
    try:
        if scan["enrollment_id"]:
            result = verify_registration_response(**expected, supported_pub_key_algs=ALGORITHMS)
            if (
                result.credential_id != credential.raw_id
                or len(result.credential_public_key) > 1024
            ):
                raise ValueError
            # Validate the key material before disabling first-time setup.
            decoded_public_key_to_cryptography(
                decode_credential_public_key(result.credential_public_key)
            )
        else:
            if credential.response.user_handle != employee["id"].bytes:
                raise ValueError
            result = verify_authentication_response(
                **expected,
                credential_public_key=employee["passkey_public_key"],
                credential_current_sign_count=employee["passkey_sign_count"],
            )
            eligible = result.credential_device_type == CredentialDeviceType.MULTI_DEVICE
            if eligible != employee["passkey_backup_eligible"]:
                raise ValueError
        return result
    except (WebAuthnException, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise Problem(401, INVALID) from exc


async def authenticate(conn, scan, credential):
    # Lock before reading the counter. A second enrollment, reset, PIN change or
    # deactivation must never race a successful signature into a new session.
    if scan["enrollment_id"]:
        condition = "id=%s AND session_version=%s AND passkey_id IS NULL AND NOT pin_login_allowed"
        args = (scan["enrollment_id"], scan["enrollment_version"])
    else:
        condition = "passkey_id=%s"
        args = (credential.raw_id,)
    employee = await one(
        conn,
        """SELECT id,organization_id,name,role,session_version,passkey_public_key,
        passkey_sign_count,passkey_backup_eligible FROM users
        WHERE organization_id=%s AND role='EMPLOYEE' AND is_active
          AND (locked_until IS NULL OR locked_until <= clock_timestamp()) AND """
        + condition
        + " FOR UPDATE",
        (scan["organization_id"], *args),
    )
    if not employee:
        raise Problem(401, INVALID)
    result = verify(credential, scan, employee)
    if scan["enrollment_id"]:
        await conn.execute(
            """UPDATE users SET passkey_id=%s,passkey_public_key=%s,passkey_sign_count=%s,
            passkey_backup_eligible=%s,session_version=session_version+1 WHERE id=%s""",
            (
                result.credential_id,
                result.credential_public_key,
                result.sign_count,
                result.credential_device_type == CredentialDeviceType.MULTI_DEVICE,
                employee["id"],
            ),
        )
        employee["session_version"] += 1
        await audit(conn, employee, "passkey.register", employee["id"], detail=employee["name"])
    elif result.new_sign_count != employee["passkey_sign_count"]:
        await conn.execute(
            "UPDATE users SET passkey_sign_count=%s WHERE id=%s",
            (result.new_sign_count, employee["id"]),
        )
    return employee
