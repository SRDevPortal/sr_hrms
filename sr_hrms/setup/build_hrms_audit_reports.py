"""Build the dated audit deliverables from recorded execution evidence."""
import ast
import csv
import json
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'sr_hrms'
OUT = ROOT / 'docs/hrms_audit'
EVIDENCE = OUT / 'evidence'
OUT.mkdir(parents=True, exist_ok=True)
EVIDENCE.mkdir(exist_ok=True)
rows = []


def case(name, feature, status, evidence, bug=''):
    rows.append(dict(test_id=f'AUD-{len(rows)+1:03}', feature=feature, scenario=name,
                     status=status, evidence=evidence, bug_id=bug))


portable = json.loads((EVIDENCE / 'portable_after.json').read_text())
for item in portable['records']:
    name = item['test']
    feature = ('Payroll' if 'payroll_' in name or 'daily_rate' in name else
               'Comp-off' if any(s in name for s in ('expiry', 'calendar_months', 'special_date', 'double_pay')) else
               'Leave' if 'accrual' in name else 'Attendance' if 'Punches' in name else 'Employee adapters')
    case(name, feature, item['status'], 'evidence/portable_after.json')

local_path = EVIDENCE / 'local_run.json'
local = json.loads(local_path.read_text()) if local_path.exists() else {}
for filename in ('local_supplement.json', 'expiry_after.json'):
    supplement = EVIDENCE / filename
    if supplement.exists():
        supplemental = json.loads(supplement.read_text())
        records_by_test = {r['test']: r for r in local.get('records', [])}
        records_by_test.update({r['test']: r for r in supplemental.get('records', [])})
        local['records'] = list(records_by_test.values())
for item in local.get('records', []):
    canonical = item['test'].split(' (', 1)[-1].rstrip(')')
    rows[:] = [row for row in rows if row['scenario'] != canonical]
    feature = next((label for key, label in [('attendance','Attendance'), ('leave','Leave'),
                   ('payroll','Payroll'), ('people','Employee lifecycle'), ('access','Security')]
                   if f'.{key}.' in item['test']), 'Other')
    case(canonical, feature, item['status'], 'evidence/local_run.json; local_supplement.json; expiry_after.json (latest result wins)',
         'LOCAL-REGRESSION' if item['status'] == 'FAIL' else '')

for script in ('test_standard_routes.cjs', 'test_migration_routes.cjs'):
    run = subprocess.run(['node', str(APP / 'tests' / script)], capture_output=True, text=True)
    (EVIDENCE / (script + '.log')).write_text(run.stdout + run.stderr)
    case(script, 'Navigation', 'PASS' if run.returncode == 0 else 'FAIL', 'evidence/' + script + '.log')

inventory = dict(doctypes=[], pages=[], reports=[], workspaces=[], api_functions=[], python_files=0,
                 json_files=0, test_methods=0, errors=[])
for path in APP.rglob('*.py'):
    if '__pycache__' in path.parts:
        continue
    inventory['python_files'] += 1
    try:
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        inventory['test_methods'] += sum(isinstance(n, ast.FunctionDef) and n.name.startswith('test_') for n in ast.walk(tree))
        if path.parent.name == 'api':
            inventory['api_functions'].extend(str(path.relative_to(APP)) + ':' + n.name
                                             for n in tree.body if isinstance(n, ast.FunctionDef))
    except Exception as exc:
        inventory['errors'].append(f'{path.relative_to(APP)}: {exc}')
for path in APP.rglob('*.json'):
    inventory['json_files'] += 1
    try:
        doc = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(doc, dict):
            bucket = {'DocType':'doctypes', 'Page':'pages', 'Report':'reports', 'Workspace':'workspaces'}.get(doc.get('doctype'))
            if bucket and 'setup' not in path.parts:
                inventory[bucket].append(dict(name=doc.get('name'), path=str(path.relative_to(APP))))
    except Exception as exc:
        inventory['errors'].append(f'{path.relative_to(APP)}: {exc}')
(EVIDENCE / 'inventory.json').write_text(json.dumps(inventory, indent=2))
case('Parse all Python and JSON source files', 'Installation', 'FAIL' if inventory['errors'] else 'PASS', 'evidence/inventory.json')

