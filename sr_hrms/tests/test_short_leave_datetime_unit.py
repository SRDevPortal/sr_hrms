import ast, unittest, types
from datetime import datetime
from pathlib import Path
class IntervalValidation(unittest.TestCase):
 def setUp(self):
  def fail(message):raise ValueError(message)
  tree=ast.parse((Path(__file__).resolve().parents[1]/'services/short_leave.py').read_text())
  ns={'datetime':datetime,'frappe':types.SimpleNamespace(throw=fail)}
  exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='validated_absence_time'],type_ignores=[]),'short_leave','exec'),ns)
  self.check=ns['validated_absence_time']
 def test_full_datetime_roundtrip(self):
  for value in ('2026-11-06 17:00:00','2026-11-06T17:00:00',datetime(2026,11,6,17)):
   self.assertEqual(self.check(value,'from_time'),datetime(2026,11,6,17))
 def test_malformed_draft_is_rejected_with_field_label(self):
  for value in ('17:00:00','2017-00-00 00:00:00','2026-02-30 17:00:00',None,'',123):
   with self.assertRaisesRegex(ValueError,'Absence Starts'):self.check(value,'from_time')
 def test_timezone_input_is_rejected_in_site_local_field(self):
  with self.assertRaisesRegex(ValueError,'Absence Ends'):self.check('2026-11-06T17:00:00+05:30','to_time')
if __name__=='__main__':unittest.main()
