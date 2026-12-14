"""Read-only example service. Both orders go through the same handler."""
from typing import TypedDict


class Order(TypedDict):
    order_id: str
    status: str


def read_order(order_id: str) -> Order:
    return lookup(order_id)


def lookup(order_id: str) -> Order:
    row = read_row(order_id)
    return {"order_id": row["order_id"], "status": row["status"]}


def read_row(order_id: str) -> Order:
    return {"order_id": order_id, "status": "paid" if order_id == "42" else None}


def handler(order_id: str) -> Order:
    return read_order(order_id)
