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
from app.models.credit import CreditRepayment, CreditTransaction, Customer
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
        if "18" in text:
            sold_quantity = Decimal("18")
        elif "Sold 2" in text:
            sold_quantity = Decimal("2")
        else:
            sold_quantity = Decimal("3")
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
            received_preview = client.post("/api/inventory/receive", json={"text": "Received 10 rice bags"})
            received_multiple_preview = client.post("/api/inventory/receive", json={"text": "Received rice bags and oil tins"})
            with self.Session() as db:
                self.assertEqual(db.scalars(select(InventoryItem)).all(), [])
            received = client.post(
                "/api/inventory/receive/reviewed",
                json={"items": received_preview.json()["items"]},
            )
            received_multiple = client.post(
                "/api/inventory/receive/reviewed",
                json={"items": received_multiple_preview.json()["items"]},
            )
            updated_threshold = client.patch(
                f"/api/inventory/{received.json()['items'][0]['id']}/threshold",
                json={"low_stock_threshold": "15"},
            )
            invalid_threshold = client.patch(
                f"/api/inventory/{received.json()['items'][0]['id']}/threshold",
                json={"low_stock_threshold": "-1"},
            )
            missing_item = client.patch(
                "/api/inventory/999/threshold",
                json={"low_stock_threshold": "15"},
            )
            sold_preview = client.post("/api/sales/voice", json={"text": "Sold 3 rice bags at 20 rupees each", "payment_method": "cash"})
            sold_upi_preview = client.post("/api/sales/voice", json={"text": "Sold 2 rice bags at 20 rupees each", "payment_method": "upi"})
            rejected_preview = client.post("/api/sales/voice", json={"text": "Sold 18 rice bags at 20 rupees each", "payment_method": "cash"})
            with self.Session() as db:
                self.assertEqual(db.scalars(select(Sale)).all(), [])
                rice_before_confirmation = db.scalar(
                    select(InventoryItem).where(InventoryItem.normalized_name == "rice bags")
                )
                self.assertEqual(rice_before_confirmation.quantity_on_hand, Decimal("20.000"))
            sold = client.post("/api/sales/voice/confirm", json={
                "product_name": sold_preview.json()["product_name"],
                "quantity": sold_preview.json()["quantity"],
                "unit_price": sold_preview.json()["unit_price"],
                "payment_method": sold_preview.json()["payment_method"],
                "source_text": sold_preview.json()["source_text"],
            })
            sold_upi = client.post("/api/sales/voice/confirm", json={
                "product_name": sold_upi_preview.json()["product_name"],
                "quantity": sold_upi_preview.json()["quantity"],
                "unit_price": sold_upi_preview.json()["unit_price"],
                "payment_method": sold_upi_preview.json()["payment_method"],
                "source_text": sold_upi_preview.json()["source_text"],
            })
            rejected = client.post("/api/sales/voice/confirm", json={
                "product_name": rejected_preview.json()["product_name"],
                "quantity": rejected_preview.json()["quantity"],
                "unit_price": rejected_preview.json()["unit_price"],
                "payment_method": rejected_preview.json()["payment_method"],
                "source_text": rejected_preview.json()["source_text"],
            })
            missing_payment_method = client.post("/api/sales/voice", json={"text": "Sold 1 rice bag at 20 rupees"})

        self.assertEqual(received.status_code, 200)
        self.assertEqual(received_preview.status_code, 200)
        self.assertEqual(received_preview.json()["items"][0]["product_name"], "Rice Bags")
        self.assertEqual(received.json()["items"][0]["quantity_on_hand"], "10.000")
        self.assertEqual(received.json()["items"][0]["low_stock_threshold"], "50.000")
        self.assertEqual(received_multiple.status_code, 200)
        self.assertEqual(len(received_multiple.json()["items"]), 2)
        self.assertEqual(updated_threshold.status_code, 200)
        self.assertEqual(updated_threshold.json()["low_stock_threshold"], "15.000")
        self.assertEqual(invalid_threshold.status_code, 422)
        self.assertEqual(missing_item.status_code, 404)
        self.assertEqual(sold_preview.status_code, 200)
        self.assertEqual(sold_preview.json()["intent"], "sale")
        self.assertEqual(sold.status_code, 200)
        self.assertEqual(sold_upi.status_code, 200)
        self.assertEqual(sold.json()["payment_method"], "cash")
        self.assertEqual(sold_upi.json()["payment_method"], "upi")
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(missing_payment_method.status_code, 422)

        with self.Session() as db:
            customer = Customer(name="Ramesh", normalized_name="ramesh")
            db.add(customer)
            db.flush()
            db.add(CreditTransaction(
                customer_id=customer.id,
                product_name="Rice Bags",
                quantity=Decimal("1"),
                unit_price=Decimal("70"),
                amount=Decimal("70"),
                source_text="Ramesh credit",
            ))
            db.add(CreditRepayment(
                customer_id=customer.id,
                amount=Decimal("25"),
                source_text="Ramesh repayment",
            ))
            db.commit()
        daily = client.get("/api/daily-summary")
        self.assertEqual(daily.status_code, 200)
        self.assertEqual(daily.json()["transactions"], 2)
        self.assertEqual(daily.json()["cash_sales"], "60.00")
        self.assertEqual(daily.json()["upi_sales"], "40.00")
        self.assertEqual(daily.json()["sales_total"], "100.00")
        self.assertEqual(daily.json()["credits_given"], "70.00")
        self.assertEqual(daily.json()["repayments_received"], "25.00")

        with self.Session() as db:
            sales = db.scalars(select(Sale)).all()
            rice = db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags"))
            self.assertEqual(rice.quantity_on_hand, Decimal("15.000"))
            self.assertEqual(rice.low_stock_threshold, Decimal("15.000"))
            self.assertEqual(len(sales), 2)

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
            preview = client.post(
                "/api/sales/voice",
                json={"text": "ధనియా 2 కిలోలు 20 రూపాయలకు అమ్మాను", "payment_method": "cash"},
            )
            response = client.post("/api/sales/voice/confirm", json={
                "product_name": preview.json()["product_name"],
                "quantity": preview.json()["quantity"],
                "unit_price": preview.json()["unit_price"],
                "payment_method": preview.json()["payment_method"],
                "source_text": preview.json()["source_text"],
            })

        self.assertEqual(preview.status_code, 200)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["product_name"], "Dhania")
        with self.Session() as db:
            item = db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "dhania"))
            self.assertEqual(item.quantity_on_hand, Decimal("7.000"))