bugs = [
 dict(id='HRMS-001', severity='Medium', feature='Comp-off', title='Whitespace in additional eligible dates loses entitlement',
      steps='Set special_dates to a valid YYYY-MM-DD surrounded by spaces; call eligible_off_day for that working date with holiday/off-day flags disabled.',
      expected='Date is eligible, matching policy validation and approval date parsing.', actual='False before fix; True after fix.',
      cause='Eligibility compared raw split lines while policy validation strips whitespace.', code='services/holiday_benefits.py:eligible_off_day',
      fix='Strip each nonempty configured date when matching.', status='Fixed', retest='PASS: test_special_date_whitespace_is_eligible; portable_before/after.json'),
 dict(id='HRMS-002', severity='High', feature='Payroll', title='Unused formula branches divide by zero',
      steps='Evaluate if(days > 0, gross / days, 0), days=0; also guarded and/or expressions.',
      expected='Return zero/false/true without evaluating the unused division.', actual='ValueError through payroll validation before fix; expected results after fix.',
      cause='All call arguments and boolean operands were evaluated eagerly.', code='services/payroll_rules.py:_eval_node',
      fix='Evaluate only selected if branch; use lazy boolean iteration. Preserve safe AST validation.', status='Fixed', retest='PASS: three conditional regression methods; formula_before.json and portable_after.json'),
 dict(id='HRMS-003', severity='High', feature='Installation', title='Fresh company setup embeds one business identity',
      steps='Inspect initialize_single_company with no configured company and an empty Company list.',
      expected='Business supplies its identity through existing setup screens.', actual='Fallback inserts Buopso / BUOPSO / India / INR.',
      cause='Deployment-specific bootstrap retained in general installer.', code='setup/single_company.py:initialize_single_company',
      fix='Use existing ERPNext company setup before binding the deployment; validate one company and show a clear incomplete-setup state.', status='Proposed; not changed', retest='FAIL: source inspection; fresh install NOT_RUN'),
 dict(id='HRMS-004', severity='High', feature='Comp-off', title='No day-based or unlimited comp-off validity setting',
      steps='Inspect HR Policy Settings validity fields and validation; attempt to express 30 days, 60 days, or no expiry.',
      expected='Requested 30/60-day, calendar-month and unlimited modes are representable.', actual='Only integer comp_off_months, constrained to 1..120.',
      cause='Calendar-month-only policy model.', code='sr_hrms/doctype/hr_policy_settings/hr_policy_settings.json and .py; services/hr_policy.py:comp_expiry',
      fix='Extend the existing policy with one expiry mode and duration; snapshot expiry on new credits; define unlimited sorting and expiry behavior. Requires migration/financial review.', status='Proposed; not changed', retest='FAIL: schema/validator inspection; UI mutation NOT_RUN'),
 dict(id='HRMS-005', severity='High', feature='Comp-off', title='Weekly-off, holiday and category benefits cannot differ',
      steps='Inspect benefit_for and policy fields; configure weekly-off pay plus public-holiday leave or category-specific benefit.',
      expected='Each requested eligible event/category resolves its configured benefit.', actual='One company-wide comp_off_benefit applies; attendance_status parameter is unused.',
      cause='Single benefit selector, no event/category resolution.', code='services/holiday_benefits.py:benefit_for; sr_hrms/doctype/hr_policy_settings/hr_policy_settings.json',
      fix='Versioned event/category rules in existing HR Policy Settings; explicit precedence and mutual exclusion; retain historical snapshots.', status='Proposed; not changed', retest='FAIL: source inspection; UI mutation NOT_RUN'),
 dict(id='HRMS-006', severity='Medium', feature='Payroll', title='Compensation multiplier is fixed at one additional daily wage',
      steps='Inspect extra_pay, HolidayWorkRequest.approve and native approve_extra_pay; look for administrator multiplier control.',
      expected='Configured total multiplier determines additional amount, with base-pay inclusion explicitly defined.', actual='Always adds one eligible daily wage; total 2x assumes base day already paid.',
      cause='No multiplier field in policy; fixed calculation.', code='services/holiday_benefits.py:extra_pay; services/native_work_benefit.py:approve_extra_pay; sr_hrms/doctype/holiday_work_request/holiday_work_request.py:approve',
      fix='Add effective-dated total multiplier to existing policy and freeze computed extra amount; review base-pay inclusion and partial-day semantics before implementation.', status='Proposed; not changed', retest='FAIL: source inspection; fixed 2x arithmetic PASS'),
 dict(id='HRMS-007', severity='Low', feature='Comp-off', title='Expiry audit text always claims three months',
      steps='Configure six months and inspect expire_comp_off_entries remarks generated for an expired credit.',
      expected='Audit message describes actual stored expiry without a false duration.', actual='Before: Unused comp-off expired after 3 months. After: message contains the stored validity date.',
      cause='Hardcoded explanatory text.', code='services/payroll.py:expire_comp_off_entries',
      fix='Use stored expiry date in new remarks; do not rewrite historical ledger entries.', status='Fixed', retest='PASS: real six-month credit expiry and duplicate-free scheduler replay; expiry_before.json and expiry_after.json'),
 dict(id='HRMS-008', severity='High', feature='Employee lifecycle', title='Single-company guard blocks same-company department transfers',
      steps='Inspect validate_document for Employee Transfer while hro_company is configured; every transfer calls reject_transfer before checking changed fields.',
      expected='A department-only transfer within the installation company is allowed through an approved workflow.', actual='All Employee Transfer inserts are rejected under the single-company guard.',
      cause='The guard treats the entire native Employee Transfer DocType as an inter-company transfer.', code='single_company.py:validate_document and reject_transfer; hooks.py Employee Transfer before_insert',
      fix='Separate same-company department/designation changes from forbidden company changes; review native controller history and authorization before enabling.', status='Proposed; not changed', retest='FAIL: source inspection; department-transfer UI NOT_RUN'),
]
for bug in bugs:
    case(bug['title'], bug['feature'], 'PASS' if bug['status'] == 'Fixed' else 'FAIL', bug['retest'], bug['id'])

