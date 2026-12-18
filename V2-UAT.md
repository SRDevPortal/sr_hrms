# V2 local acceptance guide

## Mark attendance for a date range

Open Mark Attendance and choose Date range to open the separate Multi-day attendance page at `/app/attendance-range`.

**Monthly view** opens first. Choose a month, search by name or code, or filter by department. The first column stays visible while scrolling through the dates. Select a recorded status for its details. P and A count recorded Present and Absent days. A plus sign means no attendance record exists. A dash means the date is unavailable. The server checks shifts, holidays, leave, punches and payroll locks during review.

Select individual plus signs for any combination of dates and employees. Select a date header to toggle all open cells for that date on the visible page, or check a row for all its open dates. The register shows 20 employees per page. Filters preserve selections and show a warning about hidden selections. Changing months or modes clears selections. Choose a status and enter a reason, then preview. Edit individual days in review and refresh the preview before saving. Return to the month to verify recorded statuses.

**Date range** retains the original consecutive-day workflow. Select up to 31 calendar days, filter by department or employee, then select the people to include. Select filtered employees affects only visible results. Set the status and times. For paid lunch use zero unpaid minutes. Review breaks for employees with different arrangements. Use Next day for overnight shifts. Provide the reason for the change.

Preview the rows. Change or exclude individual entries and preview again before confirming. Review tickets expire after 15 minutes. The server rechecks attendance, shifts, permissions and locks before saving. One employee is saved per browser request. If a later request fails, earlier employees may already be saved. Preview again to identify outstanding days.

In Attendance History, select the relevant dates and enter the 12-character batch ID from the save result. History permissions still apply. Existing entries require the correction workflow.

## Appointment salary annexure

An admin can select an active salary structure under Appointment Letters → Templates & settings → Default automatic salary structure. Existing templates stay manual until enabled. Use an approved appointment template. Automatic calculation requires HR and payroll management access.

For a structure based on full CTC, enable **Split CTC before calculating PF and ESIC** on the template. With the option off, the structure divides the gross remaining after employer contributions.

1. Open **Create letter** and check the template preview before selecting an employee. Select the employee and joining date. Choose **Enter manually** for free entry with an optional breakup page, or **Use salary structure** for calculation. Check assignment if an existing salary record may apply.
2. Enter the agreed monthly or annual CTC. Confirm PF and ESIC coverage. Check eligibility conditions and the separate employee and employer amounts.
3. Choose **Calculate & preview**. Verify the Salary tab opens with the proposed breakup. Switch to Letter and back. Check the full preview on a narrow screen. Close the preview and choose **Use these amounts**. Confirm replacement to update the draft, including the salary wording. The estimate excludes TDS. Review the PDF before approval.
4. To edit calculated rows, select **Enter manually**, confirm and record the reason. Manual letters remain subject to HR review. The automatic PF check applies only to calculated annexures.
5. Recalculate if the effective rules, salary inputs, employee, date or assignment change. Issued documents retain their stored terms.

For the Bharat fixture, configure both approved PF rules at 12% of Basic plus Other Allowance with a maximum monthly contribution of INR 3,000 each. An INR automatic offer checks each payroll cap independently. The site setting `hro_offer_pf_limit_per_share` defaults to 3000 and can only reduce this ceiling. A conflicting payroll calculation blocks automatic acceptance. Payroll assignments and live rules are never edited by the letter workflow.

With the split option enabled, enter INR 27,000 monthly or INR 324,000 annually. Expect Basic 13,500, HRA 6,750 and Other 6,750. Each PF share is 2,430 on 20,250. With zero ESIC, gross after employer PF is 24,570 and indicative take-home is 22,140. Choose **Save draft**, reopen the draft and compare the PDF against these figures.

Use 50% Basic, 25% HRA and the remaining allocation for Other Allowance to balance fractional paise. Separate percentage calculations can introduce one-paise differences. An unreconciled CTC requires review. The ESIC condition comes from the effective company payroll rules. The local boundary fixture uses monthly CTC below INR 28,000 and eligible wages up to INR 21,000. Verify the company's actual eligibility and coverage continuation rules before enabling the template.

## Custom fields and signature layout

After installing this version, migrate each target Frappe site to add the hidden letter_options column on Appointment Letter Template. Existing templates use the original signature layout until edited.

1. In Appointment Letters → Templates & settings, select an editable template. In Template fields choose **Add field**. Add a required Number called Grace period, and a Dropdown called Weekly off with one choice per line. Move Weekly off above Grace period. Check the default and Hide field controls. Auto-fill supports the displayed employee data for Text and the joining date for Date. Currency fields display the specified currency code, with INR as the default.
2. Copy a placeholder to insert its value at a specific point in the wording or policies. Filled fields without placeholders appear together after the main letter text. Removing a field also requires deleting its placeholders. Marking it hidden omits the value, while surrounding wording stays in place.
3. In Approval & delivery, set **Company signature position** to Left, Center or Right. Center puts the employee acknowledgement below the company signature. **Signing section** can preserve the default, use the letter, or place both signatures in the last section, including any salary annexure. The uploaded image does not replace electronic consent.
4. Save the template. Create a letter, select an employee, and check the values under Terms. Leave the required field empty and check that the saved draft cannot be submitted. Fill the field, check the preview, save, reopen and compare the PDF. Changing a template requires older drafts to be reviewed and saved again before submission. Issued letters use their saved template snapshots.

## Repeating the tests

Run `bench --site <isolated-site> run-tests --app sr_hrms --module sr_hrms.tests.test_v2_workflows` on a disposable, migrated site with testing enabled. Use a root department group, configured company, muted outbound email and a paused scheduler. The suite uses synthetic records. It checks both the attendance and salary workflows.

The Playwright check writes records. Run it only with a disposable local Frappe site on loopback port 18442, serving this checkout and its assets. Use a synthetic employee for the letter and a second employee with three consecutive working dates free of punches or attendance. Set the site's first appointment template to the approved synthetic structure, with no additional mandatory placeholders. The expected sample is INR 22,450 monthly CTC with both PF and ESIC enabled.

Install Playwright with Chromium in the test environment. Set `V2_QA_FIXTURE` to a private JSON file outside the repository containing `employee`, `employee2`, `day` (last ISO date), `opt.structure` (nested structure ID), and `secret` (temporary local Administrator password). Optionally set `V2_QA_CHROMIUM` to the local Chromium executable. Run `node sr_hrms/tests/v2_browser_uat.cjs` from the repository root. Remove the temporary fixture and site after testing.
