"""Business rules for the local example. No call sends a real order."""
from fulfilment import release


def test_paid():
    assert release({"status": "paid"}) is True


def test_pending():
    assert release({"status": "pending"}) is False


def test_cancelled():
    assert release({"status": "cancelled"}) is False


def test_missing():
    assert release({}) is False