pending = {
 'Installation': ['Fresh installation and migrations on a new site', 'Initial administrator and business setup UI'],
 'Employee lifecycle': ['Employee document private-download authorization over HTTP', 'Promotion and same-company department transfer', 'Rejoining after separation'],
 'Configuration UI': ['Create and modify each leave type via UI', 'Policy assignment to departments and employee categories via UI', 'Change future policy and verify historical slips and balances via UI'],
 'Comp-off': ['Concurrent approval transactions prevent duplicate pay/leave', 'Native compensatory-request path honors configured three-month expiry', 'Attendance correction after native additional-salary approval'],
 'Security': ['Employee denied another employee record over HTTP', 'Employee cannot write salary or leave balance through REST', 'Manager can approve only assigned requests over HTTP', 'HR and payroll roles enforce confidential historical access'],
 'Browser UX': ['HR administrator setup workflow screenshots', 'Payroll executive monthly workflow screenshots', 'Manager approval workflow screenshots', 'Employee self-service workflow screenshots', 'Frappe toolbar search with live boot fixture'],
 'Payroll': ['PF current effective rules against company/category applicability', 'ESIC current effective rules against employee eligibility', 'TDS tax-year/regime correctness against active company rules', 'Professional tax state and effective-date correctness'],
 'Other installed modules': ['Expense claim approval and reimbursement', 'Employee advance and recovery', 'Performance appraisal', 'Training if enabled'],
}
for feature, scenarios in pending.items():
    for scenario in scenarios:
        case(scenario, feature, 'NOT_RUN', 'Not covered by this executed transaction suite; see complete report limitations.')
case('Recruitment', 'Excluded', 'NOT_APPLICABLE', 'Explicitly excluded by user')
case('Multi-company workflows', 'Excluded', 'NOT_APPLICABLE', 'Explicitly excluded by user; cross-company tests filtered out')

counts = Counter(row['status'] for row in rows)
for status in ('PASS', 'FAIL', 'BLOCKED', 'NOT_RUN', 'NOT_APPLICABLE'):
    counts.setdefault(status, 0)
