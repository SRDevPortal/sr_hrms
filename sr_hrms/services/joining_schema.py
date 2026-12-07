"""Stable joining requirement codes and candidate field contract."""

FIELDS = {
    'middle_name': 'Middle name', 'preferred_name': 'Preferred name',
    'pan_number': 'PAN number', 'aadhaar_number': 'Aadhaar number',
    'uan': 'UAN (if applicable)', 'pf_member_id': 'PF member ID (if applicable)', 'esic_ip_number': 'ESIC IP number (if applicable)',
    'marital_status': 'Marital status', 'blood_group': 'Blood group', 'nationality': 'Nationality',
    'education_rows': 'Education qualifications', 'experience_rows': 'Previous employment',
    'first_name': 'First name', 'last_name': 'Last name', 'date_of_birth': 'Date of birth',
    'gender': 'Gender', 'mobile_no': 'Mobile number', 'alternate_mobile_no': 'Alternate mobile number', 'address': 'Address',
    'city': 'City', 'state': 'State', 'pin_code': 'PIN code',
    'emergency_name': 'Emergency contact name', 'emergency_relationship': 'Emergency relationship',
    'emergency_phone': 'Emergency contact phone', 'relative_name': 'Blood relative name',
    'relative_phone': 'Blood relative phone', 'relative_aadhaar': 'Blood relative Aadhaar ID',
    'bank_holder': 'Account holder', 'bank_name': 'Bank name', 'bank_account_number': 'Account number',
    'ifsc_code': 'IFSC', 'education': 'Education details', 'previous_employment': 'Previous employment details',
    'notes': 'Candidate notes',
}
REQUIRED = ('first_name', 'date_of_birth', 'gender', 'mobile_no', 'address',
            'emergency_name', 'emergency_relationship', 'emergency_phone',
            'pan_number', 'aadhaar_number')


def starter_requirements():
    rows = [
        ('academic_10', '10th academic testimonial', 'All', 1, 'Approval'),
        ('academic_12', '12th academic testimonial (if applicable)', 'All', 0, 'Approval'),
        ('academic_degree', 'Graduation testimonial (if applicable)', 'All', 0, 'Approval'),
        ('technical', 'Technical certificates (if any)', 'All', 0, 'Approval'),
        ('photo', 'One passport-size colour photograph', 'All', 1, 'Approval'),
        ('pan', 'PAN card photocopy', 'All', 1, 'Approval'),
        ('aadhaar', 'Aadhaar card photocopy', 'All', 1, 'Approval'),
        ('experience', 'Previous employer experience certificate', 'Experienced', 1, 'Approval'),
        ('relative', 'Blood relative Aadhaar ID and contact details', 'All', 1, 'Approval'),
        ('relative_aadhaar_front', 'Family member Aadhaar card - front', 'All', 1, 'Approval'),
        ('relative_aadhaar_back', 'Family member Aadhaar card - back', 'All', 1, 'Approval'),
        ('bank', 'Cancelled cheque OR complete bank account details', 'All', 1, 'Approval'),
    ]
    for kind, label in [('salary', 'Salary slip'), ('statement', 'Bank statement')]:
        for month in range(1, 4):
            rows.append((f'{kind}_{month}', f'{label} - previous month {month}', 'Experienced', 1, 'Approval'))
    return [dict(code=c, label=l, applies=a, required=r, stage=s,
                 waivable=int(c != 'aadhaar')) for c, l, a, r, s in rows]




def checklist_snapshot(rows, category):
    """Use the selected template; only experience controls applicability."""
    result = []
    for source in rows:
        row = dict(source)
        scope = row['applies']
        if row['code'] == 'physical_photos':
            continue
        excluded = scope == 'Experienced' and category == 'Fresher'
        row.update(status='Not Applicable' if excluded else 'Missing',
                   reason='Fresher checklist' if excluded else '', versions=[])
        result.append(row)
    return result
