# HRMS company workflows

## Rollout

The new options are off by default. This app uses one configured HRMS company per site. Install the reviewed code and migrate an isolated staging copy first. Verify the site's selected company, rebuild assets and restart the staging services. Keep the settings record absent or disabled on sites that should retain their current workflows. Do not enable any option on the strength of sample payroll amounts alone.

In Desk, search for **Company Workflow Settings** or open `/app/company-workflow-settings`. As an authorized company administrator, create one record for the site's configured company. Enable the master switch and only the features you need. Save and reload the relevant form.

## Joining

1. Open **Joining Checklist Template**. Use **Edit checklist** to set labels, applicability, due stage, mandatory status and waiver controls. Use **Mandatory details** when the field picker is enabled. The core identity and contact fields remain required by the joining contract. Email comes from the verified invitation.
2. Prepare a general template and a separate doctor template. For a mandatory degree, make the degree requirement non-waivable on the doctor template. Select the correct stage.
3. Enable checklist routing in **Company Workflow Settings**. Map a department, designation or both to an enabled checklist. A pair overrides designation alone, followed by department. Unmatched invitations use manual selection. Supply the dimensions used by the rules. Review the assigned checklist on the HR application before sending an invitation.
4. Enable individual signatures and add one row per document. Enter its title, version, approved plain text and explicit consent wording. Add the Joining Kit, NDA and Undertaking as separate rows when all three are required.
5. On a fresh invitation the candidate signs each document on the review step using the verified invitation session, the invited name and an individual checkbox. An unsigned document blocks submission, approval and conversion. HR can open the signing history in the application. The candidate and HR can download printable HTML copies. Open a copy in the browser and use Print to PDF if needed.

Each application retains its original document text. Changing the configuration affects future invitations. For replacement wording, revoke the obsolete invitation and issue a new one. Pausing signing also pauses outstanding signatures. Resolve pending invitations before disabling the feature. Typed consent is recorded with the application, signer, time, document version and SHA-256 digest. Certificate-based PDF signing is outside this workflow.

## Payroll and appointment letters

- **Payroll Rule** — Enable the ESIC editor and open a draft employee or employer ESIC rule. Use **ESIC base and rate** to choose monthly gross, annual CTC divided by 12, or Basic plus the actual Other allowance component abbreviation. Enter the rate and approved eligibility expression. Review the generated formula before activating a new version. Configure both sides. The cost-sharing mode is selected separately in Set Employee Salary.
- **Set Employee Salary** — Select the relevant approved structure and PF/ESIC cost-sharing method. Check the two PF rules, each cap, wage base and earnings component abbreviations. For the audited example, monthly gross is the input. The ₹31,000 employer-extra example has a higher total cost than the input.
- **Appointment Letters** — Enable assignment import in Company Workflow Settings. Use a template with salary structure enabled. Choose employee and date, then **Use salary structure → Check assignment → Import exact salary breakdown → Use these amounts**. Confirm the preview before saving. The effective assignment controls this calculation. Reimport after salary or rule changes. Manual entry remains available with a reason for replacing a calculated offer. Incomplete estimates require review.
- **Templates** — Configure the uploaded letterhead image, custom fields, code visibility, heading alignment, signatory image, signing section and left, center or right position. Check the PDF before approval. Placement follows the document layout.
- **Additional Salary** — Use distinct earning and deduction components for arrears, overtime days, overtime hours, incentives, advance incentive, advance salary and TDS. Use amount or quantity × rate as applicable. Test automatic OT and tax alongside adjustments to prevent double counting.

## Scheduling and leave

Use the existing Work Schedule, Attendance Policy, HR Policy Settings, Leave Policy and Holiday List forms. Check rotating weekly offs, approved festivals, overlap rules, shift-specific attendance thresholds and short leave boundaries. Assign eligible employees, then check membership, leave allocation, work schedule and salary effective dates together. Monthly leave settlement runs after the month closes. No provisional pre-close payment was introduced.

## Release checks

Compare disabled-site outputs before and after staged migration. Check assignment coverage, representative salary previews, draft payslips, employee access, printable letters and signatures. If a company has no matching settings, its original joining selection and salary entry paths must remain available. Revert feature switches if acceptance fails. Preserve all historical records and approved payroll.

No new email automation, live employee assignments or production rule changes are part of this code change.
