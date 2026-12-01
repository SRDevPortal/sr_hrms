import unittest
from unittest.mock import Mock, patch

import frappe
from frappe.email.doctype.email_queue.email_queue import EmailQueue
from sr_hrms.setup.admin_email_permissions import install
from sr_hrms.services.email_queue_access import send_now
from sr_hrms.services.fast_email import ImmediateEmailQueue


class QueuePermissionInstall(unittest.TestCase):
    def test_admin_read_only_repeatable_and_other_roles_preserved(self):
        fields = ['role', 'permlevel', 'read', 'write', 'create', 'delete', 'submit',
                  'cancel', 'export', 'report', 'share', 'email']
        def existing():
            dt = 'Custom DocPerm' if frappe.db.exists('Custom DocPerm', {'parent':'Email Queue'}) else 'DocPerm'
            return sorted([dict(r) for r in frappe.get_all(dt,
                filters={'parent':'Email Queue', 'role':['!=','Admin HRO']}, fields=fields)],
                key=lambda r:(r['role'],r['permlevel']))
        before = existing()
        try:
            install()
            install()
            self.assertEqual(existing(), before)
            rows = frappe.get_all('Custom DocPerm', filters={
                'parent':'Email Queue','role':'Admin HRO','permlevel':0}, fields=['*'])
            self.assertEqual(len(rows),1)
            self.assertEqual((rows[0].read,rows[0].select),(1,1))
            for action in ('write','create','delete','submit','cancel','amend','export','import','share','email'):
                self.assertFalse(rows[0].get(action),action)
            with patch('frappe.get_roles', return_value=['Admin HRO']):
                from frappe.permissions import get_role_permissions
                permissions = get_role_permissions(frappe.get_meta('Email Queue'), user='queue-permission-test@example.invalid')
                self.assertTrue(permissions.get('read'))
                self.assertFalse(permissions.get('write'))
            account=frappe.db.get_value('Custom DocPerm',{'parent':'Email Account','role':'Admin HRO','permlevel':0},
                ['read','write','create'],as_dict=True)
            self.assertEqual(dict(account),dict(read=0,write=0,create=0))
        finally:
            frappe.db.rollback()
            frappe.clear_cache(doctype='Email Queue')
            frappe.clear_cache(doctype='Email Account')


class QueueMutationPermissions(unittest.TestCase):
    def test_read_only_cannot_send_even_with_force(self):
        doc=Mock();doc.check_permission.side_effect=frappe.PermissionError
        with patch('frappe.get_doc',return_value=doc), patch(
                'frappe.email.doctype.email_queue.email_queue.send_now') as send:
            with self.assertRaises(frappe.PermissionError):send_now('QUEUE',force_send=True)
            doc.check_permission.assert_called_once_with('write')
            send.assert_not_called()

    def test_authorized_sender_keeps_native_behavior(self):
        doc=Mock()
        with patch('frappe.get_doc',return_value=doc), patch(
                'frappe.email.doctype.email_queue.email_queue.send_now',return_value='ok') as send:
            self.assertEqual(send_now('QUEUE',force_send=True),'ok')
            doc.check_permission.assert_called_once_with('write')
            send.assert_called_once_with('QUEUE',force_send=True)

    def test_read_only_cannot_retry(self):
        doc=ImmediateEmailQueue({'doctype':'Email Queue','name':'QUEUE','status':'Error'})
        with patch.object(doc,'check_permission',side_effect=frappe.PermissionError), patch.object(
                EmailQueue,'retry_sending') as retry:
            with self.assertRaises(frappe.PermissionError):doc.retry_sending()
            retry.assert_not_called()
            self.assertEqual(doc.status,'Error')

    def test_authorized_retry_keeps_native_behavior(self):
        doc=ImmediateEmailQueue({'doctype':'Email Queue','name':'QUEUE','status':'Error'})
        with patch.object(doc,'check_permission') as permission, patch.object(EmailQueue,'retry_sending') as retry:
            doc.retry_sending()
            permission.assert_called_once_with('write')
            retry.assert_called_once()