features = ['Employee profiles/onboarding', 'Employee documents', 'Employee login', 'Departments/designations/employment types',
            'Attendance/checkins', 'Device ingestion', 'Attendance corrections', 'Shifts/work schedules', 'Holidays/weekly offs',
            'Leave types and policies', 'Leave allocation/accrual', 'Leave approval/balances', 'Leave settlement/encashment',
            'Comp-off earnings/usage/expiry', 'Holiday extra pay', 'Salary structures/assignments', 'Payroll rules/tax declarations',
            'Payroll generation/reversal', 'Salary exports/payslips', 'Employee separation/settlement', 'Profile changes',
            'Notifications/people events', 'Reports/dashboards', 'Permissions/single-company setup']
coverage_patterns = {
    0: ('test_identifiers_are_encrypted', 'test_fifteen_employees'),
    3: ('test_fifteen_employees',), 4: ('test_one_attendance',), 5: ('test_device_sync_is_idempotent',),
    6: ('test_manual_attendance_table',), 7: ('test_five_day_schedule',),
    8: ('test_overnight_shift', 'test_friday_to_monday'), 9: ('test_carry_forward_and_policy_immutability',),
    10: ('test_monthly_credit_retry',), 11: ('test_approved_paid_leave',), 12: ('test_encashment_idempotency',),
    13: ('test_unused_expiry_is_counted',), 14: ('test_double_pay_flows',),
    15: ('test_configurable_rules_generate',), 16: ('test_arbitrary_rule_rate',),
    17: ('test_replacement_payroll',), 18: ('TestSalaryExport',),
    19: ('test_unpaid_salary_settlement',), 20: ('TestEmployeeProfileChangeRequest',),
    23: ('test_audit_employee_own_records', 'test_employee_cannot_approve_own_request'),
}
tested_features = [features[index] for index, patterns in coverage_patterns.items()
                   if any(any(pattern in row['scenario'] for pattern in patterns)
                          and row['status'] in ('PASS','FAIL') for row in rows)]
for index, row in enumerate(rows, 1):
    row['test_id'] = f'AUD-{index:03}'
with (OUT / 'HRMS_TEST_MATRIX.csv').open('w', newline='', encoding='utf-8') as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader(); writer.writerows(rows)


def write(name, text):
    (OUT / name).write_text(text.strip() + '\n', encoding='utf-8')


common = 'Audit date: 2026-10-16 (Asia/Calcutta). Scope: one company per scenario; recruitment and multi-company behavior excluded.\n'
write('HRMS_BUG_REPORT.md', '# HRMS bug report\n\n' + common + '\n\n' + '\n\n'.join(
    f"## {b['id']} — {b['title']}\n\n- Feature: {b['feature']}\n- Severity: {b['severity']}\n- Reproduction: {b['steps']}\n- Expected: {b['expected']}\n- Actual: {b['actual']}\n- Root cause: {b['cause']}\n- Affected code: `sr_hrms/{b['code']}`\n- Proposed fix: {b['fix']}\n- Implementation: {b['status']}\n- Retest: {b['retest']}"
    for b in bugs) + '\n\n## Database regression failures\n\n' +
    ('\n\n'.join(f"### LOCAL-{i:03}\n\nFeature: database regression. Severity: High pending triage. Reproduce: run `{r['test']}` through the local audit runner. Expected: test assertions pass. Actual/root cause evidence:\n\n```text\n{r.get('evidence','')}\n```\n\nAffected code: traceback above. Proposed fix: investigate the first failing application frame; distinguish fixture drift from product defect. Implementation: not changed. Retest: FAIL." for i,r in enumerate([r for r in local.get('records',[]) if r['status']=='FAIL'],1)) or 'No failures recorded in the completed local evidence file.'))

