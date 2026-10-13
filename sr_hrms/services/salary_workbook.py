"""Presentation of saved salary results; no payroll calculation occurs here."""
from io import BytesIO
from math import ceil


def build_workbook(rows, details, entry, source_headers):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)
    records = [dict(zip(source_headers, row)) for row in rows]
    identity = ['Emp ID', 'Employee HRO Name']
    summary = identity + ['Net Payable', 'Earned Basic', 'Earned HRA', 'Earned Other Allowances',
        'Holiday HRO / Leave Pay', 'Bonus', 'Other Earnings / Arrears', 'Gross Earnings',
        'Net Additions', 'Employee HRO PF', 'TDS', 'Loan Recovery', 'Other Deductions', 'Total Deductions']
    for record in records:
        record['Holiday HRO / Leave Pay'] = record['Holiday HRO / Weekly-off Extra Pay'] + record['Leave Encashment']
        record['Other Earnings / Arrears'] = record['Other Earnings'] + record['Arrears']
        record['Net Additions'] = record['Reimbursements / Other Net Additions']

    def table(name, headers, values, widths, money=(), days=(), total=False):
        sheet = book.create_sheet(name)
        sheet.sheet_view.showGridLines = False
        sheet.sheet_view.zoomScale = 85
        # A:B are frozen identities. No merged cell crosses this boundary.
        sheet.merge_cells('A1:B1')
        sheet['A1'] = name
        sheet['A1'].font = Font(name='Calibri', size=16, bold=True, color='17365D')
        sheet.row_dimensions[1].height = 30
        sheet.merge_cells('A2:B2')
        sheet['A2'] = f'{entry.start_date} to {entry.end_date}' if entry else 'Saved payroll results'
        sheet.merge_cells(start_row=2, start_column=3, end_row=2, end_column=len(headers))
        sheet.cell(2, 3, f'{entry.company} | {entry.currency} | {entry.status} | {entry.name}'
                   if entry else 'Amounts in payroll currency')
        for col, (label, width) in enumerate(zip(headers, widths), 1):
            sheet.column_dimensions[get_column_letter(col)].width = width
            cell = sheet.cell(4, col, label)
            cell.fill = PatternFill('solid', fgColor='17365D')
            cell.font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
            cell.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')
        sheet.row_dimensions[4].height = 42
        for row_index, values_row in enumerate(values, 5):
            height = 25
            for col, value in enumerate(values_row, 1):
                cell = sheet.cell(row_index, col, value)
                cell.font = Font(name='Calibri', size=11)
                cell.alignment = Alignment(vertical='center', wrap_text=True)
                if row_index % 2:
                    cell.fill = PatternFill('solid', fgColor='F2F5F9')
                if isinstance(value, str):
                    cell.data_type = 's'
                    cell.number_format = '@'
                    cell.alignment = Alignment(vertical='center', horizontal='left', wrap_text=True)
                    height = max(height, 15 * ceil(len(value) / max(widths[col - 1] - 2, 1)) + 6)
                elif headers[col - 1] == 'Date of Joining':
                    cell.number_format = 'dd-mmm-yyyy'
                elif headers[col - 1] in money:
                    cell.number_format = '#,##0.00'
                elif headers[col - 1] in days:
                    cell.number_format = '0.00'
                if headers[col - 1] == 'Net Payable':
                    cell.fill = PatternFill('solid', fgColor='E2F0D9')
                    cell.font = Font(name='Calibri', size=11, bold=True, color='24532A')
            sheet.row_dimensions[row_index].height = height
        last = 4 + len(values)
        sheet.auto_filter.ref = f'A4:{get_column_letter(len(headers))}{last}'
        sheet.freeze_panes = 'C5'
        if total:
            sheet.cell(last + 1, 2, 'TOTAL')
            for col, label in enumerate(headers, 1):
                if label in money:
                    sheet.cell(last + 1, col, round(sum(row[col - 1] or 0 for row in values), 2))
                    sheet.cell(last + 1, col).number_format = '#,##0.00'
                sheet.cell(last + 1, col).font = Font(name='Calibri', size=11, bold=True)
                sheet.cell(last + 1, col).fill = PatternFill('solid', fgColor='D9E2F3')
            sheet.row_dimensions[last + 1].height = 26
        sheet.print_title_rows = '1:4'
        sheet.print_area = f'A1:{get_column_letter(len(headers))}{sheet.max_row}'
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = 'landscape'
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A3 if len(headers) > 12 else sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        return sheet

    def project(headers):
        return [[record.get(label) for label in headers] for record in records]

    table('Salary Register', summary, project(summary), [19, 25, 17] + [15] * 13,
          money=summary[2:], total=True)
    attendance = identity + ['Monthly Gross', 'Monthly Basic', 'Monthly HRA', 'Monthly Other Allowances',
        'Month Days', 'Paid Leave Days', 'Unpaid Days', 'Payable Days', 'Comp-off Earned (Days)',
        'Comp-off Used (Days)', 'Comp-off Balance (Days)', 'Holiday HRO / Weekly-off Extra Pay',
        'Leave Encashment', 'Arrears', 'Employer PF (Informational)']
    money = attendance[2:6] + attendance[13:]
    table('Salary & Attendance HRO', attendance, project(attendance), [19, 25] + [17] * 15,
          money=money, days=attendance[6:13], total=True)
    bank = identity + ['Designation HRO', 'Date of Joining', 'Bank Name', 'Bank Account No.',
                       'IFSC Code', 'UAN', 'Net Payable', 'Salary Slip HRO']
    table('Bank Details', bank, project(bank), [19, 25, 24, 17, 24, 25, 18, 22, 18, 22],
          money=['Net Payable'], total=True)
    # Show the actual component amount and a human-readable explanation; omit misleading nominal PF/TDS.
    detail_headers = identity + ['Section', 'Component', 'Amount', 'Calculation', 'Source Record', 'Salary Slip HRO']
    detail_values = [[r[0], r[1], r[3], r[4], r[7], r[11], r[10], r[2]] for r in details or []]
    sheet = table('Component Details', detail_headers, detail_values,
                  [19, 25, 15, 30, 18, 78, 24, 22], money=['Amount'])
    notes = [
        'Net payable = gross earnings + net additions - total deductions. Employer PF is informational, not a second employee deduction.',
        'Holiday HRO / Leave Pay includes approved weekly-off or holiday cash benefits and leave encashment. Salary & Attendance HRO separates these amounts.',
        'Comp-off leave is shown in days and is not cash pay. Earned salary already includes attendance proration; do not deduct unpaid days twice.',
        'Figures are a saved payroll snapshot, not an editable payroll calculator. Mixed-structure monthly components are blank; the earned components remain listed.',
        'Bank information reflects the employee record at download time. Blank bank details must be completed before making payments.',
    ]
    start = sheet.max_row + 3
    sheet.cell(start, 1, 'Reading this workbook').font = Font(name='Calibri', size=11, bold=True)
    for index, note in enumerate(notes, start + 1):
        sheet.merge_cells(start_row=index, start_column=3, end_row=index, end_column=8)
        cell = sheet.cell(index, 3, note)
        cell.font = Font(name='Calibri', size=10)
        cell.alignment = Alignment(wrap_text=True, vertical='center')
        sheet.row_dimensions[index].height = 36
    sheet.print_area = f'A1:H{sheet.max_row}'
    result = BytesIO()
    book.save(result)
    return result.getvalue()
