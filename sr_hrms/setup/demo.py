from __future__ import annotations

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate, now_datetime, today
from frappe.utils.file_manager import save_file

from sr_hrms.services.transfer import execute_transfer

DEMO_PASSWORD = "Demo@123"
DEMO_REQUEST_PREFIX = "SR HRMS demo request:"
DEMO_TRANSFER_REASON = "SR HRMS demo transfer between group companies"


def seed_demo_data():
    """Create a coherent, idempotent data set for the SR HRMS demo site."""
    companies = _create_companies()
    masters = _create_masters(companies)
    users = _create_users(companies)
    employees = _create_employees(companies, masters, users)
    _add_private_documents(employees)
    transfer = _create_completed_transfer(companies, masters, employees)
    requests = _create_profile_requests(employees)
    attendance = _create_attendance_demo(companies, employees)
    leave = _create_leave_demo(companies, employees)
    payroll = _create_payroll_demo(companies, employees)

    frappe.db.commit()
    return {
        "companies": companies,
        "employees": {key: employee.name for key, employee in employees.items()},
        "completed_transfer": transfer,
        "profile_requests": requests,
        "attendance": attendance,
        "leave": leave,
        "payroll": payroll,
        "counts": _demo_counts(),
    }


def _create_companies():
    acme = _ensure_doc(
        "Company HRO",
        {"name": "Acme Digital Services India Pvt Ltd"},
        {
            "company_name": "Acme Digital Services India Pvt Ltd",
            "legal_name": "Acme Digital Services India Private Limited",
            "abbreviation": "ACME",
            "country": "India",
            "default_currency": "INR",
            "email": "people@acme-demo.example.com",
            "phone": "+91 22 4000 1000",
            "website": "https://acme-demo.example.com",
            "address_line_1": "12 Business Park, Andheri East",
            "city": "Mumbai",
            "district": "Mumbai Suburban",
            "state": "Maharashtra",
            "pin_code": "400093",
            "pan": "ABCDE1234F",
            "gstin": "27ABCDE1234F1Z5",
            "cin": "U12345MH2020PTC123456",
        },
    )
    nimbus = _ensure_doc(
        "Company HRO",
        {"name": "Nimbus Product Labs India Pvt Ltd"},
        {
            "company_name": "Nimbus Product Labs India Pvt Ltd",
            "legal_name": "Nimbus Product Labs India Private Limited",
            "abbreviation": "NIMBUS",
            "country": "India",
            "default_currency": "INR",
            "email": "people@nimbus-demo.example.com",
            "phone": "+91 80 4000 2000",
            "website": "https://nimbus-demo.example.com",
            "address_line_1": "88 Innovation Road, Whitefield",
            "city": "Bengaluru",
            "district": "Bengaluru Urban",
            "state": "Karnataka",
            "pin_code": "560066",
            "pan": "FGHIJ5678K",
            "gstin": "29FGHIJ5678K1Z2",
            "cin": "U54321KA2019PTC654321",
        },
    )
    return {"acme": acme.name, "nimbus": nimbus.name}


def _create_masters(companies):
    acme = companies["acme"]
    nimbus = companies["nimbus"]

    acme_corporate = _department(acme, "Corporate", is_group=1)
    acme_people = _department(acme, "People & Culture", acme_corporate, is_group=0)
    acme_engineering = _department(acme, "Engineering", acme_corporate, is_group=0)

    nimbus_operations = _department(nimbus, "Operations", is_group=1)
    nimbus_people = _department(nimbus, "People Operations HRO", nimbus_operations, is_group=0)
    nimbus_product = _department(nimbus, "Product", nimbus_operations, is_group=0)

    return {
        "acme": {
            "departments": {
                "people": acme_people.name,
                "engineering": acme_engineering.name,
            },
            "designations": {
                "manager": _master("Designation HRO", acme, "designation_name", "HR Manager HRO").name,
                "engineer": _master("Designation HRO", acme, "designation_name", "Software Engineer").name,
                "executive": _master("Designation HRO", acme, "designation_name", "HR HRO Executive").name,
            },
            "locations": {
                "mumbai": _work_location(
                    acme, "Mumbai Head Office", "Office", "Mumbai", "Maharashtra", "400093"
                ).name,
                "remote": _work_location(
                    acme, "India Remote", "Remote", "Mumbai", "Maharashtra", "400001"
                ).name,
            },
            "employment_types": {
                "full_time": _master("Employment Type HRO", acme, "employment_type_name", "Full-time").name,
                "contract": _master("Employment Type HRO", acme, "employment_type_name", "Contract").name,
            },
            "grades": {
                "g2": _grade(acme, "G2 - Professional", 2).name,
                "g4": _grade(acme, "G4 - Manager", 4).name,
            },
        },
        "nimbus": {
            "departments": {
                "people": nimbus_people.name,
                "product": nimbus_product.name,
            },
            "designations": {
                "manager": _master(
                    "Designation HRO", nimbus, "designation_name", "People Operations HRO Manager"
                ).name,
                "product_manager": _master("Designation HRO", nimbus, "designation_name", "Product Manager").name,
                "analyst": _master("Designation HRO", nimbus, "designation_name", "Product Analyst").name,
            },
            "locations": {
                "bengaluru": _work_location(
                    nimbus,
                    "Bengaluru Product Hub",
                    "Office",
                    "Bengaluru",
                    "Karnataka",
                    "560066",
                ).name,
                "pune": _work_location(nimbus, "Pune Branch", "Branch", "Pune", "Maharashtra", "411014").name,
            },
            "employment_types": {
                "full_time": _master("Employment Type HRO", nimbus, "employment_type_name", "Full-time").name,
                "consultant": _master("Employment Type HRO", nimbus, "employment_type_name", "Consultant").name,
            },
            "grades": {
                "n2": _grade(nimbus, "N2 - Professional", 2).name,
                "n4": _grade(nimbus, "N4 - Manager", 4).name,
            },
        },
    }


def _create_users(companies):
    users = {
        "asha": _ensure_user("asha.manager@example.com", "Asha", "Mehta", "HR Manager HRO"),
        "rohan": _ensure_user("rohan.employee@example.com", "Rohan", "Verma", "Employee HRO"),
        "neha": _ensure_user("neha.manager@example.com", "Neha", "Iyer", "HR Manager HRO"),
        "kavya": _ensure_user("kavya.employee@example.com", "Kavya", "Shah", "Employee HRO"),
        "vivek": _ensure_user("vivek.hr@example.com", "Vivek", "Rao", "HR User HRO"),
    }
    _ensure_company_permission(users["asha"], companies["acme"])
    _ensure_company_permission(users["vivek"], companies["acme"])
    _ensure_company_permission(users["neha"], companies["nimbus"])
    return users