write('HRMS_COMPLETE_AUDIT_REPORT.md', f'''# HRMS complete audit report

{common}

## Readiness and evidence

Production readiness is not certified. This report distinguishes executed regressions from configuration gaps, unexecuted browser checks and fresh-install coverage. Existing migration_reports were inspected for context but were not counted as current passes.

The working tree already contained extensive native HRMS migration changes. They were preserved. Only the three narrow fixes in the changelog were made; no commits or pushes were performed. The existing .gitignore excludes /docs/: these report files exist locally but will not appear in an ordinary git add until deliberately included. That ignore rule was preserved.

The user authorized testing the existing local site. Site: sr-hro-test.local, WSL bench /home/frappe/sr-integrated-bench. It had 12 baseline employees. MariaDB on port 3308 and the bench Redis services were stopped and were started for testing. No workers or outbound notification scheduler were started. The current code was copied to /tmp/hrms-audit-20261016 for faster filesystem access after an interrupted Windows-mounted run; that interrupted run is not counted in totals.

The existing transaction runner suppresses commits, queued jobs and mail, rolls back each test, and restores process-local configuration. It temporarily enables test roles and isolates master labels inside rolled-back transactions. This verifies real MariaDB/controller workflows, but it does not prove production role defaults or asynchronous workers. Counts before and after are recorded in evidence/local_run.json and local_supplement.json. The supplemental role tests retain the single-company binding and exercise Employee/HR/Admin guards without foreign-company fixtures. Fresh installation was not executed: the user requested the existing local environment and it must not be reinstalled.

## Counts

- Feature areas discovered: {len(features)} (enumerated below; not individual fields).
- Feature areas with executed targeted regression coverage: {len(tested_features)}; this is partial coverage, not full acceptance of each area.
- Portable unittest cases: {portable['tests']}.
- Database cases recorded: {len(local.get('records', []))}.
- Unique Python test methods across both suites: {sum(row['scenario'].startswith('sr_hrms.tests.') for row in rows)} (five punch-generator methods run in both suites count once).
- Final matrix statuses: {dict(counts)}.
- Confirmed unique findings: {len(bugs)}; fixed: 3; remaining: {len(bugs)-3}, plus any separately listed database failures.
- Confirmed critical bugs: 0; high: 5 (1 fixed); medium: 2 (1 fixed); low: 1 (fixed).
- Matrix totals include test methods, two JavaScript suites, one source parser check and eight finding verification rows. Do not interpret them as unique user journeys or sum the pre-fix runs again.

## Architecture and inventory

Frappe application with ERPNext and HRMS dependencies. Python document controllers/services expose whitelisted methods, native Desk forms use JavaScript, and MariaDB stores native records with custom fields. EmployeeView/employee_gateway translate retired Employee HRO payloads to native Employee storage. native_transactions maps existing managed workflows to native Attendance, Leave, Payroll and Separation DocTypes; unmanaged records keep upstream controllers. This dual path is a material regression risk.

Inventory: {inventory['python_files']} Python files, {inventory['json_files']} JSON files, {len(inventory['doctypes'])} current custom DocType definitions, {len(inventory['pages'])} pages, {len(inventory['reports'])} reports, {len(inventory['workspaces'])} workspaces, {inventory['test_methods']} test methods found. Exact names and source paths: evidence/inventory.json. This is source discovery, not proof every installed module works.

{chr(10).join('- ' + feature for feature in features)}

Employee links connect organization masters, schedules, attendance, allocations and payroll assignments. Leave Applications post consumption ledgers and attendance; Holiday Work Requests post comp-off or extra pay; salary details reference approved compensation; Employee Separation links settlement salary slips. Permissions combine DocPerm, query filters, document hooks, role guards and the deployment company invariant. Hourly attendance plus daily accrual, settlement, comp-off expiry and notifications are registered in hooks.py; native allocation expiry is handed off to a custom daily-long selector.

## Phase coverage and limits

1. Repository inspection: architecture, controllers, schemas, APIs, forms, hooks and tests inventoried.
2. Fresh install: NOT_RUN; setup fallback hardcodes a business identity. Migration patches include local-only cutover guards; portability needs a dedicated new-site rehearsal.
3. Lifecycle: see database evidence, including the 15-person synthetic payroll test if recorded. Document HTTP access and rejoining remain untested.
4. Leave: calculation and database regressions in evidence; UI policy editing not exercised.
5. Comp-off: month arithmetic and fixed additional-wage formula executed; configurable day/unlimited expiry, category/event-specific benefit and multiplier gaps remain.
6. Attendance: selected single-company regression tests executed; see each result rather than assuming all scenarios passed.
7. Payroll: synthetic configured calculations exercised; legal applicability and effective dates not certified.
8. Other modules: expense, advances, appraisal and training need installation/role-specific checks; no absent optional module is called a defect.
9. Configuration: source/schema review; no unsupported controls invented or new policy model introduced.
10. UX: navigation scripts tested; no screenshot-based visual review or live browser workflow claim.
11. Security: formula validation and selected business permission checks only; full authenticated REST authorization remains NOT_RUN.
12–13. Fixes/regression: three reproduced defects fixed with retained evidence; real local database tests supplement portable tests.
14. All nine required report files generated.
15. Final status is partial acceptance, not a blanket no-regression guarantee.

## P0–P3 action plan

- P0: Resolve any current database failures and require a complete successful local regression plus backup/restore rehearsal before release. Do not certify payroll or deploy migration changes on this evidence alone.
- P1: Rehearse a fresh installation under an arbitrary site/company identity; remove deployment-specific setup assumptions safely. Agree expiry modes, per-event/category benefit precedence and total-pay multiplier semantics, then extend the existing effective-dated policy model. Verify statutory applicability against current authoritative rules and the business's approved configurations.
- P2: Run authenticated employee/manager/HR/payroll HTTP and browser scenarios, concurrent approvals, native-vs-managed parity and historical policy changes. Extend the passed scheduler retry tests to worker execution and concurrent requests.
- P3: Capture role-specific screenshots, simplify only measured pain points, and document routine setup/closing operations. Run optional installed modules after confirming their intended use.

Reproduce portable checks with the bench Python and setup/run_hrms_audit_portable.py <output.json>. Run database checks only on the explicitly authorized local site using setup/run_hrms_audit_local.py; it must never be used on production. Test filtering deliberately excludes cross-company fixtures and account-management suites.
''')

