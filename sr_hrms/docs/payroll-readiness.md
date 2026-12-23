# Monthly payroll readiness

Open Payroll → Payroll readiness or use /app/payroll-readiness. Payroll managers see the configured site company. The dashboard reads existing records and calculates estimates on unsaved salary slips. Changing a filter never closes attendance or saves payroll.

## Monthly review

1. Select the payroll month. The attendance cutoff is yesterday or the last date of the selected month, whichever comes first. A dash means coverage could not be evaluated. The current month is provisional. The salary engine uses the full monthly period, so future working days without attendance can lower the estimate.
2. Open Blocked. Select an employee to see all issues and missing scheduled dates. Review individual shifts, approved leave, partial days, holidays and effective schedule exceptions. A recorded absence is an attendance decision. An unrecorded working day is a gap.
3. Check Review separately. Verify last working dates, missing references, PF exemptions and zero contribution results with HR. Pending onboarding and employees entirely outside the employment window are excluded. Suspended employees require a status decision before inclusion. Use employee selection in the guide to run a separate eligible group.
4. Bank transfer checks validate account availability and basic format. Indian companies also require a correctly formatted IFSC. This does not verify bank ownership or account existence. The report omits raw account, UAN and ESIC identifiers. PF and ESIC use the site's salary assignments, profile flags, approved conditions, contribution history and payroll engine. HR must determine whether the policy and individual enrollment are appropriate.
5. After closing attendance, use the existing monthly payroll guide to review and generate draft slips. Compare the Reconciliation tab before submission and again before payment. It uses current configuration and attendance. Historical changes can produce differences. A matched slip can still have bank or employment blockers. Check employee coverage and entry totals as well as individual component amounts. The comparable total covers only rows with both values. Export CSV includes the filtered rows and sensitive compensation data. Share only with authorized payroll staff.

## Enforcement

The default is advisory. Under Company Workflow Settings, enable the master switch and Require payroll readiness checks. This activates blocking checks for the monthly guide and regular Payroll Entry calculation and generation. Submission and payment also check saved salary slips and totals. Warnings remain advisory. Standalone and external payroll systems are outside this control.

## Local verification

Run sr_hrms.tests.payroll.test_readiness in an isolated Frappe test site with SR HRMS installed. The browser test in tests/payroll/readiness_browser.cjs uses Playwright, PAYROLL_UAT_PASSWORD and optional PAYROLL_UAT_CHROMIUM and PAYROLL_UAT_DIR. It targets the loopback December 2026 demo fixture with five employees and three November slips. Use synthetic records only.