def _create_employees(companies, masters, users):
    acme = masters["acme"]
    nimbus = masters["nimbus"]

    asha = _employee(
        "asha.mehta.demo@example.com",
        {
            "employee_code": "EMP-001",
            "company": companies["acme"],
            "status": "Active",
            "user_id": users["asha"],
            "first_name": "Asha",
            "last_name": "Mehta",
            "preferred_name": "Asha",
            "date_of_birth": "1988-04-12",
            "gender": "Female",
            "marital_status": "Married",
            "blood_group": "O+",
            "nationality": "Indian",
            "company_email": "asha.mehta@acme-demo.example.com",
            "mobile_no": "+91 98765 10001",
            "department": acme["departments"]["people"],
            "designation": acme["designations"]["manager"],
            "work_location": acme["locations"]["mumbai"],
            "employee_grade": acme["grades"]["g4"],
            "employment_type": acme["employment_types"]["full_time"],
            "original_joining_date": "2020-06-01",
            "current_company_joining_date": "2020-06-01",
            "confirmation_date": "2020-12-01",
            "probation_end_date": "2020-11-30",
            "notice_period_days": 60,
            "payment_mode": "Bank Transfer",
            "account_holder_name": "Asha Mehta",
            "bank_name": "HDFC Bank",
            "bank_branch": "Andheri East",
            "bank_account_type": "Salary",
            "bank_account_number": "50100012345678",
            "ifsc": "HDFC0001234",
            "pan_number": "ABCDE1234F",
            "aadhaar_number": "234567890123",
            "uan": "100000000001",
            "pf_member_id": "MH/BAN/12345/001",
            "esic_ip_number": "1234567890",
            "addresses": [
                {
                    "address_type": "Current",
                    "is_primary": 1,
                    "address_line_1": "Flat 8B, Lake View Residency",
                    "city": "Mumbai",
                    "district": "Mumbai Suburban",
                    "state": "Maharashtra",
                    "pin_code": "400076",
                    "country": "India",
                    "valid_from": "2020-01-01",
                },
                {
                    "address_type": "Permanent",
                    "is_primary": 1,
                    "address_line_1": "24 Shanti Nagar",
                    "city": "Nashik",
                    "district": "Nashik",
                    "state": "Maharashtra",
                    "pin_code": "422001",
                    "country": "India",
                },
            ],
            "emergency_contacts": [
                {
                    "contact_name": "Karan Mehta",
                    "relationship": "Spouse",
                    "mobile_number": "+91 98765 11001",
                    "email": "karan.mehta.demo@example.com",
                    "is_primary": 1,
                }
            ],
            "dependants": [
                {
                    "dependent_name": "Aarav Mehta",
                    "relationship": "Son",
                    "date_of_birth": "2016-09-18",
                    "gender": "Male",
                    "is_nominee": 1,
                    "nomination_percentage": 100,
                }
            ],
            "education": [
                {
                    "qualification": "MBA",
                    "specialization": "Human Resources",
                    "institution": "Mumbai School of Management",
                    "university": "University of Mumbai",
                    "from_year": 2009,
                    "to_year": 2011,
                    "score": "8.4 CGPA",
                }
            ],
            "previous_experience": [
                {
                    "employer": "Bluebird Consulting Pvt Ltd",
                    "designation": "HR HRO Business Partner",
                    "from_date": "2014-04-01",
                    "to_date": "2020-05-15",
                    "reason_for_leaving": "Career progression",
                }
            ],
        },
    )

    rohan = _employee(
        "rohan.verma.demo@example.com",
        {
            "employee_code": "EMP-002",
            "company": companies["acme"],
            "status": "Active",
            "user_id": users["rohan"],
            "first_name": "Rohan",
            "last_name": "Verma",
            "date_of_birth": "1995-08-21",
            "gender": "Male",
            "marital_status": "Single",
            "blood_group": "B+",
            "nationality": "Indian",
            "company_email": "rohan.verma@acme-demo.example.com",
            "mobile_no": "+91 98765 10002",
            "department": acme["departments"]["engineering"],
            "designation": acme["designations"]["engineer"],
            "work_location": acme["locations"]["remote"],
            "employee_grade": acme["grades"]["g2"],
            "employment_type": acme["employment_types"]["full_time"],
            "reports_to": asha.name,
            "original_joining_date": "2022-07-11",
            "current_company_joining_date": "2022-07-11",
            "confirmation_date": "2023-01-11",
            "notice_period_days": 30,
            "payment_mode": "Bank Transfer",
            "account_holder_name": "Rohan Verma",
            "bank_name": "ICICI Bank",
            "bank_branch": "Powai",
            "bank_account_type": "Salary",
            "bank_account_number": "042301234567",
            "ifsc": "ICIC0000423",
            "pan_number": "KLMNO6789P",
            "aadhaar_number": "345678901234",
            "uan": "100000000002",
            "pf_member_id": "MH/BAN/12345/002",
            "esic_ip_number": "1234567891",
        },
    )

    vivek = _employee(
        "vivek.rao.demo@example.com",
        {
            "employee_code": "EMP-003",
            "company": companies["acme"],
            "status": "On Leave",
            "user_id": users["vivek"],
            "first_name": "Vivek",
            "last_name": "Rao",
            "date_of_birth": "1997-02-05",
            "gender": "Male",
            "nationality": "Indian",
            "company_email": "vivek.rao@acme-demo.example.com",
            "mobile_no": "+91 98765 10003",
            "department": acme["departments"]["people"],
            "designation": acme["designations"]["executive"],
            "work_location": acme["locations"]["mumbai"],
            "employee_grade": acme["grades"]["g2"],
            "employment_type": acme["employment_types"]["full_time"],
            "reports_to": asha.name,
            "original_joining_date": "2024-01-08",
            "current_company_joining_date": "2024-01-08",
            "notice_period_days": 30,
        },
    )

    neha = _employee(
        "neha.iyer.demo@example.com",
        {
            "employee_code": "EMP-001",
            "company": companies["nimbus"],
            "status": "Active",
            "user_id": users["neha"],
            "first_name": "Neha",
            "last_name": "Iyer",
            "date_of_birth": "1990-11-03",
            "gender": "Female",
            "marital_status": "Married",
            "blood_group": "A+",
            "nationality": "Indian",
            "company_email": "neha.iyer@nimbus-demo.example.com",
            "mobile_no": "+91 98765 20001",
            "department": nimbus["departments"]["people"],
            "designation": nimbus["designations"]["manager"],
            "work_location": nimbus["locations"]["bengaluru"],
            "employee_grade": nimbus["grades"]["n4"],
            "employment_type": nimbus["employment_types"]["full_time"],
            "original_joining_date": "2021-03-15",
            "current_company_joining_date": "2021-03-15",
            "confirmation_date": "2021-09-15",
            "notice_period_days": 60,
            "payment_mode": "Bank Transfer",
            "account_holder_name": "Neha Iyer",
            "bank_name": "Axis Bank",
            "bank_branch": "Whitefield",
            "bank_account_type": "Salary",
            "bank_account_number": "918020012345678",
            "ifsc": "UTIB0000123",
            "pan_number": "PQRST2468U",
            "aadhaar_number": "456789012345",
            "uan": "100000000003",
            "pf_member_id": "KA/BLR/54321/001",
            "esic_ip_number": "2234567890",
        },
    )

    kavya = _employee(
        "kavya.shah.demo@example.com",
        {
            "employee_code": "EMP-004",
            "company": companies["acme"],
            "status": "Active",
            "user_id": users["kavya"],
            "first_name": "Kavya",
            "last_name": "Shah",
            "date_of_birth": "1993-06-17",
            "gender": "Female",
            "marital_status": "Single",
            "blood_group": "AB+",
            "nationality": "Indian",
            "company_email": "kavya.shah@acme-demo.example.com",
            "mobile_no": "+91 98765 10004",
            "department": acme["departments"]["engineering"],
            "designation": acme["designations"]["engineer"],
            "work_location": acme["locations"]["remote"],
            "employee_grade": acme["grades"]["g2"],
            "employment_type": acme["employment_types"]["full_time"],
            "reports_to": asha.name,
            "original_joining_date": "2023-02-06",
            "current_company_joining_date": "2023-02-06",
            "confirmation_date": "2023-08-06",
            "notice_period_days": 30,
        },
    )

    return {"asha": asha, "rohan": rohan, "vivek": vivek, "neha": neha, "kavya": kavya}


