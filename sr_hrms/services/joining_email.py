"""Email content for the candidate joining journey."""
from html import escape
from frappe.utils import format_date


def invitation(doc, url):
    from sr_hrms.services.company_branding import display_name
    company = escape(str(display_name(doc.company)))
    candidate = escape(str(doc.candidate_name))
    link = escape(url, quote=True)
    joining_date = escape(format_date(doc.joining_date, 'dd MMM yyyy'))
    expiry = escape(format_date(doc.expires_on, 'dd MMM yyyy'))
    return f'''
<div style="font-family:Arial,sans-serif;color:#243746;line-height:1.6;max-width:600px;margin:auto">
  <div style="border-bottom:3px solid #147d73;padding:20px 0">
    <strong style="color:#147d73">{company} | Employee Onboarding</strong>
    <h1 style="font-size:26px;margin:12px 0 0">Welcome! Let's get you ready to join.</h1>
  </div>
  <p>Dear {candidate},</p>
  <p>We look forward to welcoming you to {company}. Please complete your joining information
  and share the required documents through our secure onboarding portal.</p>
  <p><strong>Proposed joining date:</strong> {joining_date}</p>
  <ol>
    <li>Open the joining portal using the button below.</li>
    <li>Request a verification code and enter the code sent to this email address.</li>
    <li>Fill in your personal, emergency-contact and bank details, then upload the documents listed for you.</li>
    <li>Review your information and submit it to HR.</li>
  </ol>
  <p style="margin:28px 0"><a href="{link}" style="background:#147d73;color:#fff;padding:14px 24px;text-decoration:none;border-radius:6px;display:inline-block;font-weight:bold">Complete your joining details</a></p>
  <p>You can save your progress and return using this invitation. PDF, JPEG and PNG documents
  are supported. If a document is unavailable, explain this in the portal for HR to review.</p>
  <p><strong>Invitation expires:</strong> {expiry}. Please complete it before expiry.
  If the link expires or you need assistance, contact your HR representative.</p>
  <p>HR will review your submission and let you know if corrections are needed.
  Submitting this form does not activate an employee login.</p>
  <p style="font-size:13px;color:#526675">This link is personal to you. Do not forward it or share your verification code.
  If you were not expecting this invitation, contact HR before providing information.</p>
  <p>Regards,<br><strong>HR Team</strong><br>{company}</p>
</div>'''


def verification(code):
    return f'''<div style="font-family:Arial,sans-serif;line-height:1.6;color:#243746">
<h2>Verify your joining invitation</h2>
<p>Your joining verification code is {escape(str(code))}.</p>
<p>Enter this code in the joining portal. It expires in <strong>10 minutes</strong>
and can be used only once.</p>
<p>Do not share this code. If you did not request it, you can ignore this email.</p>
<p>Regards,<br>HR Team</p></div>'''