write('HRMS_LEAVE_POLICY_TEST_REPORT.md', f'''# Leave policy test report

{common}

Leave Types, Leave Policy/Detail, Leave Period, assignments, allocations, accrual and monthly settlement models exist. Published HR Policy Settings freeze leave rules and reject editing active policy versions. Benefit/leave/salary changes generally require a first-of-month effective date; current attendance automation has separate effective behavior. Source presence is not UI acceptance.

Executed portable checks: cumulative 8-day annual entitlement yields 0.67 after one month, 4 after six, 8 after twelve; no 8.04 rounding drift. Date and salary-basis checks are separately recorded. Real local leave test methods and outcomes are in HRMS_TEST_MATRIX.csv and evidence/local_run.json, including balance/approval/cancellation and scheduler cases where selected.

UI configuration of casual, sick, earned, compensatory, LWP, half-day, paid/unpaid types; employee category eligibility; department assignment; encashment and expiry configuration are NOT_RUN as browser journeys. Do not infer these passes from field existence. Native unmanaged and managed allocation paths need separate acceptance.

Remaining risks: day-based/unlimited comp-off expiry absent (HRMS-004), event/category differentiation absent (HRMS-005), and native-vs-managed ledger parity requires targeted integration coverage. Historical approved records must retain their policy snapshot after any future extension.
''')