def _add_private_documents(employees):
    asha = frappe.get_doc("Employee HRO", employees["asha"].name)
    resume_url = _private_file(
        asha.name,
        "asha-mehta-demo-resume.txt",
        b"Demo resume for Asha Mehta. This file contains fictional data only.\n",
    )
    cheque_url = _private_file(
        asha.name,
        "asha-mehta-demo-cancelled-cheque.txt",
        b"DEMO ONLY - fictional cancelled cheque placeholder.\n",
    )

    changed = False
    if not asha.cancelled_cheque:
        asha.cancelled_cheque = cheque_url
        changed = True
    if not any(row.document_file == resume_url for row in asha.employee_documents):
        asha.append(
            "employee_documents",
            {
                "document_type": "Resume",
                "document_number": "DEMO-RESUME-001",
                "document_file": resume_url,
                "issue_date": "2025-01-01",
                "verification_status": "Verified",
            },
        )
        changed = True
    if changed:
        asha.save(ignore_permissions=True)


def _create_completed_transfer(companies, masters, employees):
    existing = frappe.db.get_value("Employee Company Transfer HRO", {"reason": DEMO_TRANSFER_REASON}, "name")
    if existing:
        return existing

    kavya = frappe.get_doc("Employee HRO", employees["kavya"].name)
    if kavya.company == companies["nimbus"]:
        return frappe.db.get_value(
            "Employee Company Transfer HRO", {"employee": kavya.name, "status": "Completed"}, "name"
        )

    nimbus = masters["nimbus"]
    transfer = frappe.get_doc(
        {
            "doctype": "Employee Company Transfer HRO",
            "employee": kavya.name,
            "effective_date": today(),
            "reason": DEMO_TRANSFER_REASON,
            "destination_company": companies["nimbus"],
            "destination_employee_code": "EMP-002",
            "new_department": nimbus["departments"]["product"],
            "new_designation": nimbus["designations"]["product_manager"],
            "new_work_location": nimbus["locations"]["bengaluru"],
            "new_employee_grade": nimbus["grades"]["n2"],
            "new_employment_type": nimbus["employment_types"]["full_time"],
            "new_reports_to": employees["neha"].name,
        }
    ).insert(ignore_permissions=True)
    transfer.submit_for_destination_approval()
    transfer.approve_destination()
    execute_transfer(transfer.name)

    status = frappe.db.get_value("Employee Company Transfer HRO", transfer.name, "status")
    if status != "Completed":
        error = frappe.db.get_value("Employee Company Transfer HRO", transfer.name, "execution_error")
        frappe.throw(f"Demo employee transfer failed: {error or status}")
    return transfer.name


def _create_profile_requests(employees):
    definitions = (
        {
            "employee": employees["rohan"].name,
            "category": "Contact",
            "change": '{"alternate_mobile_no": "+91 98765 19999"}',
            "reason": f"{DEMO_REQUEST_PREFIX} add an alternate mobile number",
            "action": "pending",
        },
        {
            "employee": employees["asha"].name,
            "category": "Personal Details",
            "change": '{"preferred_name": "Ash"}',
            "reason": f"{DEMO_REQUEST_PREFIX} preferred name update",
            "action": "reject",
        },
        {
            "employee": employees["neha"].name,
            "category": "Address",
            "change": '{"current_address": "Updated Bengaluru residence"}',
            "reason": f"{DEMO_REQUEST_PREFIX} current address update",
            "action": "approve",
        },
    )
    names = []
    for definition in definitions:
        existing = frappe.db.get_value(
            "Employee Profile Change Request HRO", {"reason": definition["reason"]}, "name"
        )
        if existing:
            names.append(existing)
            continue

        request = frappe.get_doc(
            {
                "doctype": "Employee Profile Change Request HRO",
                "employee": definition["employee"],
                "change_category": definition["category"],
                "requested_change": definition["change"],
                "reason": definition["reason"],
            }
        ).insert(ignore_permissions=True)
        request.submit_for_review()
        if definition["action"] == "reject":
            request.reject("Rejected demo request for workflow illustration.")
        elif definition["action"] == "approve":
            request.approve("Approved demo request; pending application to the employee profile.")
        names.append(request.name)
    return names


