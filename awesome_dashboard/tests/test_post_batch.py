import json
from decimal import Decimal
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry
from frappe.tests import IntegrationTestCase

from awesome_dashboard.api.expense_posting import expense_batch_status, post_expense_batch
from awesome_dashboard.expense_posting import posting
from awesome_dashboard.expense_posting.posting import run_batch
from awesome_dashboard.tests.factories import make_ops_setup, new_line_id


class PostingTestCase(IntegrationTestCase):
	def setUp(self):
		self.setup = make_ops_setup()
		frappe.set_user(self.setup.api_user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def entry(self, ops_line_id=None, **over):
		return {
			"ops_line_id": ops_line_id or new_line_id(),
			"posting_date": "2026-12-02",
			"amount": "85.50",
			"expense_account": self.setup.expense_account,
			"cost_center": self.setup.cost_center,
			"user_remark": "Feed for the broilers",
			**over,
		}

	def post(self, *entries):
		return run_batch(self.setup.company, "k-test", list(entries))

	def submitted_count(self, line_id: str) -> int:
		return frappe.db.count("Journal Entry", {"ops_line_id": line_id, "docstatus": 1})

	def cancel_je(self, name: str) -> None:
		frappe.get_doc("Journal Entry", name).cancel()


class TestPostBatch(PostingTestCase):
	def test_a_batch_posts_one_submitted_entry_per_line(self):
		a, b = self.entry(), self.entry()
		posted = self.post(a, b)

		self.assertEqual(set(posted), {a["ops_line_id"], b["ops_line_id"]})
		for line_id, name in posted.items():
			je = frappe.get_doc("Journal Entry", name)
			self.assertEqual(je.docstatus, 1)
			self.assertEqual(je.ops_line_id, line_id)
			self.assertEqual(str(je.posting_date), "2026-12-02")
			self.assertEqual(je.user_remark, "Feed for the broilers")
			debit = [r for r in je.accounts if r.debit_in_account_currency]
			credit = [r for r in je.accounts if r.credit_in_account_currency]
			self.assertEqual([r.account for r in debit], [self.setup.expense_account])
			self.assertEqual([r.account for r in credit], [self.setup.cash_account])
			self.assertEqual({r.cost_center for r in je.accounts}, {self.setup.cost_center})
			self.assertEqual(Decimal(str(je.total_debit)), Decimal("85.50"))
			row = frappe.db.get_value("Ops Line Posting", line_id, ["status", "journal_entry"], as_dict=True)
			self.assertEqual((row.status, row.journal_entry), ("Submitted", name))

	def test_ops_entries_take_their_own_naming_series(self):
		# A batch holds its naming-series row until it commits. On its own series it never blocks
		# (or, under MariaDB 11.8 snapshot isolation, fails) Journal Entries made anywhere else.
		line = self.entry()
		name = self.post(line)[line["ops_line_id"]]
		self.assertTrue(name.startswith("ACC-JV-OPS-"), name)

	def test_one_bad_row_posts_nothing(self):
		good, bad = self.entry(), self.entry(amount="-1")
		with self.assertRaises(frappe.ValidationError):
			self.post(good, bad)
		frappe.db.rollback()
		self.assertEqual(self.submitted_count(good["ops_line_id"]), 0)
		self.assertFalse(frappe.db.exists("Ops Line Posting", good["ops_line_id"]))

	def test_a_failure_while_submitting_posts_nothing(self):
		a, b = self.entry(), self.entry()
		real_on_submit = JournalEntry.on_submit
		calls = []

		def on_submit(doc):
			calls.append(doc.ops_line_id)
			if len(calls) == 2:
				raise frappe.ValidationError("ERPNext refused the second entry")
			return real_on_submit(doc)

		with patch.object(JournalEntry, "on_submit", on_submit), self.assertRaises(frappe.ValidationError):
			self.post(a, b)
		frappe.db.rollback()
		self.assertEqual(len(calls), 2)
		for line in (a, b):
			self.assertEqual(frappe.db.count("Journal Entry", {"ops_line_id": line["ops_line_id"]}), 0)
			self.assertFalse(frappe.db.exists("Ops Line Posting", line["ops_line_id"]))

	def test_replaying_the_same_key_returns_the_existing_entries(self):
		a, b = self.entry(), self.entry()
		first = self.post(a, b)
		second = self.post(a, b)
		self.assertEqual(first, second)
		for line in (a, b):
			self.assertEqual(self.submitted_count(line["ops_line_id"]), 1)

	def test_a_posting_already_claimed_by_another_job_is_reused(self):
		# The path a concurrent job takes: its first read misses, its insert hits the primary key
		# of a row the other job has committed. The batch retries in a fresh transaction and reuses it.
		line = self.entry()
		first = self.post(line)[line["ops_line_id"]]
		frappe.db.commit()
		real_get_value = frappe.db.get_value
		missed = []

		def get_value(doctype, *args, **kwargs):
			if doctype == "Ops Line Posting" and not kwargs.get("for_update") and not missed:
				missed.append(True)
				return None
			return real_get_value(doctype, *args, **kwargs)

		with patch.object(frappe.db, "get_value", side_effect=get_value):
			again = self.post(line)[line["ops_line_id"]]
		self.assertTrue(missed)
		self.assertEqual(again, first)
		self.assertEqual(frappe.db.count("Journal Entry", {"ops_line_id": line["ops_line_id"]}), 1)

	def test_a_batch_that_loses_a_lock_race_retries_in_a_fresh_transaction(self):
		# MariaDB 11.8 snapshot isolation: a locking read of a row another job committed after this
		# transaction began raises 1020, which Frappe surfaces as QueryDeadlockError.
		line = self.entry()
		real_claim = posting._claim
		raised = []

		def claim(line_id):
			if not raised:
				raised.append(True)
				raise frappe.QueryDeadlockError("Record has changed since last read")
			return real_claim(line_id)

		with patch.object(posting, "_claim", side_effect=claim):
			posted = self.post(line)
		self.assertTrue(raised)
		self.assertEqual(self.submitted_count(line["ops_line_id"]), 1)
		self.assertEqual(
			posted[line["ops_line_id"]],
			frappe.db.get_value("Ops Line Posting", line["ops_line_id"], "journal_entry"),
		)

	def test_a_batch_that_keeps_losing_gives_up(self):
		with (
			patch.object(posting, "_claim", side_effect=frappe.QueryDeadlockError("still contended")),
			self.assertRaises(frappe.QueryDeadlockError),
		):
			self.post(self.entry())

	def test_a_cancelled_posting_is_posted_again(self):
		line = self.entry()
		first = self.post(line)[line["ops_line_id"]]
		self.cancel_je(first)
		frappe.db.set_value("Ops Line Posting", line["ops_line_id"], "status", "Cancelled")

		again = self.post(line)[line["ops_line_id"]]

		self.assertNotEqual(again, first)
		self.assertEqual(frappe.db.get_value("Journal Entry", again, "docstatus"), 1)
		row = frappe.db.get_value(
			"Ops Line Posting", line["ops_line_id"], ["status", "journal_entry"], as_dict=True
		)
		self.assertEqual((row.status, row.journal_entry), ("Submitted", again))

	def test_an_entry_cancelled_by_hand_in_desk_is_posted_again(self):
		line = self.entry()
		first = self.post(line)[line["ops_line_id"]]
		self.cancel_je(first)  # by hand: the posting row still says Submitted

		again = self.post(line)[line["ops_line_id"]]

		self.assertNotEqual(again, first)
		self.assertEqual(self.submitted_count(line["ops_line_id"]), 1)

	def test_the_endpoint_validates_then_queues_one_deduplicated_job(self):
		line = self.entry()
		with patch.object(frappe, "enqueue") as enqueue:
			result = post_expense_batch(self.setup.company, "k1", json.dumps([line]))
		self.assertEqual(result, {"job_id": "ops-k1"})
		enqueue.assert_called_once()
		args, kwargs = enqueue.call_args
		self.assertEqual(args, ("awesome_dashboard.expense_posting.posting.run_batch",))
		self.assertEqual(
			{k: kwargs[k] for k in ("queue", "job_id", "deduplicate", "company", "key")},
			{
				"queue": "long",
				"job_id": "ops-k1",
				"deduplicate": True,
				"company": self.setup.company,
				"key": "k1",
			},
		)
		self.assertEqual(kwargs["entries"], [line])

	def test_a_bad_batch_is_refused_before_anything_is_queued(self):
		with patch.object(frappe, "enqueue") as enqueue, self.assertRaises(frappe.ValidationError):
			post_expense_batch(self.setup.company, "k2", [self.entry(amount="0")])
		enqueue.assert_not_called()

	def test_a_missing_or_overlong_key_is_refused(self):
		for key in ("", "k" * 101):
			with patch.object(frappe, "enqueue") as enqueue, self.assertRaises(frappe.ValidationError):
				post_expense_batch(self.setup.company, key, [self.entry()])
			enqueue.assert_not_called()


class FailedResult:
	exc_string = (
		"Traceback (most recent call last):\n  File ...\n"
		"frappe.exceptions.ValidationError: line x: account disabled\n"
	)


class FailedJob:
	def get_status(self, refresh=True):
		return "failed"

	def latest_result(self):
		return FailedResult()


class TestBatchStatus(PostingTestCase):
	def status(self, ids, key=None, job=None):
		with patch("awesome_dashboard.api.expense_posting.get_job", return_value=job):
			return expense_batch_status(json.dumps(ids), key)

	def test_status_reports_each_line(self):
		posted, never = self.entry(), new_line_id()
		je = self.post(posted)[posted["ops_line_id"]]

		lines = self.status([posted["ops_line_id"], never])["lines"]

		self.assertEqual(lines[posted["ops_line_id"]], {"status": "Submitted", "journal_entry": je})
		self.assertEqual(lines[never], {"status": "NotPosted", "journal_entry": None})

	def test_status_does_not_need_the_job(self):
		line = self.entry()
		self.post(line)

		result = self.status([line["ops_line_id"]], key="gone", job=None)

		self.assertEqual(result["lines"][line["ops_line_id"]]["status"], "Submitted")
		self.assertEqual(result["job"], {"status": "none", "error": None})

	def test_a_failed_job_reports_its_error(self):
		result = self.status([new_line_id()], key="k-failed", job=FailedJob())
		self.assertEqual(
			result["job"],
			{"status": "failed", "error": "frappe.exceptions.ValidationError: line x: account disabled"},
		)

	def test_an_entry_cancelled_in_desk_reports_cancelled(self):
		line = self.entry()
		je = self.post(line)[line["ops_line_id"]]
		self.cancel_je(je)

		lines = self.status([line["ops_line_id"]])["lines"]

		self.assertEqual(lines[line["ops_line_id"]], {"status": "Cancelled", "journal_entry": je})
