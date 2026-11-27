import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import router
from app.db.session import Base, get_db
from app.models.inventory import InventoryItem
from app.models.sale import Sale
from app.schemas.sale import InventoryReceiptParseResult, ParseResult
from app.services.inventory import InsufficientStock, ProductNotTracked, deduct_stock, receive_stock


class FakeParser:
    def parse_inventory_receipt(self, text):
        return InventoryReceiptParseResult(
            intent="stock_received",
            product_name="Rice Bags",
            quantity=Decimal("10"),
        )

    def parse(self, text):
        sold_quantity = Decimal("8") if "8" in text else Decimal("3")
        return ParseResult(
            intent="sale",
            product_name="rice bags",
            quantity=sold_quantity,
            unit_price=Decimal("20"),
            reply="",
        )


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_receiving_stock_creates_then_increments_case_insensitive_product(self):
        first = receive_stock(self.db, "Rice Bags", Decimal("10"))
        second = receive_stock(self.db, " rice   bags ", Decimal("5"))

        self.assertEqual(first.id, second.id)
        self.assertEqual(second.quantity_on_hand, Decimal("15.000"))
        self.assertEqual(len(self.db.scalars(select(InventoryItem)).all()), 1)

    def test_sales_cannot_use_untracked_or_insufficient_stock(self):
        with self.assertRaises(ProductNotTracked):
            deduct_stock(self.db, "Rice Bags", Decimal("1"))

        item = receive_stock(self.db, "Rice Bags", Decimal("2"))
        with self.assertRaises(InsufficientStock):
            deduct_stock(self.db, "Rice Bags", Decimal("3"))
        self.db.rollback()
        self.db.refresh(item)
        self.assertEqual(item.quantity_on_hand, Decimal("2.000"))

    def test_voice_receipt_then_sale_updates_stock_and_sales_together(self):
        self.db.close()
        self.engine.dispose()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.Session()
        app = FastAPI()
        app.include_router(router)

        def override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)
        with patch("app.api.routes.parser", FakeParser()):
            received = client.post("/api/inventory/receive", json={"text": "Received 10 rice bags"})
            sold = client.post("/api/sales/voice", json={"text": "Sold 3 rice bags at 20 rupees each"})
            rejected = client.post("/api/sales/voice", json={"text": "Sold 8 rice bags at 20 rupees each"})

        self.assertEqual(received.status_code, 200)
        self.assertEqual(received.json()["quantity_on_hand"], "10.000")
        self.assertEqual(sold.status_code, 200)
        self.assertEqual(rejected.status_code, 409)

        with self.Session() as db:
            item = db.scalar(select(InventoryItem))
            sales = db.scalars(select(Sale)).all()
            self.assertEqual(item.quantity_on_hand, Decimal("7.000"))
            self.assertEqual(len(sales), 1)
