from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.inventory import InventoryItem


class InventoryError(Exception):
    pass


class ProductNotTracked(InventoryError):
    pass


class InsufficientStock(InventoryError):
    pass


def normalize_product_name(product_name: str) -> str:
    return " ".join(product_name.casefold().split())


def receive_stock_batch(
    db: Session,
    entries: list[tuple[str, Decimal]],
    *,
    commit: bool = True,
) -> list[InventoryItem]:
    totals: dict[str, tuple[str, Decimal]] = {}
    for product_name, quantity in entries:
        normalized_name = normalize_product_name(product_name)
        if normalized_name in totals:
            display_name, total = totals[normalized_name]
            totals[normalized_name] = (display_name, total + quantity)
        else:
            totals[normalized_name] = (" ".join(product_name.split()), quantity)

    items = []
    for normalized_name, (product_name, quantity) in totals.items():
        item = db.scalar(
            select(InventoryItem)
            .where(InventoryItem.normalized_name == normalized_name)
            .with_for_update()
        )
        if item is None:
            item = InventoryItem(
                product_name=product_name,
                normalized_name=normalized_name,
                quantity_on_hand=quantity,
            )
            db.add(item)
        else:
            item.quantity_on_hand += quantity
            item.product_name = product_name
        items.append(item)
    if commit:
        db.commit()
        for item in items:
            db.refresh(item)
    else:
        db.flush()
    return items


def receive_stock(db: Session, product_name: str, quantity: Decimal) -> InventoryItem:
    return receive_stock_batch(db, [(product_name, quantity)])[0]


def deduct_stock(db: Session, product_name: str, quantity: Decimal) -> InventoryItem:
    normalized_name = normalize_product_name(product_name)
    item = db.scalar(
        select(InventoryItem)
        .where(InventoryItem.normalized_name == normalized_name)
        .with_for_update()
    )
    if item is None:
        raise ProductNotTracked(
            f"{product_name} is not in inventory. Record received stock before selling it."
        )

    result = db.execute(
        update(InventoryItem)
        .where(
            InventoryItem.id == item.id,
            InventoryItem.quantity_on_hand >= quantity,
        )
        .values(quantity_on_hand=InventoryItem.quantity_on_hand - quantity)
    )
    if result.rowcount == 0:
        db.refresh(item)
        raise InsufficientStock(
            f"Only {item.quantity_on_hand} {item.product_name} in stock; cannot sell {quantity}."
        )
    db.refresh(item)
    return item
