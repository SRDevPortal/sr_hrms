frappe.pages['record-management'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('Record Management'), single_column: true});
    const body = $('<div class="p-4">').appendTo(page.main);
    const esc = v => frappe.utils.escape_html(String(v ?? ''));
    const api = 'sr_hrms.services.record_lifecycle.';
    let ready = false, start = 0, serial = 0, busy = false;
    let typeValues = {};
    const selectedType = () => typeValues[type.get_value()] || type.get_value();
    const type = page.add_field({label: __('Record type'), fieldtype: 'Select', fieldname: 'record_type', options: [], change: () => {start=0; load();}});
    const archived = page.add_field({label: __('Archived records'), fieldtype: 'Check', fieldname: 'archived', change: () => {start=0; load();}});
    const search = page.add_field({label: __('Find record'), fieldtype: 'Data', fieldname: 'search', change: () => {start=0; load();}});
    async function load() {
        if (!ready) return;
        const id = ++serial;
        body.text(__('Loading records…'));
        try {
            const {message: data} = await frappe.call({method: api+'overview', args: {doctype: selectedType(), archived: archived.get_value(), start, search:search.get_value()}});
            if (id !== serial) return;
            body.html(`<p>${__('Admin can delete unsubmitted or cancelled records. Submitted records must first be cancelled or reversed; linked records and attachments may block deletion. Other users can delete only permitted unused drafts. Every deletion records who, what, when and why. Shared User accounts are retained.')}</p>
                <div class="table-responsive"><table class="table"><thead><tr><th>${__('Record')}</th><th>${__('Status')}</th><th>${__('Actions')}</th></tr></thead><tbody>${data.rows.map((r,i) => `<tr><td><strong>${esc(r.label || r.name)}</strong><br><small>${esc(r.name)}</small></td><td>${esc(r.status)}</td><td>${r.actions.map(a => `<button class="btn btn-sm ${a==='Delete'?'btn-danger':'btn-default'} mr-2" data-row="${i}" data-action="${esc(a)}">${esc(__(a))}</button>`).join('') || esc(__('Use the record’s workflow'))}</td></tr>`).join('') || `<tr><td colspan="3">${__('No records found.')}</td></tr>`}</tbody></table></div>
                <button class="btn btn-default" data-prev ${start===0?'disabled':''}>${__('Previous')}</button>
                <button class="btn btn-default" data-next ${data.rows.length<25?'disabled':''}>${__('Next')}</button>`);
            body.find('[data-prev]').on('click', () => {start=Math.max(0,start-25);load();});
            body.find('[data-next]').on('click', () => {start+=25;load();});
            body.find('[data-action]').on('click', function() {
                if (busy) return;
                const row=data.rows[Number(this.dataset.row)], action=this.dataset.action, recordType=selectedType();
                frappe.prompt([{fieldname:'reason',fieldtype:'Small Text',label:__('Reason'),reqd:1}], values => {
                    frappe.confirm(action==='Delete' ? __('Permanently delete this record? Its audit history will be retained. Deleting an employee also removes that employee’s own Employee permission links; shared User accounts remain unchanged.') : __(action+' this record?'), async () => {
                        if (busy) return;
                        busy=true; body.find('button').prop('disabled', true);
                        try {
                            await frappe.call({method:api+'act',type:'POST',args:{doctype:recordType,name:row.name,modified:row.modified,action,reason:values.reason}});
                            frappe.show_alert({message:__('Record updated'),indicator:'green'});
                        } finally {busy=false;await load();}
                    });
                }, __(action+' record'), __(action));
            });
        } catch(error) {if(id===serial) body.text(__('Unable to load records. Check access and refresh.'));}
    }
    page.set_primary_action(__('Refresh'), load);
    (async () => {
        const {message: data} = await frappe.call({method:api+'overview'});
        const labels=data.types.map(dt=>data.type_labels?.[dt] || dt);
        typeValues=Object.fromEntries(labels.map((label,i)=>[label,data.types[i]]));
        type.df.options=labels.join('\n');type.refresh();type.set_value(labels[0]);
        if(data.is_admin) {
            page.add_inner_button(__('Deletion permissions'), () => frappe.set_route('Form','Company',data.company));
            page.add_inner_button(__('Audit history'), () => frappe.set_route('List','Record Lifecycle Event'));
        }
        ready=true;await load();
    })();
    wrapper.refresh_records=load;
};
frappe.pages['record-management'].on_page_show = wrapper => wrapper.refresh_records?.();
