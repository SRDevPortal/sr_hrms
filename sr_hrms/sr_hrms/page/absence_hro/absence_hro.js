frappe.pages['absence-hro'].on_page_load = function(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __('Absence'), single_column: true});
    const body = $('<div class="absence-hro-workspace"></div>').appendTo(page.main);
    const esc = frappe.utils.escape_html;
    const api = 'sr_hrms.api.absence.';
    let form, config;
    let offset=0, historyId=0, queueFilters={};
    async function history() {
        const id=++historyId;
        const {message: result} = await frappe.call({method:api+'request_page',args:{...queueFilters,start:offset,page_length:25}});
        if(id!==historyId)return;
        const rows=result.rows;
        const target=body.find('.absence-hro-history');
        target.html(`<div class="absence-hro-history-heading"><div><h3>${config.manager?'Review requests':'Request history'}</h3><p>Pending requests first. Filter dates by request overlap.</p></div><span class="absence-hro-count" role="status">${result.total?offset+1:0} - ${offset+rows.length} of ${result.total}</span></div><div class="absence-queue-filters"></div><div style="overflow-x:auto"><table class="table"><thead><tr><th>Employee</th><th>Category / reason</th><th>Dates</th><th>Status</th><th>Age</th><th>Actions</th></tr></thead><tbody>${rows.map((r,i)=>`<tr><td>${esc(r.employee_name||r.employee)}</td><td><strong>${esc(r.category)}</strong><p>${esc(r.reason||'')}</p></td><td>${esc(frappe.datetime.str_to_user(r.from_date))} - ${esc(frappe.datetime.str_to_user(r.to_date))}</td><td>${esc(r.status)}</td><td>${Number(r.age_days)} days</td><td><a href="/app/${frappe.router.slug(r.doctype)}/${encodeURIComponent(r.name)}">View</a>${config.manager && r.status==='Pending Approval' ? ` <button class="btn btn-xs btn-primary" data-review="approve" data-index="${i}">Approve</button> <button class="btn btn-xs btn-default" data-review="reject" data-index="${i}">Reject</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="6">No requests match these filters.</td></tr>'}</tbody></table></div><div class="absence-queue-paging"><button class="btn btn-default" data-page="previous" ${offset===0?'disabled':''}>Previous</button> <button class="btn btn-default" data-page="next" ${offset+rows.length>=result.total?'disabled':''}>Next</button></div>`);
        const filters=new frappe.ui.FieldGroup({body:target.find('.absence-queue-filters'),fields:[
            {fieldname:'status',label:'Status',fieldtype:'Select',options:['','Draft','Pending Approval','Approved','Rejected','Cancelled'],default:queueFilters.status||''},
            ...(config.manager?[{fieldtype:'Column Break'},{fieldname:'employee',label:'Employee',fieldtype:'Link',options:'Employee',default:queueFilters.employee||'',get_query:()=>({query:'sr_hrms.api.employee_search.search'})}]:[]),
            {fieldtype:'Column Break'},
            {fieldname:'from_date',label:'From date',fieldtype:'Date',default:queueFilters.from_date},
            {fieldtype:'Column Break'},
            {fieldname:'to_date',label:'To date',fieldtype:'Date',default:queueFilters.to_date}
        ]});filters.make();
        $('<button class="btn btn-primary">Apply filters</button>').appendTo(target.find('.absence-queue-filters')).on('click',()=>{queueFilters=filters.get_values()||{};offset=0;history();});
        target.find('[data-page]').on('click',function(){offset=Math.max(0,offset+(this.dataset.page==='next'?25:-25));history();});
        target.find('[data-review]').on('click', function() {
            const row=rows[Number(this.dataset.index)], action=this.dataset.review;
            frappe.prompt({fieldname:'reason',label:'Review notes',fieldtype:'Small Text',reqd:action==='reject'},async values=>{
                await frappe.call({method:api+'review',args:{doctype:row.doctype,name:row.name,action,reason:values.reason},freeze:true});
                offset=0;await history();
            },__('Review request'));
        });
    }
    async function load() {
        config=(await frappe.call(api+'options')).message;
        body.html('<header class="absence-hro-heading"><span>TIME OFF & REQUESTS</span><h2>Plan your absence</h2><p>Request leave, work from home or another absence. Track HR approval below.</p></header><div class="absence-hro-compose"><section class="absence-hro-card absence-hro-new-request"><div class="absence-hro-form-heading"><span class="absence-hro-step">1</span><div><h3>New request</h3><p>Choose the type, dates and a reason.</p></div></div><div class="absence-hro-form"></div><div class="absence-hro-actions"></div></section><aside class="absence-hro-help"><h3>Before you submit</h3><div><strong>Request leave</strong><p>Choose Leave, then select your leave type. Choose Paid, Unpaid or Comp-off explicitly. Apply separately if you need both paid and unpaid days.</p></div><div><strong>Use comp-off</strong><p>Choose Leave &rarr; Comp-off to use earned days. Your balance and next expiry appear in the form.</p></div><div><strong>What happens next?</strong><p>Your request goes to HR. Track the decision in Request history below.</p></div><div class="absence-hro-help-note">Holiday work benefits are processed automatically under company policy.</div></aside></div><section class="absence-hro-card absence-hro-history"></section>');
        const fields=[
            {fieldname:'employee',label:'Employee',fieldtype:'Select',options:config.manager ? [{value:'',label:'Select employee'},...config.employees.map(e=>({value:e.name,label:e.full_name+(e.employee_code?' ('+e.employee_code+')':'')}))] : [{value:config.employee,label:config.employee_name}],reqd:1,default:config.employee,change:()=>update()},
            {fieldname:'category_column',fieldtype:'Column Break'},
            {fieldname:'category',label:'What are you requesting?',fieldtype:'Select',options:[{value:'',label:'Select WFH, Party or Leave'},...config.categories.map(r=>({value:r.label,label:r.label}))],reqd:1,change:()=>update()},
            {fieldname:'leave_type',label:'Leave type',fieldtype:'Select',options:[{value:'',label:'Select leave type'},...config.leave_types.map(t=>({value:t.name,label:t.name===config.comp_off_leave_type?'Comp-off leave':(t.is_leave_without_pay?'Unpaid leave - ':'Paid leave - ')+t.leave_type_name}))],hidden:1,change:()=>update()},
            {fieldname:'comp_off_info',fieldtype:'HTML'},
            {fieldname:'leave_split_info',fieldtype:'HTML'},
            {fieldname:'dates',fieldtype:'Section Break'},
            {fieldname:'from_date',label:'From date',placeholder:'Select start date',fieldtype:'Date',default:frappe.datetime.get_today(),reqd:1,change:()=>update()},
            {fieldname:'date_column',fieldtype:'Column Break'},
            {fieldname:'to_date',label:'To date',placeholder:'Select end date',description:'For one day, use the same start and end date.',fieldtype:'Date',default:frappe.datetime.get_today(),reqd:1,change:()=>update()},
            {fieldname:'details_section',fieldtype:'Section Break'},
            {fieldname:'half_day',label:'Half day',fieldtype:'Check',change:()=>update()},
            {fieldname:'half_day_date',fieldtype:'Data',hidden:1},
            {fieldname:'reason',label:'Reason',placeholder:'For example: Personal appointment in the afternoon.',fieldtype:'Small Text',reqd:1},
            {fieldname:'supporting_document',label:'Supporting document (if required)',fieldtype:'Attach'}
        ];
        form=new frappe.ui.FieldGroup({fields,body:body.find('.absence-hro-form')}); form.make();
        let balanceRequest=0;
        let canSubmit=false;
        function gate(allowed,message='') {
            canSubmit=allowed;
            body.find('.absence-hro-actions button').prop('disabled',!allowed);
            body.find('.absence-hro-submit-help').remove();
            if(message)$('<p class="absence-hro-submit-help" role="status"></p>').text(message).insertBefore(body.find('.absence-hro-actions'));
        }
        function update() {
            if (!form) return;
            const halfSelected=!!form.get_value('half_day');
            const startDate=form.get_value('from_date');
            if(halfSelected && startDate) {
                form.fields_dict.half_day_date.set_value(startDate);
                if(form.get_value('to_date')!==startDate){form.fields_dict.to_date.set_value(startDate);return;}
            }
            form.fields_dict.to_date.df.read_only=halfSelected;
            form.fields_dict.to_date.refresh();
            const row=config.categories.find(r=>r.label===form.get_value('category'));
            const leave=row?.behavior==='Leave';
            gate(!!row && !leave,leave?'Select leave type and dates to check your balance.':'');
            if (!config.categories.length) {
                gate(false, config.manager
                    ? 'No absence categories are enabled. Use Configure categories to enable a Leave category before employees can submit requests.'
                    : 'Absence requests are not configured yet. Ask HR to enable the request categories.');
            }
            form.fields_dict.leave_type.df.hidden=!leave;form.fields_dict.leave_type.df.reqd=leave;form.fields_dict.leave_type.refresh();
            const requestId=++balanceRequest;
            const info=form.fields_dict.comp_off_info.$wrapper;
            info.empty();
            if(leave && form.get_value('leave_type')===config.comp_off_leave_type && form.get_value('employee')) {
                info.html('<div class="absence-hro-balance">Loading comp-off balance...</div>');
                frappe.call({method:api+'comp_off_balance',args:{employee:form.get_value('employee'),as_of_date:form.get_value('from_date')}}).then(({message:b})=>{
                    if(requestId!==balanceRequest)return;
                    info.html(`<div class="absence-hro-balance"><strong>${esc(String(b.balance))} day(s) available</strong><p>${b.next_expiry?'Next expiry: '+esc(frappe.datetime.str_to_user(b.next_expiry)):'No unexpired credits'} | Balance on selected start date</p><small>Oldest eligible credit is used first. HR approval is required.</small></div>`);
                }).catch(()=>{if(requestId===balanceRequest)info.text('Could not load balance. Please retry.');});
            }
            const preview=form.fields_dict.leave_split_info.$wrapper;
            preview.empty();
            if(leave && form.get_value('leave_type') && form.get_value('employee') && form.get_value('from_date') && form.get_value('to_date')) {
                const args={};['employee','leave_type','from_date','to_date','half_day','half_day_date'].forEach(k=>args[k]=form.get_value(k));
                if(args.from_date>args.to_date){
                    gate(false,'End date must be on or after the start date.');
                    return;
                }
                gate(false,'Checking available days...');
                if(args.half_day && !args.half_day_date){gate(false,'Select the From date.');return;}
                frappe.call({method:api+'leave_preview',args}).then(({message:b})=>{
                    if(requestId!==balanceRequest)return;
                    gate(b.eligible && b.total>0,b.eligible?'':'Not enough available days for these dates. Reduce the request or apply separately for unpaid leave.');
                    preview.html(`<div class="absence-hro-balance"><strong>${b.unpaid?esc(String(b.unpaid))+' unpaid day(s)':esc(String(b.paid))+' paid day(s) requested'}</strong><p>${b.unpaid?'These days reduce salary; your paid balance is not used.':esc(String(b.available))+' paid day(s) available. Extra days require a separate unpaid request.'}</p></div>`);
                }).catch(()=>{if(requestId===balanceRequest)gate(false,'Check the selected dates and try again.');});
            }
            const selectedType=config.leave_types.find(t=>t.name===form.get_value('leave_type'));
            const half=!!row?.half_day && (!leave || !selectedType || !!selectedType.allow_half_day);
            form.fields_dict.half_day.df.hidden=false;form.fields_dict.half_day.df.read_only=!half;form.fields_dict.half_day.df.description=half?'Half day applies to the From date. To date stays the same.':row?'This category allows full days only.':'Choose a request category to enable half day.';form.fields_dict.half_day.refresh();
            if(!half && form.get_value('half_day'))form.fields_dict.half_day.set_value(0);
            const selectedHalf=half && !!form.get_value('half_day');
            form.fields_dict.half_day_date.df.hidden=true;form.fields_dict.half_day_date.df.reqd=false;form.fields_dict.half_day_date.refresh();
        }
        async function submit(direct) {
            if(!canSubmit)return;
            const values=form.get_values();if(!values)return;
            values.category=config.categories.find(r=>r.label===values.category)?.name;
            const response=await frappe.call({method:api+'submit',args:{...values,direct},freeze:true});
            frappe.msgprint(direct ? __('Absence approved by HR.') : __('Request sent to HR for approval.'));
            await history();
        }
        $('<button class="btn btn-primary">Send request to HR</button>').appendTo(body.find('.absence-hro-actions')).on('click',()=>submit(0));
        if(config.manager) {
            $('<button class="btn btn-default" style="margin-left:10px">Mark directly as HR</button>').appendTo(body.find('.absence-hro-actions')).on('click',()=>submit(1));
            page.add_inner_button(__('Mark holiday work / credit'),()=>frappe.set_route('comp-off-manager-hro'));
            page.add_inner_button(__('Configure categories'),()=>frappe.set_route('Form','Absence Settings'));
        }
        update();
        offset=0;queueFilters={};
        if(config.manager)body.find('.absence-hro-history').insertAfter(body.find('.absence-hro-heading'));
        await history();
    }
    wrapper.load_absence=load;
};
frappe.pages['absence-hro'].on_page_show = wrapper => wrapper.load_absence();
