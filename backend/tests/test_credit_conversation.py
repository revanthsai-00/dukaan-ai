import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api.routes import mark_customer_reminded
from app.db.session import Base
from app.models.credit import CreditConversation, CreditRepayment, CreditTransaction, CreditTransactionItem, Customer
from app.models.inventory import InventoryItem
from app.models.expense import Expense
from app.models.sale import Sale
from app.models.supplier import Supplier, SupplierPayment, SupplierPurchase, SupplierPurchaseItem
from app.schemas.sale import CreditItem, CreditParseResult, CustomerDueReminderOut, CustomerReminderMarkedOut, DataQueryParseResult
from app.services.credit_conversation import answer_data_question, customer_balances, customer_due_reminders, customer_history, process_credit_message
from app.services.inventory import InsufficientStock


class FakeGroqParser:
    """Supplies deterministic Groq-shaped results so these tests never call an LLM."""

    def __init__(self, results):
        self.results = iter(results)

    def parse_credit(self, text, pending):
        return next(self.results)

    def parse_data_query(self, question, inventory_products=None, supplier_names=None):
        return next(self.results)


class CreditConversationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.Session()
        for product_name in ("rice bags", "rice", "oil tins", "gold chain", "silver chain"):
            self.db.add(InventoryItem(
                product_name=product_name,
                normalized_name=product_name,
                quantity_on_hand=Decimal("1000"),
            ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_credit_requires_separate_confirmation_and_updates_customer_balance(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500"), reply="Which product and quantity?"),
            CreditParseResult(intent="correction", product_name="rice bags", quantity=Decimal("5"), reply="Confirm this credit?"),
            CreditParseResult(intent="confirm", reply="Saved."),
        ])
        first = process_credit_message(self.db, "conv-1", "Ramesh ki 500 rupees credit ichanu", parser)
        self.assertEqual(first["status"], "pending")
        second = process_credit_message(self.db, "conv-1", "5 rice bags", parser)
        self.assertEqual(second["status"], "awaiting_confirmation")
        self.assertEqual(second["pending"]["unit_price"], "100.00")
        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])

        confirmed = process_credit_message(self.db, "conv-1", "confirm", parser)
        self.assertEqual(confirmed["status"], "confirmed")
        rows = self.db.scalars(select(CreditTransaction)).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].amount, Decimal("500.00"))
        self.assertEqual(rows[0].unit_price, Decimal("100.00"))
        self.assertEqual(
            rows[0].due_date,
            datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=30),
        )
        self.assertEqual(customer_balances(self.db)[0]["outstanding"], Decimal("500.00"))
        rice_stock = self.db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags"))
        self.assertEqual(rice_stock.quantity_on_hand, Decimal("995.000"))
        self.assertIsNone(self.db.get(CreditConversation, "conv-1").pending)

    def test_confirmed_credit_cannot_exceed_inventory_stock(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
            CreditParseResult(intent="correction", product_name="rice bags", quantity=Decimal("5")),
        ])
        process_credit_message(self.db, "conv-stock", "Ramesh 500 credit", parser)
        process_credit_message(self.db, "conv-stock", "5 rice bags", parser)
        rice_stock = self.db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags"))
        rice_stock.quantity_on_hand = Decimal("2")
        self.db.commit()

        with self.assertRaises(InsufficientStock):
            process_credit_message(self.db, "conv-stock", "confirm", FakeGroqParser([]))
        self.db.rollback()

        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])
        self.assertEqual(
            self.db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags")).quantity_on_hand,
            Decimal("2.000"),
        )

    def test_correction_changes_pending_details_and_cancel_never_saves(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
            CreditParseResult(intent="correction", product_name="rice", quantity=Decimal("5")),
            CreditParseResult(intent="correction", quantity=Decimal("4"), reply="Updated."),
            CreditParseResult(intent="cancel", reply="Cancelled."),
        ])
        process_credit_message(self.db, "conv-2", "Ramesh 500 credit", parser)
        process_credit_message(self.db, "conv-2", "5 rice", parser)
        corrected = process_credit_message(self.db, "conv-2", "actually 4", parser)
        self.assertEqual(corrected["status"], "awaiting_confirmation")
        self.assertEqual(corrected["pending"]["quantity"], "4")
        self.assertEqual(corrected["pending"]["unit_price"], "125.00")
        cancelled = process_credit_message(self.db, "conv-2", "cancel", parser)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])
        self.assertEqual(customer_balances(self.db), [])

    def test_unit_price_is_not_derived_when_total_does_not_divide_to_cents(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
            CreditParseResult(intent="credit", product_name="oil tins", quantity=Decimal("3")),
        ])
        process_credit_message(self.db, "conv-3", "Ramesh 500 credit", parser)
        result = process_credit_message(self.db, "conv-3", "3 oil tins", parser)
        self.assertEqual(result["status"], "pending")
        self.assertIsNone(result["pending"]["unit_price"])
        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])

    def test_confirmation_without_complete_pending_details_does_not_save(self):
        result = process_credit_message(self.db, "conv-4", "confirm", FakeGroqParser([]))
        self.assertEqual(result["status"], "idle")
        self.assertIn("no pending credit", result["reply"])
        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])

    def test_new_credit_does_not_overwrite_an_existing_pending_draft(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500"), product_name="rice", quantity=Decimal("5")),
            CreditParseResult(intent="credit", customer_name="Sita", amount=Decimal("200")),
        ])
        process_credit_message(self.db, "conv-5", "Ramesh rice 5 units 500", parser)
        result = process_credit_message(self.db, "conv-5", "Sita 200 credit", parser)
        self.assertEqual(result["status"], "awaiting_confirmation")
        self.assertEqual(result["pending"]["customer_name"], "Ramesh")
        self.assertEqual(result["pending"]["amount"], "500.00")
        self.assertEqual(result["pending"]["product_name"], "rice")
        self.assertEqual(result["pending"]["quantity"], "5")

    def test_short_follow_up_classified_as_credit_continues_the_existing_draft(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
            CreditParseResult(intent="credit", product_name="rice bags", quantity=Decimal("5")),
        ])
        process_credit_message(self.db, "conv-6", "Ramesh ki 500 rupees credit ichanu", parser)
        result = process_credit_message(self.db, "conv-6", "5 rice bags", parser)
        self.assertEqual(result["status"], "awaiting_confirmation")
        self.assertEqual(result["pending"]["product_name"], "rice bags")
        self.assertEqual(result["pending"]["quantity"], "5")
        self.assertEqual(result["pending"]["unit_price"], "100.00")
        self.assertEqual(self.db.scalars(select(CreditTransaction)).all(), [])

    def test_confirm_with_missing_product_and_quantity_explains_what_is_needed(self):
        parser = FakeGroqParser([CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500"))])
        process_credit_message(self.db, "conv-7", "Ramesh ki 500 rupees credit ichanu", parser)
        result = process_credit_message(self.db, "conv-7", "CONFIRM", FakeGroqParser([]))
        self.assertEqual(result["status"], "pending")
        self.assertIn("which product was given", result["reply"])
        self.assertIn("how many were given", result["reply"])
        self.assertIn("Ramesh's ₹500", result["reply"])

    def test_repeating_same_customer_and_amount_continues_pending_credit(self):
        parser = FakeGroqParser([
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
            CreditParseResult(intent="credit", customer_name="Ramesh", amount=Decimal("500")),
        ])
        process_credit_message(self.db, "conv-8", "Ramesh ki 500 rupees credit ichanu", parser)
        result = process_credit_message(self.db, "conv-8", "Ramesh ki 500 rupees credit ichanu", parser)
        self.assertEqual(result["status"], "pending")
        self.assertIn("product", result["reply"])
        self.assertIn("quantity", result["reply"])

    def test_repayment_requires_confirmation_and_reduces_outstanding_balance(self):
        customer = Customer(name="Ramesh", normalized_name="ramesh")
        self.db.add(customer)
        self.db.flush()
        self.db.add(CreditTransaction(customer_id=customer.id, product_name="rice", quantity=Decimal("5"), unit_price=Decimal("100"), amount=Decimal("500"), source_text="seed"))
        self.db.commit()
        parser = FakeGroqParser([CreditParseResult(intent="repayment", customer_name="Ramesh", amount=Decimal("200"))])

        pending = process_credit_message(self.db, "repay-1", "Ramesh 200 ichadu", parser)
        self.assertEqual(pending["status"], "awaiting_confirmation")
        self.assertEqual(customer_balances(self.db)[0]["outstanding"], Decimal("500.00"))
        saved = process_credit_message(self.db, "repay-1", "confirm", FakeGroqParser([]))
        self.assertEqual(saved["status"], "confirmed")
        self.assertIsNotNone(saved["repayment"])
        self.assertEqual(customer_balances(self.db)[0]["outstanding"], Decimal("300.00"))

    def test_repayment_cannot_exceed_customer_outstanding(self):
        customer = Customer(name="Ramesh", normalized_name="ramesh")
        self.db.add(customer)
        self.db.flush()
        self.db.add(CreditTransaction(customer_id=customer.id, product_name="rice", quantity=Decimal("5"), unit_price=Decimal("100"), amount=Decimal("500"), source_text="seed"))
        self.db.commit()
        parser = FakeGroqParser([CreditParseResult(intent="repayment", customer_name="Ramesh", amount=Decimal("600"))])
        process_credit_message(self.db, "repay-2", "Ramesh paid 600", parser)
        rejected = process_credit_message(self.db, "repay-2", "confirm", FakeGroqParser([]))
        self.assertEqual(rejected["status"], "pending")
        self.assertIn("₹500.00 outstanding", rejected["reply"])

    def test_clear_repayment_language_overrides_an_incorrect_llm_credit_label(self):
        customer = Customer(name="Jahnavi", normalized_name="jahnavi")
        self.db.add(customer)
        self.db.flush()
        self.db.add(CreditTransaction(customer_id=customer.id, product_name="gold chain", quantity=Decimal("3"), unit_price=Decimal("1000"), amount=Decimal("3000"), source_text="seed"))
        self.db.commit()
        parser = FakeGroqParser([CreditParseResult(intent="credit", customer_name="Jahnavi", amount=Decimal("3000"))])

        pending = process_credit_message(self.db, "repay-clear", "Jahnavi repaid 3000", parser)
        self.assertEqual(pending["status"], "awaiting_confirmation")
        self.assertEqual(pending["pending"]["transaction_type"], "repayment")
        saved = process_credit_message(self.db, "repay-clear", "confirm repayment", FakeGroqParser([]))
        self.assertEqual(saved["status"], "confirmed")
        self.assertEqual(customer_balances(self.db)[0]["outstanding"], Decimal("0.00"))

    def test_customer_history_has_chronological_entries_and_running_balance(self):
        customer = Customer(name="Ramesh", normalized_name="ramesh")
        self.db.add(customer)
        self.db.flush()
        self.db.add(CreditTransaction(customer_id=customer.id, product_name="rice", quantity=Decimal("5"), unit_price=Decimal("100"), amount=Decimal("500"), source_text="Ramesh rice credit"))
        self.db.flush()
        self.db.add(CreditRepayment(customer_id=customer.id, amount=Decimal("200"), source_text="Ramesh paid 200"))
        self.db.commit()

        history = customer_history(self.db, customer.id)
        self.assertEqual(history["outstanding"], Decimal("300.00"))
        self.assertEqual([entry["entry_type"] for entry in history["entries"]], ["credit", "repayment"])
        self.assertEqual([entry["running_balance"] for entry in history["entries"]], [Decimal("500.00"), Decimal("300.00")])
        self.assertEqual(history["entries"][0]["product_name"], "rice")

    def test_due_reminders_allocate_repayments_oldest_credit_first(self):
        today = date(2025, 1, 15)
        customer = Customer(name="Ramesh", normalized_name="ramesh")
        self.db.add(customer)
        self.db.flush()
        self.db.add_all([
            CreditTransaction(
                customer_id=customer.id,
                product_name="rice",
                quantity=Decimal("1"),
                unit_price=Decimal("100"),
                amount=Decimal("100"),
                due_date=today - timedelta(days=1),
                source_text="old credit",
                created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            ),
            CreditTransaction(
                customer_id=customer.id,
                product_name="oil",
                quantity=Decimal("2"),
                unit_price=Decimal("100"),
                amount=Decimal("200"),
                due_date=today + timedelta(days=3),
                source_text="recent credit",
                created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            ),
            CreditTransaction(
                customer_id=customer.id,
                product_name="sugar",
                quantity=Decimal("3"),
                unit_price=Decimal("100"),
                amount=Decimal("300"),
                due_date=today + timedelta(days=60),
                source_text="later credit",
                created_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
            ),
        ])
        self.db.flush()
        self.db.add(CreditRepayment(
            customer_id=customer.id,
            amount=Decimal("50"),
            source_text="partial repayment",
            created_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
        ))
        self.db.commit()

        reminders = customer_due_reminders(self.db, today=today)

        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["overdue_amount"], Decimal("50.00"))
        self.assertEqual(reminders[0]["due_soon_amount"], Decimal("200.00"))
        self.assertEqual(reminders[0]["outstanding"], Decimal("250.00"))
        self.assertEqual(reminders[0]["balance_outstanding"], Decimal("550.00"))
        self.assertEqual(reminders[0]["next_due_date"], today - timedelta(days=1))
        self.assertIsNone(reminders[0]["last_reminded_at"])
        self.assertEqual(
            CustomerDueReminderOut.model_validate(reminders[0]).customer_id,
            customer.id,
        )

    def test_mark_customer_reminded_persists_follow_up_timestamp(self):
        customer = Customer(name="Ramesh", normalized_name="ramesh")
        self.db.add(customer)
        self.db.commit()

        result = mark_customer_reminded(customer.id, self.db)

        self.assertEqual(result["customer_id"], customer.id)
        self.assertIsNotNone(self.db.get(Customer, customer.id).last_reminded_at)
        self.assertEqual(
            CustomerReminderMarkedOut.model_validate(result).customer_id,
            customer.id,
        )

    def test_inventory_question_returns_current_products_and_low_stock_status(self):
        rice = self.db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "rice bags"))
        rice.quantity_on_hand = Decimal("12")
        rice.low_stock_threshold = Decimal("20")
        self.db.commit()
        parser = FakeGroqParser([DataQueryParseResult(intent="inventory_status")])

        result = answer_data_question(self.db, "What's in stock?", parser)

        rice_row = next(row for row in result["rows"] if row["product_name"] == "rice bags")
        self.assertIn("5 products are tracked", result["answer"])
        self.assertEqual(rice_row["quantity_on_hand"], Decimal("12.000"))
        self.assertEqual(rice_row["status"], "Low stock")

    def test_low_stock_question_only_lists_products_at_or_below_threshold(self):
        parser = FakeGroqParser([DataQueryParseResult(intent="low_stock_items")])

        result = answer_data_question(self.db, "Which products are low?", parser)

        self.assertEqual(result["rows"], [])
        self.assertIn("No products are at or below", result["answer"])
        item = self.db.scalar(select(InventoryItem).where(InventoryItem.normalized_name == "oil tins"))
        item.quantity_on_hand = Decimal("2")
        item.low_stock_threshold = Decimal("5")
        self.db.commit()
        result = answer_data_question(
            self.db,
            "Which products are low?",
            FakeGroqParser([DataQueryParseResult(intent="low_stock_items")]),
        )
        self.assertEqual([row["product_name"] for row in result["rows"]], ["oil tins"])

    def test_product_inventory_query_matches_catalog_name_and_handles_unknown(self):
        parser = FakeGroqParser([DataQueryParseResult(intent="product_inventory", product_name="  RICE   BAGS ")])

        result = answer_data_question(self.db, "How much rice is left?", parser)

        self.assertEqual(result["rows"][0]["product_name"], "rice bags")
        self.assertIn("1000.000 on hand", result["answer"])
        missing = answer_data_question(
            self.db,
            "How much tea is left?",
            FakeGroqParser([DataQueryParseResult(intent="product_inventory", product_name="tea")]),
        )
        self.assertIn("not in the tracked inventory", missing["answer"])

    def test_daily_summary_reads_sales_costs_expenses_and_supplier_payments(self):
        supplier = Supplier(name="Fresh Foods", normalized_name="fresh foods")
        self.db.add(supplier)
        self.db.flush()
        purchase = SupplierPurchase(
            supplier_id=supplier.id,
            total_amount=Decimal("50"),
            amount_paid=Decimal("25"),
            source_text="rice bags",
        )
        self.db.add(purchase)
        self.db.flush()
        self.db.add_all([
            SupplierPurchaseItem(
                purchase_id=purchase.id,
                product_name="rice bags",
                quantity=Decimal("10"),
                unit_cost=Decimal("5"),
                line_total=Decimal("50"),
            ),
            Sale(
                product_name="rice bags",
                quantity=Decimal("1"),
                unit_price=Decimal("10"),
                total_amount=Decimal("10"),
                payment_method="cash",
                source_text="sold rice",
            ),
            Expense(
                amount=Decimal("2"),
                category="transport",
                description="delivery",
                expense_date=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
            ),
        ])
        self.db.commit()

        result = answer_data_question(
            self.db,
            "How did my shop do today?",
            FakeGroqParser([DataQueryParseResult(intent="daily_summary")]),
        )

        summary = result["rows"][0]
        self.assertEqual(summary["sales_total"], Decimal("10.00"))
        self.assertEqual(summary["cash_sales"], Decimal("10.00"))
        self.assertEqual(summary["expenses_total"], Decimal("2.00"))
        self.assertEqual(summary["supplier_payments"], Decimal("25.00"))
        self.assertEqual(summary["estimated_net_profit"], Decimal("3.00"))

    def test_sales_and_expense_reports_use_requested_trailing_day_window(self):
        business_timezone = ZoneInfo("Asia/Kolkata")
        today = datetime.now(business_timezone).date()
        amounts = [Decimal("10"), Decimal("20"), Decimal("30"), Decimal("40")]
        for days_ago, amount in zip((0, 6, 7, 13), amounts):
            entry_date = today - timedelta(days=days_ago)
            created_at = datetime(
                entry_date.year,
                entry_date.month,
                entry_date.day,
                12,
                tzinfo=business_timezone,
            ).astimezone(timezone.utc)
            self.db.add_all([
                Sale(
                    product_name="test goods",
                    quantity=Decimal("1"),
                    unit_price=amount,
                    total_amount=amount,
                    payment_method="cash",
                    source_text="test sale",
                    created_at=created_at,
                ),
                Expense(
                    amount=amount,
                    category="other",
                    description="test expense",
                    expense_date=entry_date,
                    created_at=created_at,
                ),
            ])
        self.db.commit()

        weekly_sales = answer_data_question(
            self.db,
            "Show weekly sales",
            FakeGroqParser([DataQueryParseResult(intent="sales_today", period_days=7)]),
        )
        weekly_expenses = answer_data_question(
            self.db,
            "Show expenses for the last 7 days",
            FakeGroqParser([DataQueryParseResult(intent="expenses_today", period_days=7)]),
        )
        custom_summary = answer_data_question(
            self.db,
            "Show the last 14 days",
            FakeGroqParser([DataQueryParseResult(intent="daily_summary", period_days=14)]),
        )

        self.assertEqual(weekly_sales["rows"][0]["sales_total"], Decimal("30.00"))
        self.assertEqual(weekly_sales["rows"][0]["period_days"], 7)
        self.assertEqual(sum((row["amount"] for row in weekly_expenses["rows"]), Decimal("0")), Decimal("30.00"))
        self.assertEqual(custom_summary["rows"][0]["sales_total"], Decimal("100.00"))
        self.assertEqual(custom_summary["rows"][0]["expenses_total"], Decimal("100.00"))
        self.assertEqual(custom_summary["rows"][0]["period_days"], 14)

    def test_expense_query_returns_today_expense_rows(self):
        self.db.add(Expense(
            amount=Decimal("120"),
            category="utilities",
            description="electricity",
            expense_date=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
        ))
        self.db.commit()

        result = answer_data_question(
            self.db,
            "What were my expenses today?",
            FakeGroqParser([DataQueryParseResult(intent="expenses_today")]),
        )

        self.assertEqual(result["rows"][0]["description"], "electricity")
        self.assertEqual(result["rows"][0]["amount"], Decimal("120.00"))

    def test_supplier_balance_and_history_queries_read_ledger(self):
        supplier = Supplier(name="Fresh Foods", normalized_name="fresh foods")
        self.db.add(supplier)
        self.db.flush()
        purchase = SupplierPurchase(
            supplier_id=supplier.id,
            total_amount=Decimal("100"),
            amount_paid=Decimal("20"),
            source_text="rice delivery",
        )
        self.db.add(purchase)
        self.db.flush()
        self.db.add_all([
            SupplierPurchaseItem(
                purchase_id=purchase.id,
                product_name="rice bags",
                quantity=Decimal("2"),
                unit_cost=Decimal("50"),
                line_total=Decimal("100"),
            ),
            SupplierPayment(supplier_id=supplier.id, amount=Decimal("30"), source_text="paid later"),
        ])
        self.db.commit()

        balance = answer_data_question(
            self.db,
            "How much do I owe Fresh Foods?",
            FakeGroqParser([DataQueryParseResult(intent="supplier_balance", supplier_name="Fresh Foods")]),
        )
        history = answer_data_question(
            self.db,
            "Show Fresh Foods ledger",
            FakeGroqParser([DataQueryParseResult(intent="supplier_history", supplier_name="Fresh Foods")]),
        )

        self.assertEqual(balance["rows"][0]["outstanding"], Decimal("50.00"))
        self.assertEqual([row["entry_type"] for row in history["rows"]], ["purchase", "payment"])
        self.assertEqual(history["rows"][-1]["outstanding"], Decimal("50.00"))

    def test_multiple_credit_items_save_under_one_confirmed_credit(self):
        parser = FakeGroqParser([
            CreditParseResult(
                intent="credit",
                customer_name="Jahnavi",
                amount=Decimal("5000"),
                items=[
                    CreditItem(product_name="gold chain", quantity=Decimal("3"), unit_price=Decimal("1000")),
                    CreditItem(product_name="silver chain", quantity=Decimal("4"), unit_price=Decimal("500")),
                ],
            )
        ])
        pending = process_credit_message(self.db, "multi-1", "Jahnavi 3 gold chain 1000 each and 4 silver chain 500 each credit 5000", parser)
        self.assertEqual(pending["status"], "awaiting_confirmation")
        self.assertEqual(len(pending["pending"]["items"]), 2)
        saved = process_credit_message(self.db, "multi-1", "confirm", FakeGroqParser([]))
        self.assertEqual(saved["status"], "confirmed")
        credit = self.db.scalars(select(CreditTransaction)).one()
        items = self.db.scalars(select(CreditTransactionItem).where(CreditTransactionItem.credit_transaction_id == credit.id)).all()
        self.assertEqual(credit.amount, Decimal("5000.00"))
        self.assertEqual([(item.product_name, item.amount) for item in items], [("gold chain", Decimal("3000.00")), ("silver chain", Decimal("2000.00"))])
        history = customer_history(self.db, credit.customer_id)
        self.assertEqual(len(history["entries"][0]["items"]), 2)


if __name__ == "__main__":
    unittest.main()
