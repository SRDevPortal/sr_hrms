"""Approved candidate data mapped to one native Employee identity."""
import frappe
from sr_hrms.services import employee_repository as employees

SCALARS = {key:key for key in ('first_name','middle_name','last_name','preferred_name',
    'father_name','mother_name',
    'date_of_birth','gender','mobile_no','alternate_mobile_no','pan_number','aadhaar_number','marital_status','blood_group','nationality','uan','pf_member_id','esic_ip_number','personal_email')}
SCALARS.update(bank_holder='account_holder_name',bank_name='bank_name',
    bank_account_number='bank_account_number',ifsc_code='ifsc')
TABLES = {'education_rows': ('education', ('qualification','institution','specialization','from_year','to_year','score')),
    'experience_rows': ('previous_experience', ('employer','designation','from_date','to_date','reason_for_leaving'))}


def values(data):
    result={target:data[source] for source,target in SCALARS.items() if data.get(source)}
    for source,(target,_) in TABLES.items():
        if data.get(source):
            result[target]=[dict(row) for row in data[source]]
            if source=='education_rows':
                for row in result[target]:
                    for key in ('from_year','to_year'):
                        if row.get(key): row[key]=int(row[key])
    if data.get('address') and data.get('city') and data.get('state'):
        result['addresses']=[dict(address_type='Current',is_primary=1,address_line_1=data['address'],
            city=data['city'],state=data['state'],country='India',pin_code=data.get('pin_code'))]
    if all(data.get(k) for k in ('permanent_address','permanent_city','permanent_state')):
        result.setdefault('addresses', []).append(dict(address_type='Permanent', is_primary=0,
            address_line_1=data['permanent_address'], city=data['permanent_city'],
            state=data['permanent_state'], country='India', pin_code=data.get('permanent_pin_code')))
    if data.get('emergency_name'):
        result['emergency_contacts']=[dict(contact_name=data['emergency_name'],
            relationship=data.get('emergency_relationship'),mobile_number=data.get('emergency_phone'),is_primary=1)]
    return result


def current_value(employee, key):
    field=employees.fieldname(key)
    if employee.native.meta.get_field(field).fieldtype=='Password':
        return employee.get_password(key, raise_exception=False) or ''
    return employee.get(key)


def display(key, value):
    if isinstance(value,list):
        keys=('qualification','institution','specialization','from_year','to_year','score','employer','designation','from_date','to_date','reason_for_leaving','address_line_1','city','state','pin_code','contact_name','relationship','mobile_number')
        return '; '.join(', '.join(str(row.get(k)) for k in keys if row.get(k)) for row in value)
    value=str(value or '')
    if key in ('pan_number','aadhaar_number','bank_account_number','uan','pf_member_id','esic_ip_number'):
        return '•'*max(0,len(value)-4)+value[-4:]
    return value


def comparison(employee, data):
    rows=[]
    for key,value in values(data).items():
        current=current_value(employee,key)
        if current and str(current)!=str(value):
            rows.append(dict(field=key,label=employee.native.meta.get_field(employees.fieldname(key)).label,
                current=display(key,current),candidate=display(key,value)))
    return rows


def apply(employee, data, overwrite_fields=None, modified=None):
    incoming=values(data)
    overwrite=frappe.parse_json(overwrite_fields or '[]')
    if not isinstance(overwrite,list) or any(not isinstance(key,str) or key not in incoming for key in overwrite):
        frappe.throw('Choose valid candidate fields to update.')
    if overwrite and (not modified or str(employee.modified)!=str(modified)):
        frappe.throw('Employee changed. Review the comparison again before replacing details.')
    changed=[]
    for key,value in incoming.items():
        current=current_value(employee,key)
        if not current or key in overwrite:
            employee.set(key,value);changed.append(key)
    if changed:
        employee.save(ignore_permissions=True)
        employee.add_comment('Info','Approved joining details applied: '+', '.join(changed))
