"""Template-scoped fields for employment letters, stored in the signed snapshot."""
import re
from datetime import date
from decimal import Decimal

import frappe


TYPES = ("Text", "Number", "Date", "Dropdown", "Currency", "Yes/No")
SOURCES = ("employee_name", "employee_id", "company", "designation", "department",
           "employment_type", "work_location", "joining_date")


def text(value, limit):
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        frappe.throw("Use a single text or numeric value.")
    value = str(value).strip()
    if len(value) > limit or re.search(r"[\x00-\x1f]", value):
        frappe.throw(f"Use one line of up to {limit} characters.")
    return value


def checked_value(field, raw):
    value = text(raw, 500)
    if not value:
        return ""
    kind = field["type"]
    if kind in ("Number", "Currency"):
        if not re.fullmatch(r"-?\d{1,14}(?:\.\d{1,6})?", value):
            frappe.throw("Enter a valid number without separators.")
        if kind == "Currency":
            if len(value.partition(".")[2]) > 2:
                frappe.throw("Currency allows up to two decimal places.")
            return format(Decimal(value), ".2f")
    if kind == "Date":
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError()
        except ValueError:
            frappe.throw("Use a valid date in YYYY-MM-DD format.")
    if kind == "Dropdown" and value not in field["choices"]:
        frappe.throw("Select an available dropdown option.")
    if kind == "Yes/No" and value not in ("Yes", "No"):
        frappe.throw("Select Yes or No.")
    return value


def configuration(values, previous):
    fields = values.get("letter_fields", previous.get("letter_fields", []))
    if not isinstance(fields, list) or len(fields) > 40:
        frappe.throw("Use up to 40 custom fields per template.")
    normalized, keys, labels = [], set(), set()
    for row in fields:
        if not isinstance(row, dict):
            frappe.throw("Invalid custom field.")
        key, label = text(row.get("key"), 60), text(row.get("label"), 80)
        kind = row.get("type")
        if not re.fullmatch(r"cf_[a-z][a-z0-9_]*", key) or key in keys:
            frappe.throw("Custom field keys must be unique and start with cf_ followed by a letter.")
        if not label or label.casefold() in labels or kind not in TYPES:
            frappe.throw("Use a unique label and a supported field type.")
        keys.add(key)
        labels.add(label.casefold())
        field = dict(key=key, label=label, type=kind, required=row.get("required") in (1, "1"),
                     hidden=row.get("hidden") in (1, "1"))
        source = row.get("source")
        if source:
            if source not in SOURCES or kind != ("Date" if source == "joining_date" else "Text"):
                frappe.throw("Choose an employee field matching the field type.")
            field["source"] = source
        if kind == "Dropdown":
            options = row.get("choices")
            if not isinstance(options, list) or not 1 <= len(options) <= 100:
                frappe.throw("Provide 1 to 100 dropdown options.")
            choices = [text(option, 100) for option in options]
            if not all(choices) or len(set(x.casefold() for x in choices)) != len(choices):
                frappe.throw("Dropdown choices must be unique and non-empty.")
            field["choices"] = choices
        if kind == "Currency":
            currency = text(row.get("currency") or "INR", 3).upper()
            if not re.fullmatch("[A-Z]{3}", currency) or not frappe.db.exists("Currency", currency):
                frappe.throw("Choose a valid currency code.")
            field["currency"] = currency
        field["default"] = checked_value(field, row.get("default"))
        normalized.append(field)
    config = {"letter_fields": normalized} if normalized else {}
    for key, choices in (("signature_position", ("Left", "Center", "Right")),
                         ("signature_section", ("Default", "Letter", "Last section"))):
        setting = values.get(key, previous.get(key)) or choices[0]
        if setting not in choices:
            frappe.throw("Choose a valid signature position and section.")
        # Omit default settings so legacy template comparisons stay identical.
        if setting != choices[0]:
            config[key] = setting
    return config


def populate(template, values, submitted, defaults):
    for field in template.get("letter_fields", []):
        if field["hidden"]:
            continue
        key = field["key"]
        fallback = defaults.get(field.get("source")) or field["default"]
        values[key] = checked_value(field, submitted.get(key, fallback))


def display(field, value):
    if value and field["type"] == "Currency":
        return field["currency"] + " " + value
    return value


def decorate(soup, details):
    template = details["template_snapshot"]
    first = soup.select_one(".sheet")
    if first is None:
        return
    wording = template["body"] + "\n" + (template.get("policies") or "")
    placed = set(re.findall(r"{{\s*(\w+)\s*}}", wording))
    table = soup.new_tag("table", attrs={"class": "terms-table custom-terms"})
    for field in template.get("letter_fields", []):
        key = field["key"]
        if field["hidden"] or key in placed:
            continue
        value = details["values"].get(key, "")
        if not value and not field["required"]:
            continue
        tr = soup.new_tag("tr")
        th, td = soup.new_tag("th"), soup.new_tag("td")
        th.string = field["label"]
        td.string = display(field, value) or "[" + field["label"] + "]"
        tr.extend([th, td])
        table.append(tr)
    if table.contents:
        anchor = first.select_one(".acceptance, .signatures, footer")
        if anchor:
            anchor.insert_before(table)
        else:
            first.append(table)
    signature = soup.select_one(".signatures")
    if not signature:
        return
    section = template.get("signature_section")
    if section:
        target = first if section == "Letter" else soup.select(".sheet")[-1]
        footer = target.select_one("footer")
        if footer:
            footer.insert_before(signature.extract())
        else:
            target.append(signature.extract())
    position = template.get("signature_position")
    cells = signature.select("td")
    if len(cells) == 2 and position in ("Center", "Right"):
        company, employee = cells
        if position == "Right":
            signature.tr.append(company.extract())
        else:
            row = soup.new_tag("tr")
            row.append(employee.extract())
            signature.append(row)
            employee["style"] = "width:100%;text-align:center;padding:16px 0 0"
        company["style"] = ("text-align:" + position.lower() + ";padding-right:0;" +
                            ("width:100%;" if position == "Center" else ""))
        image = company.find("img")
        if image:
            image["style"] = image.get("style", "") + ";margin-left:auto;margin-right:" + (
                "auto" if position == "Center" else "0")
    signature["style"] = "page-break-inside:avoid;break-inside:avoid"
