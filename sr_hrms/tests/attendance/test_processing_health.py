import unittest
from unittest.mock import patch, Mock
import frappe
from sr_hrms.services.attendance.period_processing import processing_health

class TestProcessingHealth(unittest.TestCase):
    def health(self,status,workers):
        doc=frappe._dict(status='Processing',processing_job='test-job')
        with patch('sr_hrms.services.attendance.period_processing.get_job_status',return_value=status), patch('frappe.utils.background_jobs.get_queue'), patch('frappe.utils.background_jobs.get_workers',return_value=workers), patch('frappe.enqueue') as enqueue:
            result=processing_health(doc)
            enqueue.assert_not_called()
            return result
    def test_missing_and_stopped_jobs_are_retryable(self):
        for value in [None,'failed','stopped','canceled','finished']:
            r=self.health(value,[]);self.assertEqual(r['state'],'Interrupted');self.assertTrue(r['retryable'])
    def test_queued_without_worker_is_waiting_not_running(self):
        r=self.health('queued',[]);self.assertEqual(r['state'],'Waiting for worker');self.assertFalse(r['retryable'])
    def test_busy_worker_is_queued_and_duplicate_retry_disabled(self):
        worker=Mock();worker.get_state.return_value='busy'
        r=self.health('queued',[worker]);self.assertEqual(r['state'],'Queued');self.assertFalse(r['retryable'])
    def test_started_is_running(self):
        r=self.health('started',[]);self.assertEqual(r['state'],'Running');self.assertFalse(r['retryable'])
    def test_queue_failure_does_not_allow_blind_restart(self):
        with patch('sr_hrms.services.attendance.period_processing.get_job_status',side_effect=ConnectionError):
            r=processing_health(frappe._dict(status='Processing',processing_job='x'))
        self.assertEqual(r['state'],'Queue unavailable');self.assertFalse(r['retryable'])
    def test_closed_has_no_queue_lookup(self):
        with patch('sr_hrms.services.attendance.period_processing.get_job_status') as lookup:
            r=processing_health(frappe._dict(status='Closed',processing_state='Completed'))
        lookup.assert_not_called();self.assertEqual(r['state'],'Completed')
