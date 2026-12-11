"""Exercise production session validation with a controlled clock and TTL cache."""
import ast
import hmac
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest


class JoiningSessionTimingTests(unittest.TestCase):
    def setUp(self):
        self.start = self.now = datetime(2026, 12, 8, 12)
        self.entries = {}
        self.doc = SimpleNamespace(generation=1, revoked=False, status='Draft',
                                   expires_on=self.start + timedelta(days=7), token_hash='correct-invitation')
        def fail(message, *args):
            raise PermissionError(message)
        def get_value(key, **kwargs):
            value, deadline = self.entries.get(key, (None, self.now))
            return deepcopy(value) if self.now < deadline else None
        def set_value(key, value, expires_in_sec):
            self.entries[key] = (deepcopy(value), self.now + timedelta(seconds=expires_in_sec))
        cache = SimpleNamespace(get_value=get_value, set_value=set_value,
                                delete_value=lambda key: self.entries.pop(key, None))
        frappe = SimpleNamespace(local=SimpleNamespace(request_ip='test'), cache=lambda: cache,
                                 get_doc=lambda *args, **kwargs: self.doc, throw=fail, PermissionError=PermissionError)
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'services/joining.py').read_text(encoding='utf-8'))
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('session_doc', 'session_limits', 'candidate_view')]
        for node in functions:
            node.decorator_list = []
        scope = dict(hmac=hmac, view=lambda doc, candidate: {'name':'Synthetic'}, frappe=frappe, enabled=lambda: None, limited=lambda *args: None,
                     digest=lambda value: value, now_datetime=lambda: self.now,
                     get_datetime=lambda value: datetime.fromisoformat(value) if isinstance(value, str) else value,
                     timedelta=timedelta, settings=lambda: {'candidate_idle_minutes':60, 'candidate_max_minutes':480},
                     APP='Joining Application', TERMINAL={'Rejected', 'Withdrawn', 'Converted'},
                     EDITABLE={'Draft', 'Changes Requested'})
        exec(compile(ast.Module(body=functions, type_ignores=[]), 'joining_session', 'exec'), scope)
        self.session_doc = scope['session_doc']
        self.candidate_view = scope['candidate_view']
        idle, maximum = scope['session_limits']()
        set_value('joining:session:test', {'name':'Synthetic', 'generation':1,
                  'absolute_expires_on':str(self.start + timedelta(minutes=maximum))}, idle * 60)

    def advance(self, seconds):
        self.now = self.start + timedelta(seconds=seconds)

    def test_valid_at_59_minutes_59_seconds_without_activity(self):
        self.advance(3599)
        self.assertIs(self.session_doc('test', edit=True), self.doc)
        self.assertEqual(self.entries['joining:session:test'][1], self.now + timedelta(minutes=60))

    def test_idle_expiry_at_60_minutes(self):
        self.advance(3600)
        with self.assertRaisesRegex(PermissionError, 'session expired'):
            self.session_doc('test')

    def test_activity_at_59_minutes_renews_for_another_60(self):
        self.advance(59 * 60)
        self.session_doc('test')
        self.advance(118 * 60 + 59)
        self.assertIs(self.session_doc('test'), self.doc)

    def test_active_session_survives_three_hours(self):
        for minute in range(1, 181):
            self.advance(minute * 60)
            self.assertIs(self.session_doc('test'), self.doc)

    def test_absolute_eight_hour_limit_is_not_extended(self):
        for minute in range(1, 480):
            self.advance(minute * 60)
            self.session_doc('test')
        self.advance(480 * 60)
        with self.assertRaisesRegex(PermissionError, 'session expired'):
            self.session_doc('test')

    def test_invitation_expiry_can_end_session_before_60_minutes(self):
        self.doc.expires_on = self.start + timedelta(minutes=10)
        self.advance(10 * 60)
        with self.assertRaisesRegex(PermissionError, 'no longer available'):
            self.session_doc('test')

    def test_revocation_invalidates_session_immediately(self):
        self.doc.revoked = True
        self.advance(60)
        with self.assertRaisesRegex(PermissionError, 'no longer available'):
            self.session_doc('test')

    def test_refresh_resumes_matching_invitation_without_new_verification(self):
        self.advance(3599)
        self.assertEqual(self.candidate_view('test', token='correct-invitation'), {'name':'Synthetic'})

    def test_refresh_rejects_different_invitation(self):
        with self.assertRaisesRegex(PermissionError, 'Verify this invitation'):
            self.candidate_view('test', token='different-invitation')

    def test_refresh_rejects_expired_session(self):
        self.advance(3600)
        with self.assertRaisesRegex(PermissionError, 'session expired'):
            self.candidate_view('test', token='correct-invitation')


if __name__ == '__main__':
    unittest.main()