write('HRMS_COMPOFF_TEST_REPORT.md', f'''# Comp-off test report

{common}

## Executed calculation evidence

Three calendar months: 2026-01-10 → 2026-04-10; 2026-01-31 → 2026-04-30; 2023-11-30 → 2024-02-29; 2026-11-30 → 2027-02-28. Six months with exclusive expiry: 2026-01-31 → 2026-07-30. PASS using installed Frappe date utilities and stubbed policy lookup, not a database scheduler simulation.

Monthly gross 31,000 in January gives 1,000 additional full-day pay or 500 half-day pay; February 28,000 gives 1,000. This is one ADDITIONAL daily wage. Total 2x only holds if the ordinary daily wage is already included. It is not additional 2x. The policy permits basic/fixed-divisor calculation, tested at 26,000 / 26 = 1,000.

Whitespace eligibility defect HRMS-001 was reproduced and fixed. Database comp-off scenarios, partial usage, expiry prevention, reservation reversal and replay outcomes are individually recorded in the matrix. Do not treat portable date arithmetic as proof of automatic expiry.

## Policy coverage

| Requested policy | Outcome |
|---|---|
| A: double pay | Fixed extra daily-wage arithmetic PASS; multiplier customization FAIL HRMS-006 |
| B: compensatory leave | Existing request/ledger flow; see individual database regression results |
| C: three calendar months | Date arithmetic PASS; scheduler acceptance depends on database result rows |
| D: 30/60 days, 3/6 months, unlimited | Months supported; days/unlimited FAIL HRMS-004 |
| E: separate weekly-off/holiday/category rules | FAIL HRMS-005: one company-wide selector |
| F: effective policy change/history | Immutable/versioned design exists; UI end-to-end NOT_RUN |

Two benefit paths exist: managed Holiday Work Request with custom ledger, and native_work_benefit with Additional Salary / Compensatory Leave Request. Cross-path duplication, cancellation and policy expiry parity need explicit acceptance. Existing locks and duplicate guards are not concurrency test evidence. Expiry remarks now use the stored expiry date; the six-month expiry/replay regression passed (HRMS-007).
''')

write('HRMS_PAYROLL_TEST_REPORT.md', f'''# Payroll test report

{common}

Payroll structures, assignments, profiles, effective-dated rules, parameters/slabs, additional salary, declarations, cycles, salary slips and separation settlement exist. Calculation expression validation restricts AST operations and declared variables. Tests reject attribute access, imports, comprehensions and unknown variables. Safe arithmetic and the new conditional/boolean regressions PASS. HRMS-002 fixed eager evaluation of unused branches.

The 15-person test PASSED with Full Time, Part Time and Contract cohorts across Engineering, Finance and Operations in one synthetic company, a monthly salary of 100,000, configured PF deduction of 1,800 and synthetic TDS values of 0/500/1,000. Expected full-month net values are 98,200/97,700/97,200, independently asserted per employee. These values are test configurations, not legal recommendations. Evidence: local_supplement.json; all fixture rows rolled back.

Existing selected database regressions cover salary generation, attendance proration, monthly boundaries, configured deduction behavior, payroll reversal and settlements. Detailed PASS/FAIL is in the matrix. Statutory correctness remains NOT_RUN: jurisdiction, category, current wage ceilings, tax year/regime and effective dates must match the actual business's approved settings.

Authoritative discovery on 2026-10-16: the [EPFO employer portal](https://unifiedportal-emp.epfindia.gov.in/epfo/?accesscheck=%2Femployer_home.php) advertises wage-ceiling revision FAQs, so old fixed ceilings must not be certified without the effective notification. The [Income Tax Department TDS compliance FAQ](https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/%20tds%20compliance-faq) distinguishes tax-year 2026–27 computation from prior-year salary TDS. [ESIC's published benefits information](https://www.esic.gov.in/attachments/publicationfile/7d5c1e6435befca342a31d9e36d40e27.pdf) is a starting source for contribution review. Search results are not sufficient to certify current applicability, and no statutory rates were changed.

Unverified: real employee statutory eligibility, professional-tax state, all off-cycle and retroactive scenarios, concurrent payroll generation and external bank/payment integration. No historical payroll transactions were altered by the fixes.
''')