def _create_attendance_demo(companies, employees):
    year = str(today())[:4]
    attendance_date = str(add_days(today(), -1))
    current_month_start = getdate(get_first_day(today()))
    correction_date = str(max(current_month_start, getdate(add_days(today(), -4))))

    setups = {}
    for key, company in companies.items():
        policy = _ensure_doc(
            "Attendance Policy HRO",
            {"company": company, "policy_name": "Standard Attendance Policy HRO"},
            {
                "policy_name": "Standard Attendance Policy HRO",
                "company": company,
                "minimum_hours_present": 8,
                "minimum_hours_half_day": 4,
                "late_entry_grace_minutes": 15,
                "early_exit_grace_minutes": 15,
                "checkin_pairing_method": "First IN / Last OUT",
                "missing_punch_action": "Exception",
                "auto_mark_absent": 1,
            },
        )
        holiday_list = _ensure_doc(
            "Holiday List HRO",
            {"company": company, "holiday_list_name": f"India Holidays {year}"},
            {
                "holiday_list_name": f"India Holidays {year}",
                "company": company,
                "from_date": f"{year}-01-01",
                "to_date": f"{year}-12-31",
                "holidays": [
                    {
                        "holiday_date": f"{year}-01-26",
                        "description": "Republic Day",
                        "holiday_type": "Public",
                    },
                    {
                        "holiday_date": f"{year}-08-15",
                        "description": "Independence Day",
                        "holiday_type": "Public",
                    },
                    {
                        "holiday_date": f"{year}-10-02",
                        "description": "Gandhi Jayanti",
                        "holiday_type": "Public",
                    },
                ],
            },
        )
        shift = _ensure_doc(
            "Shift Type HRO",
            {"company": company, "shift_name": "General Shift"},
            {
                "shift_name": "General Shift",
                "company": company,
                "attendance_policy": policy.name,
                "start_time": "09:00:00",
                "end_time": "18:00:00",
                "begin_checkin_before_shift_minutes": 120,
                "allow_checkin_after_shift_minutes": 180,
            },
        )
        five_day = _work_schedule(
            company,
            "Five-Day Week",
            shift.name,
            holiday_list.name,
            working_days={"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"},
        )
        six_day = _work_schedule(
            company,
            "Six-Day Week",
            shift.name,
            holiday_list.name,
            working_days={
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
            },
        )
        period = _ensure_doc(
            "Attendance Period HRO",
            {"company": company, "from_date": str(get_first_day(today()))},
            {
                "period_name": f"{company} - {str(today())[:7]}",
                "company": company,
                "from_date": str(get_first_day(today())),
                "to_date": str(get_last_day(today())),
            },
        )
        device = _ensure_doc(
            "Attendance Device HRO",
            {"company": company, "device_identifier": f"DEMO-{key.upper()}-ENTRY"},
            {
                "device_name": f"{company} Main Entrance",
                "device_identifier": f"DEMO-{key.upper()}-ENTRY",
                "company": company,
                "vendor": "Demo Biometric Vendor",
                "model": "SIMULATOR-1",
                "connection_type": "Push API",
                "time_zone": "Asia/Kolkata",
                "status": "Active",
                "process_after_sync": 1,
            },
        )
        setups[key] = {
            "policy": policy.name,
            "holiday_list": holiday_list.name,
            "shift": shift.name,
            "five_day": five_day.name,
            "six_day": six_day.name,
            "period": period.name,
            "device": device.name,
            "device_identifier": device.device_identifier,
        }

    assignments = []
    employee_schedules = {
        "asha": ("acme", "six_day"),
        "rohan": ("acme", "five_day"),
        "vivek": ("acme", "five_day"),
        "neha": ("nimbus", "six_day"),
        "kavya": ("nimbus", "five_day"),
    }
    for employee_key, (company_key, schedule_key) in employee_schedules.items():
        employee = employees[employee_key].name
        setup = setups[company_key]
        work_assignment = _ensure_doc(
            "Work Schedule Assignment HRO",
            {"employee": employee, "status": "Active"},
            {
                "employee": employee,
                "work_schedule": setup[schedule_key],
                "from_date": f"{year}-01-01",
                "status": "Active",
                "assignment_source": "Individual",
            },
        )
        shift_assignment = _ensure_doc(
            "Shift Assignment HRO",
            {"employee": employee, "status": "Active"},
            {
                "employee": employee,
                "shift_type": setup["shift"],
                "from_date": f"{year}-01-01",
                "status": "Active",
            },
        )
        assignments.extend((work_assignment.name, shift_assignment.name))

    rohan = employees["rohan"].name
    acme_setup = setups["acme"]
    _resolve_stale_demo_attendance_requests(rohan, current_month_start)
    _ensure_doc(
        "Employee Biometric Mapping HRO",
        {
            "attendance_device": acme_setup["device"],
            "biometric_user_id": "DEMO-EMP-002",
        },
        {
            "employee": rohan,
            "attendance_device": acme_setup["device"],
            "biometric_user_id": "DEMO-EMP-002",
            "valid_from": f"{year}-01-01",
            "status": "Active",
        },
    )
    checkin_in = _ensure_doc(
        "Employee Checkin HRO",
        {"employee": rohan, "time": f"{attendance_date} 08:58:00", "log_type": "IN"},
        {
            "employee": rohan,
            "time": f"{attendance_date} 08:58:00",
            "log_type": "IN",
            "source": "Biometric",
            "shift_type": acme_setup["shift"],
            "device_id": acme_setup["device_identifier"],
            "biometric_user_id": "DEMO-EMP-002",
            "imported_record_id": f"DEMO-{attendance_date}-IN",
        },
    )
    checkin_out = _ensure_doc(
        "Employee Checkin HRO",
        {"employee": rohan, "time": f"{attendance_date} 17:34:00", "log_type": "OUT"},
        {
            "employee": rohan,
            "time": f"{attendance_date} 17:34:00",
            "log_type": "OUT",
            "source": "Biometric",
            "shift_type": acme_setup["shift"],
            "device_id": acme_setup["device_identifier"],
            "biometric_user_id": "DEMO-EMP-002",
            "imported_record_id": f"DEMO-{attendance_date}-OUT",
        },
    )
    attendance = _ensure_doc(
        "Attendance HRO",
        {"employee": rohan, "attendance_date": attendance_date},
        {
            "employee": rohan,
            "attendance_date": attendance_date,
            "attendance_status": "Present",
            "shift_type": acme_setup["shift"],
            "work_schedule": acme_setup["five_day"],
            "first_checkin": checkin_in.name,
            "last_checkout": checkin_out.name,
            "working_hours": 8.6,
            "source": "Automatic",
            "processing_status": "Processed",
            "remarks": "Fictional attendance generated for the SR HRMS demo.",
        },
    )
    neha = employees["neha"].name
    nimbus_setup = setups["nimbus"]
    neha_checkin_in = _ensure_doc(
        "Employee Checkin HRO",
        {"employee": neha, "time": f"{attendance_date} 09:08:00", "log_type": "IN"},
        {
            "employee": neha,
            "time": f"{attendance_date} 09:08:00",
            "log_type": "IN",
            "source": "Web",
            "shift_type": nimbus_setup["shift"],
            "imported_record_id": f"DEMO-NIMBUS-{attendance_date}-IN",
        },
    )
    neha_checkin_out = _ensure_doc(
        "Employee Checkin HRO",
        {"employee": neha, "time": f"{attendance_date} 18:10:00", "log_type": "OUT"},
        {
            "employee": neha,
            "time": f"{attendance_date} 18:10:00",
            "log_type": "OUT",
            "source": "Web",
            "shift_type": nimbus_setup["shift"],
            "imported_record_id": f"DEMO-NIMBUS-{attendance_date}-OUT",
        },
    )
    nimbus_attendance = _ensure_doc(
        "Attendance HRO",
        {"employee": neha, "attendance_date": attendance_date},
        {
            "employee": neha,
            "attendance_date": attendance_date,
            "attendance_status": "Present",
            "shift_type": nimbus_setup["shift"],
            "work_schedule": nimbus_setup["six_day"],
            "first_checkin": neha_checkin_in.name,
            "last_checkout": neha_checkin_out.name,
            "working_hours": 9.03,
            "source": "Automatic",
            "processing_status": "Processed",
            "remarks": "Fictional Nimbus attendance generated for the SR HRMS demo.",
        },
    )
    regularization = _ensure_doc(
        "Attendance Regularization HRO",
        {"employee": rohan, "attendance_date": correction_date},
        {
            "employee": rohan,
            "attendance_date": correction_date,
            "request_type": "Missing OUT",
            "requested_in_time": f"{correction_date} 09:03:00",
            "requested_out_time": f"{correction_date} 18:06:00",
            "reason": "Demo request for a missing biometric OUT punch.",
        },
    )
    if regularization.status == "Draft":
        regularization.submit_for_approval()

    attendance_request = _ensure_doc(
        "Attendance Request HRO",
        {"employee": rohan, "reason": "Demo Work From Home attendance request."},
        {
            "employee": rohan,
            "request_type": "Work From Home",
            "from_date": str(add_days(today(), 1)),
            "to_date": str(add_days(today(), 1)),
            "reason": "Demo Work From Home attendance request.",
        },
    )
    if attendance_request.status == "Draft":
        attendance_request.submit_for_approval()

    processing_log = _ensure_doc(
        "Attendance Processing Log HRO",
        {"company": companies["acme"], "from_date": attendance_date, "to_date": attendance_date},
        {
            "company": companies["acme"],
            "from_date": attendance_date,
            "to_date": attendance_date,
            "trigger_type": "Scheduled",
            "status": "Completed with Errors",
            "started_on": now_datetime(),
            "completed_on": now_datetime(),
            "total_employees": 2,
            "successful_count": 1,
            "failed_count": 1,
            "processing_errors": [
                {
                    "employee": employees["vivek"].name,
                    "attendance_date": attendance_date,
                    "error_type": "Missing Punch",
                    "error_message": "No OUT punch was found for this fictional demo employee.",
                    "resolution_status": "Open",
                }
            ],
        },
    )
    return {
        "setups": setups,
        "assignments": assignments,
        "checkins": [
            checkin_in.name,
            checkin_out.name,
            neha_checkin_in.name,
            neha_checkin_out.name,
        ],
        "attendance": [attendance.name, nimbus_attendance.name],
        "regularization": regularization.name,
        "attendance_request": attendance_request.name,
        "processing_log": processing_log.name,
    }


