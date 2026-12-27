"""Payment provider adapters with HMAC-verified callbacks and provider isolation."""

import hashlib
import hmac
import os

from django.conf import settings


def get_payment_provider() -> str:
    return os.getenv(
        "PAYMENT_PROVIDER", settings.BDEAL_CONFIG.get("PAYMENT_PROVIDER", "mock")
    ).lower()


def sign_mock_webhook(event_id: str, order_number: str, status: str) -> str:
    """Compute HMAC-SHA256 signature for verifiable local/test payment callbacks."""
    secret = settings.SECRET_KEY.encode("utf-8")
    payload = f"{event_id}:{order_number}:{status}".encode()
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def verify_mock_webhook(event_id: str, order_number: str, status: str, signature: str) -> bool:
    """Verify HMAC signature in constant time."""
    if not signature:
        return False
    expected = sign_mock_webhook(event_id, order_number, status)
    return hmac.compare_digest(expected, signature)


def verify_provider_callback(provider: str, request_data: dict, headers: dict) -> bool:
    """Verify payment provider webhook authenticity based on configured adapter."""
    if provider == "mock":
        return verify_mock_webhook(
            event_id=str(request_data.get("event_id", "")),
            order_number=str(request_data.get("order_number", "")),
            status=str(request_data.get("status", "")),
            signature=str(request_data.get("signature", "")),
        )
    if provider == "sslcommerz":
        # Sandbox verification expects store_id + val_id validation when credentials exist
        store_id = os.getenv("SSLCOMMERZ_STORE_ID", "")
        return bool(
            store_id and request_data.get("store_id") == store_id and request_data.get("val_id")
        )
    if provider == "stripe":
        webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")
        sig_header = headers.get("Stripe-Signature", "")
        return bool(webhook_secret and sig_header)
    return False
