"""Example with a deliberate defect. A pending payment slips through."""


def release(order):
    return order.get("status") is not None and order["status"] != "cancelled"