def _resolve_stale_demo_attendance_requests(employee, current_month_start):
    """Keep a rerun in a new month from leaving old demo approvals unresolved."""
    stale_requests = (
        (
            "Attendance Request HRO",
            "to_date",
            "Demo Work From Home attendance request.",
            "Closed stale fictional request while refreshing demo data.",
        ),
        (
            "Attendance Regularization HRO",
            "attendance_date",
            "Demo request for a missing biometric OUT punch.",
            "Closed stale fictional regularization while refreshing demo data.",
        ),
    )
    for doctype, date_field, reason, review_notes in stale_requests:
        names = frappe.get_all(
            doctype,
            filters={
                "employee": employee,
                "reason": reason,
                "status": "Pending Approval",
                date_field: ["<", current_month_start],
            },
            pluck="name",
        )
        for name in names:
            frappe.get_doc(doctype, name).reject(review_notes)


def _create_leave_demo(companies, employees):
    year = str(today())[:4]
    setups = {}
    for key, company in companies.items():
        casual = _ensure_doc(
            "Leave Type HRO",
            {"company": company, "leave_type_name": "Casual Leave"},
            {
                "leave_type_name": "Casual Leave",
                "company": company,
                "allow_half_day": 1,
                "max_continuous_days": 5,
                "description": "Fictional casual leave type for the SR HRMS demo.",
            },
        )
        sick = _ensure_doc(
            "Leave Type HRO",
            {"company": company, "leave_type_name": "Sick Leave"},
            {
                "leave_type_name": "Sick Leave",
                "company": company,
                "allow_half_day": 1,
                "requires_attachment": 1,
                "max_continuous_days": 10,
                "description": "Fictional sick leave type for the SR HRMS demo.",
            },
        )
        unpaid = _ensure_doc(
            "Leave Type HRO",
            {"company": company, "leave_type_name": "Leave Without Pay"},
            {
                "leave_type_name": "Leave Without Pay",
                "company": company,
                "is_leave_without_pay": 1,
                "allow_half_day": 1,
                "description": "Fictional unpaid leave type for the SR HRMS demo.",
            },
        )
        period = _ensure_doc(
            "Leave Period HRO",
            {"company": company, "period_name": f"{company} Leave Year {year}"},
            {
                "period_name": f"{company} Leave Year {year}",
                "company": company,
                "from_date": f"{year}-01-01",
                "to_date": f"{year}-12-31",
            },
        )
        policy = _ensure_doc(
            "Leave Policy HRO",
            {"company": company, "policy_name": "Standard Leave Policy HRO"},
            {
                "policy_name": "Standard Leave Policy HRO",
                "company": company,
                "leave_policy_details": [
                    {
                        "leave_type": casual.name,
                        "annual_allocation": 12,
                        "monthly_earned_leave": 1,
                        "max_balance": 18,
                        "carry_forward": 1,
                        "max_carry_forward": 6,
                    },
                    {
                        "leave_type": sick.name,
                        "annual_allocation": 10,
                        "max_balance": 10,
                    },
                    {
                        "leave_type": unpaid.name,
                        "annual_allocation": 0,
                    },
                ],
            },
        )
        setups[key] = {
            "casual": casual.name,
            "sick": sick.name,
            "unpaid": unpaid.name,
            "period": period.name,
            "policy": policy.name,
        }

    employee_companies = {
        "asha": "acme",
        "rohan": "acme",
        "vivek": "acme",
        "neha": "nimbus",
        "kavya": "nimbus",
    }
    assignments = []
    allocations = []
    for employee_key, company_key in employee_companies.items():
        employee = employees[employee_key].name
        setup = setups[company_key]
        employee_dates = frappe.db.get_value(
            "Employee HRO",
            employee,
            ["current_company_joining_date", "original_joining_date"],
            as_dict=True,
        )
        joining_date = employee_dates.current_company_joining_date or employee_dates.original_joining_date
        start_date = max(getdate(f"{year}-01-01"), getdate(joining_date))
        assignment = _ensure_doc(
            "Leave Policy Assignment HRO",
            {"employee": employee, "status": "Active"},
            {
                "employee": employee,
                "leave_policy": setup["policy"],
                "from_date": str(start_date),
                "status": "Active",
            },
        )
        assignments.append(assignment.name)
        for leave_type, allocated in ((setup["casual"], 12), (setup["sick"], 10)):
            allocation = _ensure_doc(
                "Leave Allocation HRO",
                {
                    "employee": employee,
                    "leave_type": leave_type,
                    "leave_period": setup["period"],
                },
                {
                    "employee": employee,
                    "leave_type": leave_type,
                    "leave_period": setup["period"],
                    "from_date": str(start_date),
                    "to_date": f"{year}-12-31",
                    "allocated_leaves": allocated,
                    "notes": "Fictional opening leave balance for the SR HRMS demo.",
                },
            )
            allocations.append(allocation.name)

    rohan = employees["rohan"].name
    rohan_setup = setups["acme"]
    leave_application = _ensure_doc(
        "Leave Application HRO",
        {"employee": rohan, "reason": "Demo planned casual leave."},
        {
            "employee": rohan,
            "leave_type": rohan_setup["casual"],
            "from_date": str(add_days(today(), 10)),
            "to_date": str(add_days(today(), 11)),
            "reason": "Demo planned casual leave.",
        },
    )
    if leave_application.status == "Draft":
        leave_application.submit_for_approval()
    if leave_application.status == "Pending Approval":
        leave_application.approve("Approved fictional leave request for demo data.")

    unpaid_application = _ensure_doc(
        "Leave Application HRO",
        {"employee": employees["vivek"].name, "reason": "Demo unpaid personal leave."},
        {
            "employee": employees["vivek"].name,
            "leave_type": rohan_setup["unpaid"],
            "from_date": str(add_days(today(), 15)),
            "to_date": str(add_days(today(), 15)),
            "reason": "Demo unpaid personal leave.",
        },
    )
    if unpaid_application.status == "Draft":
        unpaid_application.submit_for_approval()

    adjustment = _ensure_doc(
        "Leave Balance Adjustment HRO",
        {"employee": rohan, "reason": "Demo opening balance correction."},
        {
            "employee": rohan,
            "leave_type": rohan_setup["casual"],
            "allocation": frappe.db.get_value(
                "Leave Allocation HRO",
                {
                    "employee": rohan,
                    "leave_type": rohan_setup["casual"],
                    "leave_period": rohan_setup["period"],
                },
            ),
            "adjustment_type": "Add",
            "adjustment_days": 1,
            "effective_date": today(),
            "reason": "Demo opening balance correction.",
        },
    )
    if adjustment.status == "Draft":
        adjustment.approve("Approved fictional balance correction for demo data.")

    return {
        "setups": setups,
        "assignments": assignments,
        "allocations": allocations,
        "leave_application": leave_application.name,
        "unpaid_application": unpaid_application.name,
        "adjustment": adjustment.name,
    }


