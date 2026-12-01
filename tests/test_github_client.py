"""Tests for GitHub App authentication and job selection."""

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.github_client import create_app_jwt, select_failed_jobs


@pytest.fixture(scope="module")
def key_pair():
    """A throwaway RSA key pair standing in for the App's real private key."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem


def test_app_jwt_is_signed_with_the_private_key(key_pair):
    private_pem, public_pem = key_pair
    token = create_app_jwt("6000167", private_pem)
    # Decoding with the matching public key proves the signature is valid.
    claims = jwt.decode(token, public_pem, algorithms=["RS256"])
    assert claims["iss"] == "6000167"


def test_app_jwt_lifetime_is_within_githubs_limit(key_pair):
    private_pem, public_pem = key_pair
    token = create_app_jwt("1", private_pem, now=1_000_000)
    claims = jwt.decode(token, public_pem, algorithms=["RS256"], options={"verify_exp": False})
    assert claims["iat"] == 1_000_000 - 60
    assert claims["exp"] == 1_000_000 + 540
    assert claims["exp"] - claims["iat"] <= 600


def test_app_jwt_rejected_by_a_different_key(key_pair):
    private_pem, _ = key_pair
    other_public = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    other_pem = other_public.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(create_app_jwt("1", private_pem), other_pem, algorithms=["RS256"])


def test_select_failed_jobs_keeps_only_failures():
    response = {"jobs": [
        {"id": 1, "name": "lint", "conclusion": "success"},
        {"id": 2, "name": "test", "conclusion": "failure"},
        {"id": 3, "name": "deploy", "conclusion": "skipped"},
    ]}
    assert [job["id"] for job in select_failed_jobs(response)] == [2]


def test_select_failed_jobs_handles_empty_response():
    assert select_failed_jobs({}) == []