write('HRMS_CONFIGURATION_AUDIT.md', f'''# Configuration audit

{common}

| Area | Existing configuration | Limitation / next validation |
|---|---|---|
| Company | Native Company and single deployment binding | Empty-site bootstrap inserts Buopso; HRMS-003 |
| Leave | Leave Type, Policy details, assignments, periods | Browser edit/assignment acceptance pending |
| Accrual/carry/encashment | Policy rules and effective snapshots | Verify configured category/department eligibility through UI |
| Comp-off expiry | 1–120 calendar months, inclusive/exclusive expiry | No 30/60-day or unlimited mode; HRMS-004 |
| Compensation | One benefit selector and daily wage basis/divisor | No event/category split; no configurable multiplier; HRMS-005/006 |
| Attendance | Thresholds, schedules, shifts, holiday calendars | UI changes and historical impact need browser acceptance |
| Approvals | Employee/HR request, HR approval, automatic approval | Current automation can affect past open attendance; validate intended behavior |
| Payroll | Components, rules, parameters/slabs, profiles | Effective statutory rule content is business-specific and unverified |
| Notifications | HR Email Settings and scheduled services | No outbound mail sent; real delivery not tested |

Reuse HR Policy Settings for future expiry/multiplier/event/category extensions. Do not create a competing settings screen. Freeze benefit decisions and expiry dates at approval; avoid recalculating earned credits or posted payroll from current policy. Proposed model changes require business semantics and migration review under the user's high-risk-change restriction.

Published policy immutability and activation guards are useful existing controls. The existing setup needs a clean installation rehearsal before adding a wizard: native ERPNext setup may already provide the required business profile experience.
''')

write('HRMS_UI_UX_IMPROVEMENTS.md', f'''# UI/UX validation and improvements

{common}

No screenshot-based UX audit was executed. Live HR, payroll, manager and employee browser journeys remain NOT_RUN. No visual quality or accessibility pass is claimed.

Executed: standard route mapping JavaScript suite (six cases) and migration-route/custom-UI scope suite. Existing forms provide pending-onboarding guidance, automatic login linking, policy activation confirmation and links to attendance/leave settings. These are source observations only.

No visual redesign or new wizard was introduced. Functional improvements: additional eligible dates now tolerate surrounding spaces, guarded payroll formulas behave as written, and expiry audit remarks display the stored validity date (HRMS-007).

Prioritized next review: explain total versus additional pay beside policy choice; expose supported expiry units clearly; show configured company readiness; verify leave expiry/balance labels; capture role-specific workflows and measure duplicate entry/clicks before changing controls. Preserve approval and confidentiality checks.

The toolbar-search test requires the installed Frappe source directory and a boot fixture; invoking it without arguments failed at setup, so it is NOT_RUN rather than a product defect or a pass.
''')

write('HRMS_FIX_CHANGELOG.md', f'''# Fix changelog

{common}

1. HRMS-001: services/holiday_benefits.py strips whitespace in additional eligible date lines. Matches existing policy validation and approval semantics. Risk: low; no schema/history changes.
2. HRMS-002: services/payroll_rules.py lazily evaluates if() branches and boolean guards. Fixes zero-day formulas without changing statutory assumptions or persisted payroll. Risk: low to moderate; payroll expression behavior changes only for previously eagerly evaluated unused branches. Safe AST validation remains in place.
3. HRMS-007: services/payroll.py records the stored expiry date in newly created expiry audit entries instead of claiming every credit has three-month validity. No historical entry was rewritten. A real database regression verified six-month expiry and retry idempotency before and after the fix.

Regression tests: tests/test_hrms_audit_policy.py and tests/leave/test_audit_expiry.py. Portable runner: setup/run_hrms_audit_portable.py. Local transaction runner: setup/run_hrms_audit_local.py. Fifteen-employee acceptance: tests/payroll/test_audit_fifteen_employees.py. Role tests: tests/access/test_audit_single_company.py. Reports: setup/build_hrms_audit_reports.py.

Before/after evidence: portable_before.json reproduces HRMS-001; formula_before.json reproduces HRMS-002; portable_after.json records final passes. Initial harness issues (date string versus date object, missing system rounding settings) were corrected before the retained reproduction run; they were not classified as application bugs.

The first local run on the Windows mount was interrupted because repeated schema traversal was slow. It rolled back in finally. The full run uses an identical native-filesystem snapshot; see local_run.json for final results and baseline count verification. No commit, push, production migration or historical financial rewrite was performed.
''')

summary = dict(feature_areas_discovered=len(features), feature_areas_tested=len(tested_features), matrix_counts=dict(counts), portable_tests=portable['tests'],
               database_tests=len(local.get('records', [])), bugs_fixed=3, findings_remaining=len(bugs)-3,
               source_counts={k: inventory[k] for k in ('python_files','json_files','test_methods')})
(EVIDENCE / 'summary.json').write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
