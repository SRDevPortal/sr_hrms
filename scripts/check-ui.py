"""Audit a test site using Playwright; never save or submit business forms."""
import json,os,re
from pathlib import Path
from playwright.sync_api import sync_playwright
import argparse
parser=argparse.ArgumentParser(description='HRMS UI smoke audit; creates unsaved forms only. Requires Playwright Chromium.')
parser.add_argument('--base-url',required=True)
parser.add_argument('--username',default='Administrator')
parser.add_argument('--salary-slip',help='Optional existing test salary slip to inspect')
parser.add_argument('--output',default='build/ui-audit')
parser.add_argument('--skip-realtime',action='store_true',help='For test benches without Socket.IO; record realtime as untested.')
args=parser.parse_args()
base=args.base_url.rstrip('/')
password=os.environ['HRMS_UI_PASSWORD']
artifacts=Path(args.output);artifacts.mkdir(parents=True,exist_ok=True)
report={'pages':[],'forms':[],'browser_errors':[],'http_errors':[],'realtime_checked':not args.skip_realtime}
with sync_playwright() as p:
 browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
 context=browser.new_context(viewport={'width':1440,'height':1000})
 response=context.request.post(base+'/api/method/login',form={'usr':args.username,'pwd':password})
 assert response.ok, response.status
 page=context.new_page()
 page.on('pageerror',lambda err:report['browser_errors'].append({'url':page.url,'stack':err.stack}))
 page.on('response',lambda r:report['http_errors'].append({'url':r.url,'status':r.status}) if r.status>=400 and not (args.skip_realtime and '/socket.io/' in r.url) else None)
 def inspect(label,kind='pages'):
  page.wait_for_function('window.frappe && frappe.app && (frappe.get_route() || []).length > 0 && !frappe.request.ajax_count',timeout=60000)
  page.wait_for_timeout(1500)
  dialogs=page.locator('.modal:visible').all_text_contents()
  failures=[x for x in dialogs if re.search('not found|not permitted|permission|exception|error|traceback',x,re.I)]
  row={'route':label,'url':page.url,'dialogs':failures,'heading':page.locator('h1:visible,h2:visible,h3:visible').all_text_contents()[:6],'horizontal_overflow':page.evaluate('document.documentElement.scrollWidth > innerWidth+2')}
  report[kind].append(row)
  print(json.dumps(row),flush=True)
  page.screenshot(path=str(artifacts/(label.strip('/').replace('/','_').replace('?','_')+'.png')),full_page=False)
  (artifacts/'report.json').write_text(json.dumps(report,indent=2))
 page.goto(base+'/app/hrms',wait_until='domcontentloaded');page.wait_for_selector('.bp-sidebar',timeout=60000)
 inspect('hrms')
 company=page.evaluate('frappe.boot.hro_company')
 page.get_by_role('link',name='Manage employees',exact=True).click();page.wait_for_timeout(2200);inspect('dashboard-employees')
 for route in ['employee-hro?full_name=%5B%22like%22%2C%22%25test%25%22%5D','employee','people-operations-hro','todays-attendance-hro','attendance','attendance-regularization','absence-hro','leave-application','leave-allocation','holiday-calendar-hro','payroll-operations-hro','payroll-entry','salary-slip','hr-reports-hro','hr-setup-hro','manage-users-hro','company/'+company,'home'] + (['salary-slip/'+args.salary_slip] if args.salary_slip else []):
  try:
   page.goto(base+'/app/'+route,wait_until='domcontentloaded',timeout=60000);page.wait_for_timeout(1700);inspect(route)
  except Exception as e:report['pages'].append({'route':route,'failure':str(e)});print('FAIL',route,str(e),flush=True)
 for dt in ['Employee','Attendance Request','Attendance Regularization','Leave Application','Salary Structure Assignment','Payroll Entry']:
  try:
   page.goto(base+'/app/hrms',wait_until='domcontentloaded');page.wait_for_function('window.frappe && frappe.boot && frappe.boot.user')
   page.evaluate('(dt)=>frappe.new_doc(dt)',dt);page.wait_for_timeout(2000);inspect('new-'+dt.replace(' ','-'),'forms')
  except Exception as e:report['forms'].append({'doctype':dt,'failure':str(e)})
 page.set_viewport_size({'width':390,'height':844});page.goto(base+'/app/hrms',wait_until='domcontentloaded');page.wait_for_selector('.bp-menu-toggle',state='visible',timeout=30000);inspect('mobile-hrms')
 page.get_by_role('button',name='Open navigation',exact=True).click();inspect('mobile-navigation')
 page.keyboard.press('Escape');report['mobile_menu_closed']=page.locator('body').evaluate("el=>!el.classList.contains('bp-nav-open')")
 (artifacts/'report.json').write_text(json.dumps(report,indent=2))
 browser.close()
print('Report:',artifacts/'report.json',flush=True)
failures=[r for r in report['pages']+report['forms'] if r.get('failure') or r.get('dialogs') or r.get('horizontal_overflow')]
raise SystemExit(bool(failures or report['browser_errors'] or report['http_errors'] or not report.get('mobile_menu_closed')))
