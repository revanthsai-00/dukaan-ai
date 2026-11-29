import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import router
from app.db.session import Base, get_db
from app.models.credit import CreditRepayment, CreditTransaction, Customer
from app.models.expense import Expense
from app.models.sale import Sale
from app.models.supplier import Supplier, SupplierPurchase, SupplierPurchaseItem


class FinancialSummaryTests(unittest.TestCase):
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

    def test_daily_profit_uses_weighted_average_cost_and_shop_expenses(self):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            supplier = Supplier(name="Rice Supplier", normalized_name="rice supplier")
            db.add(supplier)
            db.flush()
            first_purchase = SupplierPurchase(
                supplier_id=supplier.id,
                total_amount=Decimal("20"),
                amount_paid=Decimal("0"),
                source_text="First rice purchase",
                created_at=now,
            )
            second_purchase = SupplierPurchase(
                supplier_id=supplier.id,
                total_amount=Decimal("60"),
                amount_paid=Decimal("0"),
                source_text="Second rice purchase",
                created_at=now,
            )
            db.add_all([first_purchase, second_purchase])
            db.flush()
            db.add_all([
                SupplierPurchaseItem(
                    purchase_id=first_purchase.id,
                    product_name="Rice",
                    quantity=Decimal("2"),
                    unit_cost=Decimal("10"),
                    line_total=Decimal("20"),
                ),
                SupplierPurchaseItem(
                    purchase_id=second_purchase.id,
                    product_name="Rice",
                    quantity=Decimal("3"),
                    unit_cost=Decimal("20"),
                    line_total=Decimal("60"),
                ),
                Sale(
                    product_name="Rice",
                    quantity=Decimal("2"),
                    unit_price=Decimal("30"),
                    total_amount=Decimal("60"),
                    payment_method="cash",
                    source_text="Sold rice",
                    created_at=now,
                ),
            ])
            customer = Customer(name="Ramesh", normalized_name="ramesh")
            db.add(customer)
            db.flush()
            db.add_all([
                CreditTransaction(
                    customer_id=customer.id,
                    product_name="Rice",
                    quantity=Decimal("1"),
                    unit_price=Decimal("20"),
                    amount=Decimal("20"),
                    source_text="Rice on credit",
                    created_at=now,
                ),
                CreditRepayment(
                    customer_id=customer.id,
                    amount=Decimal("5"),
                    source_text="Repayment",
                    created_at=now,
                ),
                Expense(
                    amount=Decimal("10"),
                    category="utilities",
                    description="Power bill",
                    expense_date=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
                    created_at=now,
                ),
            ])
            db.commit()

        report = self.client.get("/api/daily-summary").json()
        self.assertEqual(report["cost_of_goods_sold"], "48.00")
        self.assertEqual(report["expenses_total"], "10.00")
        self.assertEqual(report["estimated_gross_profit"], "32.00")
        self.assertEqual(report["estimated_net_profit"], "22.00")
        self.assertTrue(report["cost_data_complete"])
        self.assertEqual(report["repayments_received"], "5.00")

    def test_profit_is_not_reported_when_sold_product_cost_is_missing(self):
        with self.Session() as db:
            db.add(Sale(
                product_name="Unknown Cost Product",
                quantity=Decimal("1"),
                unit_price=Decimal("25"),
                total_amount=Decimal("25"),
                payment_method="cash",
                source_text="Sold item without purchase cost",
                created_at=datetime.now(timezone.utc),
            ))
            db.commit()

        report = self.client.get("/api/daily-summary").json()
        self.assertFalse(report["cost_data_complete"])
        self.assertEqual(report["unpriced_revenue"], "25.00")
        self.assertIsNone(report["estimated_gross_profit"])
        self.assertIsNone(report["estimated_net_profit"])

    def test_daily_summary_accepts_trailing_period_days(self):
        business_date = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        recent_created_at = datetime.combine(
            business_date,
            datetime.min.time(),
            tzinfo=ZoneInfo("Asia/Kolkata"),
        ).astimezone(timezone.utc)
        older_date = business_date - timedelta(days=8)
        older_created_at = datetime.combine(
            older_date,
            datetime.min.time(),
            tzinfo=ZoneInfo("Asia/Kolkata"),
        ).astimezone(timezone.utc)
        with self.Session() as db:
            db.add_all([
                Sale(
                    product_name="recent item",
                    quantity=Decimal("1"),
                    unit_price=Decimal("10"),
                    total_amount=Decimal("10"),
                    payment_method="cash",
                    source_text="Recent sale",
                    created_at=recent_created_at,
                ),
                Sale(
                    product_name="older item",
                    quantity=Decimal("1"),
                    unit_price=Decimal("20"),
                    total_amount=Decimal("20"),
                    payment_method="cash",
                    source_text="Older sale",
                    created_at=older_created_at,
                ),
                Expense(
                    amount=Decimal("3"),
                    category="other",
                    description="Recent expense",
                    expense_date=business_date,
                    created_at=recent_created_at,
                ),
                Expense(
                    amount=Decimal("4"),
                    category="other",
                    description="Older expense",
                    expense_date=older_date,
                    created_at=older_created_at,
                ),
            ])
            db.commit()

        report_response = self.client.get("/api/daily-summary?period_days=7")
        report = report_response.json()

        self.assertEqual(report_response.status_code, 200)
        self.assertEqual(report["period_days"], 7)
        self.assertEqual(report["period_start"], str(business_date - timedelta(days=6)))
        self.assertEqual(report["period_end"], str(business_date))
        self.assertEqual(report["sales_total"], "10.00")
        self.assertEqual(report["expenses_total"], "3.00")
        self.assertEqual(self.client.get("/api/daily-summary?period_days=3651").status_code, 422)

    def test_expense_requires_a_positive_amount(self):
        invalid = self.client.post(
            "/api/expenses",
            json={"amount": "0", "category": "rent", "description": "Shop rent"},
        )
        self.assertEqual(invalid.status_code, 422)

        created = self.client.post(
            "/api/expenses",
            json={"amount": "1200.50", "category": "rent", "description": "Shop rent"},
        )
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["amount"], "1200.50")
        self.assertEqual(created.json()["category"], "rent")
