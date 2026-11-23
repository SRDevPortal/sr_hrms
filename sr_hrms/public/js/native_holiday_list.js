(() => {
    const settings = frappe.listview_settings['Holiday List'] || {};
    settings.add_fields = [...new Set([...(settings.add_fields || []), 'disabled', 'total_holidays'])];
    settings.hide_name_column = true;
    settings.filters = [['custom_sr_leave_application', 'is', 'not set'], ['custom_sr_leave_calculation_snapshot', '=', 0]];
    settings.get_indicator = doc => doc.disabled
        ? [__('Disabled'), 'gray', 'disabled,=,1']
        : [__('Active'), 'green', 'disabled,=,0'];
    frappe.listview_settings['Holiday List'] = settings;
})();