def _create_payroll_demo(companies, employees):
    payroll_month_start = get_first_day(add_months(today(), -1))
    payroll_month_end = get_last_day(payroll_month_start)
    payroll_year = getdate(payroll_month_start).year
    fy_start_year = payroll_year if getdate(payroll_month_start).month >= 4 else payroll_year - 1
    setups = {}

    for key, company in companies.items():
        basic = _salary_component(
            company,
            "Basic",
            "Earning",
            "BASIC",
            depends_on_payment_days=1,
            is_basic=1,
            is_taxable=1,
        )
        hra = _salary_component(
            company,
            "House Rent Allowance",
            "Earning",
            "HRA",
            depends_on_payment_days=1,
            is_taxable=1,
        )
        special = _salary_component(
            company,
            "Special Allowance",
            "Earning",
            "SA",
            depends_on_payment_days=1,
            is_taxable=1,
        )
        pf = _salary_component(
            company,
            "Provident Fund Employee HRO",
            "Deduction",
            "PF",
            depends_on_payment_days=1,
            is_pf=1,
            is_statutory=1,
        )
        tds = _salary_component(
            company,
            "TDS",
            "Deduction",
            "TDS",
            depends_on_payment_days=0,
            is_tds=1,
            is_statutory=1,
        )
        period = _ensure_doc(
            "Payroll Period HRO",
            {"company": company, "period_name": f"{company} Payroll FY {fy_start_year}-{fy_start_year + 1}"},
            {
                "period_name": f"{company} Payroll FY {fy_start_year}-{fy_start_year + 1}",
                "company": company,
                "from_date": f"{fy_start_year}-04-01",
                "to_date": f"{fy_start_year + 1}-03-31",
                "status": "Open",
            },
        )
        structure = _ensure_doc(
            "Salary Structure HRO",
            {"company": company, "structure_name": "Standard Monthly Salary"},
            {
                "structure_name": "Standard Monthly Salary",
                "company": company,
                "payroll_frequency": "Monthly",
                "currency": "INR",
                "is_active": 1,
                "earnings": [
                    {
                        "salary_component": basic.name,
                        "component_type": "Earning",
                        "formula": "base_salary * 0.45",
                    },
                    {
                        "salary_component": hra.name,
                        "component_type": "Earning",
                        "formula": "base_salary * 0.20",
                    },
                    {
                        "salary_component": special.name,
                        "component_type": "Earning",
                        "formula": "base_salary * 0.35",
                    },
                ],
                "deductions": [
                    {"salary_component": pf.name, "component_type": "Deduction", "formula": "basic * 0.12"},
                    {"salary_component": tds.name, "component_type": "Deduction", "formula": "0"},
                ],
            },
        )
        setups[key] = {"period": period.name, "structure": structure.name}

    employee_companies = {
        "asha": "acme",
        "rohan": "acme",
        "vivek": "acme",
        "neha": "nimbus",
        "kavya": "nimbus",
    }
    base_salaries = {
        "asha": 150000,
        "rohan": 90000,
        "vivek": 65000,
        "neha": 140000,
        "kavya": 110000,
    }
    tds_amounts = {
        "asha": 5000,
        "rohan": 0,
        "vivek": 0,
        "neha": 4500,
        "kavya": 2500,
    }
    pf_applicable = {
        "asha": 1,
        "rohan": 1,
        "vivek": 1,
        "neha": 1,
        "kavya": 0,
    }

    assignments = []
    profiles = []
    for employee_key, company_key in employee_companies.items():
        employee = employees[employee_key]
        employee_dates = frappe.db.get_value(
            "Employee HRO",
            employee.name,
            ["current_company_joining_date", "original_joining_date"],
            as_dict=True,
        )
        joining_date = employee_dates.current_company_joining_date or employee_dates.original_joining_date
        from_date = str(max(getdate(f"{fy_start_year}-04-01"), getdate(joining_date)))
        assignment = _ensure_doc(
            "Salary Structure Assignment HRO",
            {"employee": employee.name, "status": "Active"},
            {
                "employee": employee.name,
                "salary_structure": setups[company_key]["structure"],
                "base_salary": base_salaries[employee_key],
                "currency": "INR",
                "from_date": from_date,
                "status": "Active",
            },
        )
        profile = _ensure_doc(
            "Employee Payroll Profile HRO",
            {"employee": employee.name, "status": "Active"},
            {
                "employee": employee.name,
                "effective_from": from_date,
                "status": "Active",
                "pf_applicable": pf_applicable[employee_key],
                "pf_percent": 12,
                "pf_wage_limit_applicable": pf_applicable[employee_key],
                "pf_wage_limit": 15000,
                "tds_applicable": int(tds_amounts[employee_key] > 0),
                "tds_monthly_amount": tds_amounts[employee_key],
                "professional_tax_applicable": 1,
                "payment_mode": "Bank Transfer",
                "remarks": "Fictional payroll profile for demo data.",
            },
        )
        assignments.append(assignment.name)
        profiles.append(profile.name)

    lwp_date = str(
        _first_working_day(employees["vivek"].name, payroll_month_start, payroll_month_end, offset=2)
    )
    half_day = str(
        _first_working_day(employees["rohan"].name, payroll_month_start, payroll_month_end, offset=3)
    )
    comp_work_date = str(_first_weekly_off(employees["rohan"].name, payroll_month_start, payroll_month_end))
    _create_demo_payroll_attendance(employees, payroll_month_start, payroll_month_end, {lwp_date}, {half_day})
    leaves = _create_payroll_leave_examples(companies, employees, lwp_date, half_day)
    comp_off_request = _create_payroll_comp_off_example(employees["rohan"].name, comp_work_date)
    _close_demo_attendance_periods(companies, payroll_month_start, payroll_month_end)

    payroll_entries = []
    for company_key, setup in setups.items():
        entry = _ensure_doc(
            "Payroll Entry HRO",
            {
                "company": companies[company_key],
                "start_date": payroll_month_start,
                "end_date": payroll_month_end,
            },
            {
                "company": companies[company_key],
                "payroll_period": setup["period"],
                "payroll_frequency": "Monthly",
                "posting_date": today(),
                "start_date": payroll_month_start,
                "end_date": payroll_month_end,
                "payment_date": today(),
            },
        )
        if entry.status == "Draft":
            entry.calculate_salary_days()
            entry.reload()
        if entry.status == "Calculated":
            entry.generate_salary_slips()
            entry.reload()
        if entry.status == "Generated":
            entry.submit_payroll()
            entry.reload()
        payroll_entries.append(entry.name)

    return {
        "payroll_month": f"{payroll_month_start} to {payroll_month_end}",
        "setups": setups,
        "assignments": assignments,
        "profiles": profiles,
        "leaves": leaves,
        "comp_off_request": comp_off_request,
        "payroll_entries": payroll_entries,
        "salary_slips": frappe.get_all(
            "Salary Slip HRO",
            filters={"payroll_entry": ["in", payroll_entries]},
            pluck="name",
            limit_page_length=0,
        ),
    }


