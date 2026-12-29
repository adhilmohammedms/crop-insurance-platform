"""The three policies on offer. The demo people and claims are in demo.py."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .catalog import PRODUCTS
from .models import Product


def add_products(db: Session) -> None:
    for values in PRODUCTS:
        if db.get(Product, values["code"]) is None:
            db.add(Product(**values))


if __name__ == "__main__":
    from .db import session_scope
    with session_scope() as session:
        add_products(session)
    print("policies are ready")
