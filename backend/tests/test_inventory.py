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
from app.schemas.sale import InventoryReceiptItem, InventoryReceiptParseResult, ParseResult
from app.services.inventory import InsufficientStock, ProductNotTracked, deduct_stock, receive_stock, receive_stock_batch


class FakeParser:
    def parse_inventory_receipt(self, text):
        if "and" in text:
            return InventoryReceiptParseResult(
                intent="stock_received",
                items=[
                    InventoryReceiptItem(product_name="Rice Bags", quantity=Decimal("10")),
                    InventoryReceiptItem(product_name="Oil Tins", quantity=Decimal("5")),
                ],
            )
        return InventoryReceiptParseResult(
            intent="stock_received",
            product_name="Rice Bags",
            quantity=Decimal("10"),
        )

    def parse(self, text, inventory_products=None):
        sold_quantity = Decimal("18") if "18" in text else Decimal("3")
        product_name = "rice bags"
        if "ధనియా" in text and inventory_products:
            product_name = next((name for name in inventory_products if name.casefold() == "dhania"), "ధనియా")
        return ParseResult(
            intent="sale",
            product_name=product_name,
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

    def test_receiving_multiple_products_creates_each_inventory_balance(self):
        items = receive_stock_batch(
            self.db,
            [("Rice Bags", Decimal("10")), ("Oil Tins", Decimal("5"))],
        )
        self.assertEqual(
            [(item.product_name, item.quantity_on_hand) for item in items],
            [("Rice Bags", Decimal("10.000")), ("Oil Tins", Decimal("5.000"))],
        )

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
            received_multiple = client.post("/api/inventory/receive", json={"text": "Received rice bags and oil tins"})
            sold = client.post("/api/sales/voice", json={"text": "Sold 3 rice bags at 20 rupees each"})
            rejected = client.post("/api/sales/voice", json={"text": "Sold 18 rice bags at 20 rupees each"})

        self.assertEqual(received.status_code, 200)
        self.assertEqual(received.json()["items"][0]["quantity_on_hand"], "10.000")
        self.assertEqual(received_multiple.status_code, 200)
        self.assertEqual(len(received_multiple.json()["items"]), 2)
        self.assertEqual(sold.status_code, 200)
        self.assertEqual(rejected.status_code, 409)

        with self.Session() as db:
            sales = db.scalars(select(Sale)).all()
            rice = db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags"))
            self.assertEqual(rice.quantity_on_hand, Decimal("17.000"))
            self.assertEqual(len(sales), 1)

    def test_voice_sale_uses_catalog_name_for_telugu_product_transliteration(self):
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
        receive_stock(self.db, "Dhania", Decimal("10"))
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
            response = client.post(
                "/api/sales/voice",
                json={"text": "ధనియా 2 కిలోలు 20 రూపాయలకు అమ్మాను"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["product_name"], "Dhania")
        with self.Session() as db:
            item = db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "dhania"))
            self.assertEqual(item.quantity_on_hand, Decimal("7.000"))
