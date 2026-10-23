// Retain each existing parent form's grid layout on shared native Salary Detail.
(() => {
 const layouts = {
  "Salary Structure": {
    "salary_component": {
      "in_list_view": 1,
      "read_only": 0
    },
    "component_type": {
      "in_list_view": 0,
      "read_only": 0
    },
    "rule_mode": {
      "in_list_view": 1,
      "read_only": 0
    },
    "amount": {
      "in_list_view": 1,
      "read_only": 0
    },
    "formula": {
      "in_list_view": 1,
      "read_only": 0
    },
    "depends_on_payment_days": {
      "in_list_view": 0,
      "read_only": 0
    },
    "is_taxable": {
      "in_list_view": 0,
      "read_only": 0
    }
  },
  "Salary Slip": {
    "salary_component": {
      "in_list_view": 1,
      "read_only": 0
    },
    "component_name": {
      "in_list_view": 1,
      "read_only": 1
    },
    "component_type": {
      "in_list_view": 1,
      "read_only": 1
    },
    "payroll_category": {
      "in_list_view": 0,
      "read_only": 1
    },
    "payroll_rule": {
      "in_list_view": 0,
      "read_only": 1
    },
    "monthly_amount": {
      "in_list_view": 0,
      "read_only": 1
    },
    "amount": {
      "in_list_view": 1,
      "read_only": 1
    },
    "formula": {
      "in_list_view": 0,
      "read_only": 1
    },
    "depends_on_payment_days": {
      "in_list_view": 0,
      "read_only": 1
    },
    "is_taxable": {
      "in_list_view": 0,
      "read_only": 1
    },
    "affects_gross": {
      "in_list_view": 0,
      "read_only": 1
    },
    "affects_net_pay": {
      "in_list_view": 0,
      "read_only": 1
    },
    "affects_ctc": {
      "in_list_view": 0,
      "read_only": 1
    },
    "calculation_explanation": {
      "in_list_view": 0,
      "read_only": 1
    },
    "rule_snapshot": {
      "in_list_view": 0,
      "read_only": 1
    },
    "holiday_work_request": {
      "in_list_view": 0,
      "read_only": 1
    },
    "leave_settlement": {
      "in_list_view": 0,
      "read_only": 1
    }
  }
};
 frappe.provide('sr_hrms');
 sr_hrms.setup_salary_detail_grid = function(frm) {
   const layout = layouts[frm.doctype];
   if (!layout) return;
   for (const field of ['earnings','deductions']) {
    const grid=frm.fields_dict[field]?.grid;
    if (!grid || grid.doctype !== 'Salary Detail') continue;
    for (const df of grid.docfields) {
     const spec=layout[df.fieldname];
     grid.update_docfield_property(df.fieldname,'hidden',spec ? 0 : 1);
     grid.update_docfield_property(df.fieldname,'in_list_view',spec?.in_list_view || 0);
     if(spec) grid.update_docfield_property(df.fieldname,'read_only',spec.read_only);
     // Managed structures use formula text directly; the native hidden
     // amount_based_on_formula checkbox must not hide their editor.
     if (frm.doctype === 'Salary Structure' && ['formula','amount'].includes(df.fieldname)) {
      grid.update_docfield_property(df.fieldname,'depends_on',null);
     }
     if (frm.doctype === 'Salary Structure' && spec?.in_list_view) {
      grid.update_docfield_property(df.fieldname,'columns',{
       salary_component:3, rule_mode:2, amount:2, formula:3
      }[df.fieldname] || 2);
     }
    }
    grid.reset_grid();
   }
 };
})();
