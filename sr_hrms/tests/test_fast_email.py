import unittest
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from threading import Barrier, Event
from unittest.mock import patch

import frappe
from frappe.utils import add_to_date, now_datetime
from sr_hrms.services import fast_email as fast


class FastEmailTests(unittest.TestCase):
    """Synthetic queue rows only; never connect to SMTP or enqueue real jobs."""

    def setUp(self):
        frappe.db.rollback()
        frappe.set_user('Administrator')
        self.names = []
        self.enqueue_patch = patch.object(frappe, 'enqueue')
        self.enqueue = self.enqueue_patch.start()

    def tearDown(self):
        frappe.db.rollback()
        for name in self.names:
            frappe.db.delete('Email Queue Recipient', {'parent': name})
            frappe.db.delete('Email Queue', {'name': name})
        frappe.db.commit()
        self.enqueue_patch.stop()

    def message(self, **values):
        doc = frappe.get_doc(dict(doctype='Email Queue', sender='qa@example.invalid',
            message='Subject: Synthetic fast email test\n\nTest', status='Not Sent',
            recipients=[dict(recipient='recipient@example.invalid', status='Not Sent')],
            **values))
        doc.insert(ignore_permissions=True)
        self.names.append(doc.name)
        self.assertIsInstance(doc, fast.ImmediateEmailQueue)
        return doc

    def test_dispatch_only_after_commit(self):
        doc = self.message()
        self.enqueue.assert_not_called()
        frappe.db.commit()
        self.enqueue.assert_called_once_with('sr_hrms.services.fast_email.send',
            name=doc.name, queue='short', timeout=300,
            job_id='hrms-email-' + doc.name, deduplicate=True)

    def test_full_rollback_discards_dispatch(self):
        self.message()
        frappe.db.rollback()
        frappe.db.commit()
        self.enqueue.assert_not_called()

    def test_savepoint_rollback_discards_deleted_queue(self):
        frappe.db.savepoint('fast_email_test')
        self.message()
        frappe.db.rollback(save_point='fast_email_test')
        frappe.db.commit()
        self.enqueue.assert_not_called()

    def test_future_email_keeps_scheduled_delivery(self):
        doc = self.message(send_after=add_to_date(now_datetime(), hours=1))
        frappe.db.commit()
        self.enqueue.assert_not_called()
        with patch.object(fast.EmailQueue, 'send') as smtp:
            doc.send()
        smtp.assert_not_called()

    def test_redis_failure_keeps_durable_queue_for_retry(self):
        doc = self.message()
        self.enqueue.side_effect = ConnectionError('Synthetic Redis outage')
        with patch.object(frappe, 'log_error') as log:
            frappe.db.commit()
        log.assert_called_once()
        self.assertEqual(frappe.db.get_value('Email Queue', doc.name, 'status'), 'Not Sent')

    def test_stale_worker_does_not_resend_claimed_or_sent_email(self):
        doc = self.message()
        frappe.db.commit()
        for status in ('Sending', 'Sent'):
            frappe.db.set_value('Email Queue', doc.name, 'status', status)
            with patch.object(fast.EmailQueue, 'send') as smtp:
                doc.send()
            smtp.assert_not_called()

    def test_pending_message_uses_fresh_locked_document(self):
        doc = self.message()
        frappe.db.commit()
        with patch.object(fast.EmailQueue, 'send', autospec=True) as smtp:
            doc.send()
        current = smtp.call_args.args[0]
        self.assertIsNot(current, doc)
        self.assertTrue(current.flags.for_update)
        self.assertEqual(current.name, doc.name)

    def test_concurrent_senders_claim_one_email_only(self):
        doc = self.message()
        frappe.db.commit()
        site, sites_path = frappe.local.site, frappe.local.sites_path
        loaded, release = Barrier(2), Event()
        claims = []

        def smtp(current, **kwargs):
            claims.append(current.name)
            current.update_status(status='Sending', commit=True)
            if not release.wait(10):
                raise AssertionError('Competing worker did not skip claimed email')
            current.update_status(status='Sent', commit=True)

        def worker():
            frappe.init(site=site, sites_path=sites_path)
            frappe.connect()
            frappe.set_user('Administrator')
            try:
                stale = frappe.get_doc('Email Queue', doc.name)
                loaded.wait(timeout=10)  # Both workers initially see Not Sent.
                stale.send()
                frappe.db.commit()
            finally:
                frappe.destroy()

        with patch.object(fast.EmailQueue, 'send', autospec=True, side_effect=smtp):
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(worker) for _ in range(2)]
                try:
                    done, _ = wait(jobs, timeout=8, return_when=FIRST_COMPLETED)
                    self.assertTrue(done, 'One worker should skip while the other sends')
                    for job in done:
                        job.result()
                finally:
                    release.set()
                for job in jobs:
                    job.result(timeout=10)
        self.assertEqual(claims, [doc.name])

    def test_suspension_and_muting_still_prevent_smtp(self):
        doc = self.message()
        frappe.db.commit()
        with patch.object(frappe, 'are_emails_muted', return_value=True), \
                patch.object(fast.EmailQueue, 'get_email_account') as account:
            doc.send()
        account.assert_not_called()
        with patch.object(frappe, 'are_emails_muted', return_value=False), \
                patch.object(frappe.db, 'get_default', return_value=1), \
                patch.object(fast.EmailQueue, 'get_email_account') as account:
            doc.send()
        account.assert_not_called()
