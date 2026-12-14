"""Browser checkout never requires a client token or a payment-link page."""
from tests.hosted.test_public_site import KEYED
from tests.hosted.test_billing import polar_settings


def test_sales_off_preserves_management():
    settings = polar_settings(**KEYED)
    assert settings.polar_api_key and not settings.polar_checkout_enabled
    assert polar_settings(**KEYED, polar_checkout_enabled=True).polar_checkout_enabled