def _salary_component(company, label, component_type, abbr, **settings):
    values = {
        "component_name": label,
        "company": company,
        "component_type": component_type,
        "abbr": abbr,
        "description": "Fictional salary component created for the SR HRMS demo.",
    }
    values.update(settings)
    return _ensure_doc("Salary Component HRO", {"company": company, "component_name": label}, values)


def _close_demo_attendance_periods(companies, start_date, end_date):
    for company in companies.values():
        period = _ensure_doc(
            "Attendance Period HRO",
            {"company": company, "from_date": start_date, "to_date": end_date},
            {
                "period_name": f"{company} - {str(start_date)[:7]}",
                "company": company,
                "from_date": start_date,
                "to_date": end_date,
            },
        )
        _ensure_doc(
            "Attendance Processing Log HRO",
            {
                "company": company,
                "from_date": start_date,
                "to_date": end_date,
                "status": "Completed",
            },
            {
                "company": company,
                "from_date": start_date,
                "to_date": end_date,
                "trigger_type": "Manual",
                "status": "Completed",
                "started_on": now_datetime(),
                "completed_on": now_datetime(),
                "total_employees": 0,
            },
        )
        if period.status != "Closed":
            period.close_period()


def _create_demo_payroll_attendance(employees, start_date, end_date, lwp_dates, half_day_dates):
    attendance = []
    for employee in employees.values():
        for current_date in _demo_working_dates(employee.name, start_date, end_date):
            date_text = str(current_date)
            if date_text in lwp_dates:
                continue
            status = "Half Day" if date_text in half_day_dates else "Present"
            doc = _ensure_doc(
                "Attendance HRO",
                {"employee": employee.name, "attendance_date": date_text},
                {
                    "employee": employee.name,
                    "attendance_date": date_text,
                    "attendance_status": status,
                    "working_hours": 4 if status == "Half Day" else 8,
                    "source": "Manual",
                    "processing_status": "Processed",
                    "remarks": "Fictional attendance for payroll demo.",
                },
            )
            attendance.append(doc.name)
    return attendance


def _create_payroll_leave_examples(companies, employees, lwp_date, half_day):
    acme = companies["acme"]
    unpaid_leave = frappe.db.get_value(
        "Leave Type HRO", {"company": acme, "leave_type_name": "Leave Without Pay"}, "name"
    )
    casual_leave = frappe.db.get_value(
        "Leave Type HRO", {"company": acme, "leave_type_name": "Casual Leave"}, "name"
    )
    leaves = []
    lwp = _ensure_doc(
        "Leave Application HRO",
        {"employee": employees["vivek"].name, "reason": "Demo payroll unpaid leave."},
        {
            "employee": employees["vivek"].name,
            "leave_type": unpaid_leave,
            "from_date": lwp_date,
            "to_date": lwp_date,
            "reason": "Demo payroll unpaid leave.",
        },
    )
    if lwp.status == "Draft":
        lwp.submit_for_approval()
    if lwp.status == "Pending Approval":
        lwp.approve("Approved fictional unpaid leave for payroll demo.")
    leaves.append(lwp.name)

    paid = _ensure_doc(
        "Leave Application HRO",
        {"employee": employees["rohan"].name, "reason": "Demo payroll half-day paid leave."},
        {
            "employee": employees["rohan"].name,
            "leave_type": casual_leave,
            "from_date": half_day,
            "to_date": half_day,
            "half_day": 1,
            "half_day_date": half_day,
            "reason": "Demo payroll half-day paid leave.",
        },
    )
    if paid.status == "Draft":
        paid.submit_for_approval()
    if paid.status == "Pending Approval":
        paid.approve("Approved fictional half-day leave for payroll demo.")
    leaves.append(paid.name)
    return leaves


def _create_payroll_comp_off_example(employee, work_date):
    request = _ensure_doc(
        "Comp Off Request HRO",
        {"employee": employee, "work_date": work_date},
        {
            "employee": employee,
            "work_date": work_date,
            "comp_off_days": 1,
            "reason": "Worked on weekly off for a fictional release support activity.",
        },
    )
    if request.status == "Draft":
        request.submit_for_approval()
    if request.status == "Pending Approval":
        request.approve("Approved fictional weekly off work for comp-off demo.")
    return request.name


def _demo_working_dates(employee, start_date, end_date):
    employee_dates = frappe.db.get_value(
        "Employee HRO",
        employee,
        ["current_company_joining_date", "original_joining_date"],
        as_dict=True,
    )
    if employee_dates:
        joining_date = employee_dates.current_company_joining_date or employee_dates.original_joining_date
        if joining_date:
            start_date = max(getdate(start_date), getdate(joining_date))

    if getdate(start_date) > getdate(end_date):
        return []

    schedule = _demo_active_schedule(employee, start_date, end_date)
    if not schedule:
        return []
    working_days = {
        row.day_of_week for row in schedule.schedule_days if row.cycle_week_number == 1 and row.is_working_day
    }
    return [
        current for current in _iter_dates(start_date, end_date) if current.strftime("%A") in working_days
    ]


def _first_working_day(employee, start_date, end_date, offset=0):
    dates = _demo_working_dates(employee, start_date, end_date)
    return dates[min(offset, len(dates) - 1)]


