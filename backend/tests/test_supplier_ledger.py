import unittest
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import router
from app.db.session import Base, get_db
from app.models.inventory import InventoryItem
from app.models.supplier import SupplierPayment, SupplierPurchase


class SupplierLedgerTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        app = FastAPI()
        app.include_router(router)

        def override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.engine.dispose()

    def test_supplier_purchase_updates_inventory_and_balance_then_payment_reduces_it(self):
        purchase = self.client.post(
            "/api/suppliers/purchases",
            json={
                "supplier_name": "  Fresh   Foods ",
                "items": [
                    {"product_name": "Rice Bags", "quantity": "2", "unit_cost": "40"},
                    {"product_name": "Oil Tins", "quantity": "1", "unit_cost": "60"},
                ],
                "amount_paid": "40",
            },
        )
        self.assertEqual(purchase.status_code, 200)
        self.assertEqual(purchase.json()["total_amount"], "140.00")
        self.assertEqual(purchase.json()["amount_paid"], "40.00")
        self.assertEqual(purchase.json()["outstanding"], "100.00")

        suppliers = self.client.get("/api/suppliers")
        self.assertEqual(suppliers.status_code, 200)
        supplier = suppliers.json()[0]
        self.assertEqual(supplier["name"], "Fresh Foods")
        self.assertEqual(supplier["outstanding"], "100.00")

        with self.Session() as db:
            inventory = db.scalars(select(InventoryItem).order_by(InventoryItem.normalized_name)).all()
            self.assertEqual(
                [(item.product_name, item.quantity_on_hand) for item in inventory],
                [("Oil Tins", Decimal("1.000")), ("Rice Bags", Decimal("2.000"))],
            )

        payment = self.client.post(
            f"/api/suppliers/{supplier['id']}/payments",
            json={"amount": "60", "source_text": "Paid supplier by UPI"},
        )
        self.assertEqual(payment.status_code, 200)
        self.assertEqual(payment.json()["amount"], "60.00")
        updated_supplier = self.client.get("/api/suppliers").json()[0]
        self.assertEqual(updated_supplier["outstanding"], "40.00")

        ledger = self.client.get(f"/api/suppliers/{supplier['id']}/ledger")
        self.assertEqual(ledger.status_code, 200)
        self.assertEqual([entry["entry_type"] for entry in ledger.json()], ["purchase", "payment"])
        self.assertEqual(ledger.json()[0]["outstanding"], "100.00")
        self.assertIn("Rice Bags", ledger.json()[0]["description"])
        self.assertEqual(ledger.json()[1]["outstanding"], "40.00")

        overpayment = self.client.post(
            f"/api/suppliers/{supplier['id']}/payments",
            json={"amount": "50"},
        )
        self.assertEqual(overpayment.status_code, 409)

        with self.Session() as db:
            self.assertEqual(len(db.scalars(select(SupplierPurchase)).all()), 1)
            self.assertEqual(len(db.scalars(select(SupplierPayment)).all()), 1)

    def test_supplier_purchase_rejects_payment_over_total_and_missing_supplier_payment(self):
        purchase = self.client.post(
            "/api/suppliers/purchases",
            json={
                "supplier_name": "Fresh Foods",
                "items": [{"product_name": "Rice", "quantity": "1", "unit_cost": "10"}],
                "amount_paid": "11",
            },
        )
        self.assertEqual(purchase.status_code, 422)

        missing_supplier = self.client.post(
            "/api/suppliers/999/payments",
            json={"amount": "1"},
        )
        self.assertEqual(missing_supplier.status_code, 404)
