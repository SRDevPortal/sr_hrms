import ast,sys,re,json
from pathlib import Path
from html import escape
from types import SimpleNamespace
from unittest.mock import patch
from bs4 import BeautifulSoup
root=Path(__file__).resolve().parents[1];source=root/'services/appointments.py';tree=ast.parse(source.read_text(encoding='utf-8'));nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('html','second_generation_html','redesigned')]
base=dict(layout_version=3,logo_data='',company_address='Office',accent_color='#123456',font_size=14,footer_text='Confidential',signatory_title='HR')
details=dict(template_snapshot=base,values=dict(employee_name='Demo Employee',issue_date='2026-12-11'),body='Test appointment',policies='',salary_breakup={'test':True})
ns=dict(data=lambda doc:details,cint=lambda v:int(v or 0),escape=escape,re=re)
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns)
doc=SimpleNamespace(company='Test Company',status='Draft',name='LETTER',employee='HR-EMP-TEST',get=lambda k:'HR-EMP-TEST')
mods={'sr_hrms.services.appointment_signatory':SimpleNamespace(company_cell=lambda *a:''),'sr_hrms.services.appointment_salary':SimpleNamespace(markup=lambda *a:'<h1>Salary breakup</h1><p>Salary details</p>'),'sr_hrms.services.letterheads':SimpleNamespace(decorate=lambda s,c:s)}
with patch.dict(sys.modules,mods):
 for hide,align in [(None,None),(1,'Center'),(0,'Right'),(0,'Left')]:
  base.update(hide_employee_code=hide,heading_alignment=align)
  markup=ns['html'](doc);soup=BeautifulSoup(markup,'html.parser');assert ('HR-EMP-TEST' not in markup)==bool(hide)
  assert all('text-align:'+(align or 'Left').lower() in h.get('style','') for h in soup.select('.sheet > h1'))
 print('4 actual renderer configurations passed: legacy, hide/center, show/right, show/left')