def _first_weekly_off(employee, start_date, end_date):
    schedule = _demo_active_schedule(employee, start_date, end_date)
    working_days = {
        row.day_of_week for row in schedule.schedule_days if row.cycle_week_number == 1 and row.is_working_day
    }
    for current in _iter_dates(start_date, end_date):
        if current.strftime("%A") not in working_days:
            return current
    return start_date


def _demo_active_schedule(employee, start_date, end_date):
    assignment = frappe.get_all(
        "Work Schedule Assignment HRO",
        filters={
            "employee": employee,
            "status": "Active",
            "from_date": ["<=", end_date],
        },
        fields=["work_schedule", "to_date"],
        order_by="from_date desc",
        limit_page_length=0,
    )
    for row in assignment:
        if not row.to_date or getdate(row.to_date) >= getdate(start_date):
            return frappe.get_doc("Work Schedule HRO", row.work_schedule)
    return None


def _iter_dates(start_date, end_date):
    current = getdate(start_date)
    end = getdate(end_date)
    while current <= end:
        yield current
        current = add_days(current, 1)


def _work_schedule(company, label, shift_type, holiday_list, working_days):
    return _ensure_doc(
        "Work Schedule HRO",
        {"company": company, "schedule_name": label},
        {
            "schedule_name": label,
            "company": company,
            "schedule_type": "Weekly",
            "cycle_length_weeks": 1,
            "default_shift_type": shift_type,
            "holiday_list": holiday_list,
            "schedule_days": [
                {
                    "cycle_week_number": 1,
                    "day_of_week": day,
                    "is_working_day": int(day in working_days),
                    "shift_type": shift_type if day in working_days else None,
                    "expected_working_hours": 8 if day in working_days else 0,
                }
                for day in (
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                    "Saturday",
                    "Sunday",
                )
            ],
        },
    )


def _ensure_doc(doctype, filters, values):
    name = frappe.db.get_value(doctype, filters, "name")
    if name:
        return frappe.get_doc(doctype, name)
    return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def _department(company, label, parent=None, is_group=0):
    return _ensure_doc(
        "Department HRO",
        {"company": company, "department_name": label},
        {
            "department_name": label,
            "company": company,
            "parent_department": parent,
            "is_group": is_group,
            "description": "Fictional department created for the SR HRMS demo.",
        },
    )


def _master(doctype, company, label_field, label):
    return _ensure_doc(
        doctype,
        {"company": company, label_field: label},
        {
            label_field: label,
            "company": company,
            "description": "Fictional master record created for the SR HRMS demo.",
        },
    )


def _work_location(company, label, location_type, city, state, pin_code):
    return _ensure_doc(
        "Work Location HRO",
        {"company": company, "location_name": label},
        {
            "location_name": label,
            "company": company,
            "location_type": location_type,
            "address_line_1": "Demo business address",
            "city": city,
            "state": state,
            "pin_code": pin_code,
            "country": "India",
            "time_zone": "Asia/Kolkata",
        },
    )


def _grade(company, label, rank):
    return _ensure_doc(
        "Employee Grade HRO",
        {"company": company, "grade_name": label},
        {
            "grade_name": label,
            "company": company,
            "rank": rank,
            "description": "Fictional grade created for the SR HRMS demo.",
        },
    )


def _ensure_user(email, first_name, last_name, role):
    if not frappe.db.exists("User", email):
        user = frappe.get_doc(
            {
                "doctype": "User",
                "email": email,
                "first_name": first_name,
                "last_name": last_name,
                "enabled": 1,
                "send_welcome_email": 0,
                "user_type": "System User",
                "new_password": DEMO_PASSWORD,
                "roles": [{"role": role}],
            }
        )
        user.insert(ignore_permissions=True)
    elif role not in frappe.get_roles(email):
        user = frappe.get_doc("User", email)
        user.append("roles", {"role": role})
        user.save(ignore_permissions=True)
    return email


def _ensure_company_permission(user, company):
    if frappe.db.exists("User Permission", {"user": user, "allow": "Company HRO"}):
        return
    frappe.get_doc(
        {
            "doctype": "User Permission",
            "user": user,
            "allow": "Company HRO",
            "for_value": company,
            "apply_to_all_doctypes": 1,
            "is_default": 1,
        }
    ).insert(ignore_permissions=True)


def _employee(personal_email, values):
    existing = frappe.db.get_value("Employee HRO", {"personal_email": personal_email}, "name")
    if existing:
        return frappe.get_doc("Employee HRO", existing)
    return frappe.get_doc({"doctype": "Employee HRO", "personal_email": personal_email, **values}).insert(
        ignore_permissions=True
    )


def _private_file(employee_name, file_name, content):
    existing = frappe.db.get_value(
        "File",
        {
            "attached_to_doctype": "Employee HRO",
            "attached_to_name": employee_name,
            "file_name": file_name,
            "is_private": 1,
        },
        "file_url",
    )
    if existing:
        return existing
    return save_file(file_name, content, "Employee HRO", employee_name, is_private=1).file_url


def _demo_counts():
    doctypes = (
        "Company HRO",
        "Department HRO",
        "Designation HRO",
        "Work Location HRO",
        "Employment Type HRO",
        "Employee Grade HRO",
        "Employee HRO",
        "Employee Address HRO",
        "Employee Emergency Contact HRO",
        "Employee Dependent HRO",
        "Employee Education HRO",
        "Employee Previous Experience HRO",
        "Employee Document HRO",
        "Employee Company History HRO",
        "Employee Company Transfer HRO",
        "Employee Profile Change Request HRO",
        "Attendance Policy HRO",
        "Work Schedule HRO",
        "Work Schedule Day HRO",
        "Work Schedule Assignment HRO",
        "Shift Type HRO",
        "Shift Assignment HRO",
        "Holiday List HRO",
        "Holiday HRO",
        "Employee Checkin HRO",
        "Attendance HRO",
        "Attendance Regularization HRO",
        "Attendance Request HRO",
        "Attendance Period HRO",
        "Attendance Processing Log HRO",
        "Attendance Processing Error HRO",
        "Attendance Device HRO",
        "Employee Biometric Mapping HRO",
        "Device Sync Log HRO",
        "Device Sync Error HRO",
        "Leave Type HRO",
        "Leave Policy HRO",
        "Leave Policy Detail HRO",
        "Leave Period HRO",
        "Leave Policy Assignment HRO",
        "Leave Allocation HRO",
        "Leave Application HRO",
        "Leave Ledger Entry HRO",
        "Leave Balance Adjustment HRO",
        "Salary Component HRO",
        "Salary Structure HRO",
        "Salary Structure Component HRO",
        "Salary Structure Assignment HRO",
        "Employee Payroll Profile HRO",
        "Payroll Period HRO",
        "Payroll Entry HRO",
        "Payroll Employee Detail HRO",
        "Salary Slip HRO",
        "Salary Slip Component HRO",
        "Comp Off Request HRO",
        "Comp Off Ledger Entry HRO",
    )
    return {doctype: frappe.db.count(doctype) for doctype in doctypes}
