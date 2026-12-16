frappe.pages['letterhead-studio'].on_page_load=function(wrapper){
 const page=frappe.ui.make_app_page({parent:wrapper,title:'Letterheads',single_column:true});
 const api=async(method,args={})=>(await frappe.call({method:'sr_hrms.services.letterheads.'+method,args})).message;
 const esc=x=>frappe.utils.escape_html(String(x||''));
 const root=$('<div style="padding:24px;max-width:1400px;margin:auto">').appendTo(page.main);
 $('<style>.lh-editor .modal-dialog{max-width:1400px;width:95vw}.lh-editor .modal-body{display:grid;grid-template-columns:minmax(280px,1fr) minmax(400px,1.3fr);gap:24px;max-height:78vh;overflow:auto}.lh-editor .modal-body>.lh-preview-pane{position:sticky;top:0;align-self:start;margin-top:0!important}.lh-editor .modal-body>.form-layout{min-width:0}@media(max-width:850px){.lh-editor .modal-body{display:block}.lh-editor .modal-body>.lh-preview-pane{position:static}}</style>').appendTo(page.main);
 let info,seq=0;
 let showDisabled = false;
 async function home(){
   info = await api('listing');
   render();
 }
 function render(){
   const disabledCount = info.items.filter(row => row.disabled).length;
   const visible = info.items.filter(row => !row.disabled || showDisabled);
   const cards = visible.map(row => {
     const name = esc(row.name);
     const protectedHead = row.site_default || row.default || !row.company;
     const remove = info.can_delete && !protectedHead
       ? `<button class="btn btn-danger btn-sm" data-delete="${name}">Delete</button>` : '';
     const color = /^#[a-f0-9]{6}$/i.test(row.color) ? row.color : '#245969';
     return `<section style="padding:20px;border:1px solid #dce4ec;border-top:5px solid ${color};border-radius:8px">
       <h3>${esc(row.brand)}</h3><p>${name}</p><p>${esc(row.legal_name)}</p>
       <p>${esc(row.company || 'Company not assigned')}${row.default?' · HRMS default':''}${row.site_default?' · ERP default':''}${row.disabled?' · Disabled':''}</p>
       <p><button class="btn btn-default btn-sm" data-edit="${name}">Configure &amp; preview</button>
       <button class="btn btn-default btn-sm" data-copy="${name}">Duplicate</button> ${remove}</p>
     </section>`;
   });
   root.html(`<h2>Company letterheads</h2>
     <p>Upload a full-page image or design a letterhead. Issued letters retain their saved branding.</p>
     <button class="btn btn-primary" data-new>New letterhead</button>
     ${disabledCount ? `<button class="btn btn-default" data-disabled>${showDisabled?'Hide':'Show'} disabled (${disabledCount})</button>` : ''}
     <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px;margin-top:24px">
       ${cards.join('') || '<p>No active letterheads for this company.</p>'}
     </div>`);
 }
 root.on('click','[data-disabled]',()=>{showDisabled=!showDisabled;render();});
 root.on('click','[data-delete]',event=>{
   const row=info.items.find(item=>item.name===event.currentTarget.dataset.delete);
   if (!row || !info.can_delete) return;
   frappe.confirm(`Delete <b>${esc(row.name)}</b> from ${esc(info.company)}? Only unused letterheads can be deleted.`,async()=>{
     await api('remove',{name:row.name,modified:row.modified});
     await home();
     frappe.show_alert({message:'Letterhead deleted',indicator:'green'});
   });
 });
 function edit(row={},copy=false){
   const current=Object.assign({style:'classic',color:'#245969',opacity:6,margin:20,header_height:30,
     footer_height:30,watermark:1,repeat:1},row,{company:info.company});
   if(copy){current.name+=' - copy';current.default=0;current.disabled=0;delete current.modified;}
 const fields=[{fieldname:'name',fieldtype:'Data',label:'Template name',reqd:1,read_only:!!row.name&&!copy},{fieldname:'brand',fieldtype:'Data',label:'Brand name',reqd:1},{fieldname:'legal_name',fieldtype:'Data',label:'Legal company name',reqd:1},{fieldname:'company',fieldtype:'Data',label:'Company',read_only:1},{fieldname:'style',fieldtype:'Select',label:'Design',options:info.designs,reqd:1},{fieldname:'color',fieldtype:'Color',label:'Brand colour'},{fieldname:'address',fieldtype:'Small Text',label:'Registered / corporate address'},...['cin','email','phone','website'].map(k=>({fieldname:k,fieldtype:'Data',label:frappe.model.unscrub(k)})),{fieldtype:'Section Break',label:'Full-page letterhead'},{fieldtype:'HTML',options:'<label>Upload letterhead (PNG/JPEG, maximum 3 MB)<input class="lh-background" type="file" accept="image/png,image/jpeg"></label>'},{fieldname:'background',fieldtype:'Long Text',hidden:1},{fieldtype:'Section Break',label:'Logo and page layout'},{fieldtype:'HTML',options:'<label>Original logo (PNG/JPEG, maximum 500 KB)<input class="lh-logo" type="file" accept="image/png,image/jpeg"></label><button type="button" class="btn btn-default lh-remove">Remove logo</button>'},{fieldname:'logo',fieldtype:'Long Text',hidden:1},...['margin','header_height','footer_height','opacity'].map(k=>({fieldname:k,fieldtype:'Int',label:({margin:'Side margins (mm)',header_height:'Header artwork height (mm; 12 mm text gap added)',footer_height:'Footer artwork height (mm; 12 mm text gap added)',opacity:'Watermark opacity (%)'})[k]})),...['watermark','repeat','default','disabled'].map(k=>({fieldname:k,fieldtype:'Check',label:({watermark:'Show watermark',repeat:'Repeat branding on every PDF page',default:'HRMS default for this company',disabled:'Disable this letterhead'})[k]}))];
 fields.forEach(f=>{if(f.fieldname)f.default=current[f.fieldname];});
 const d=new frappe.ui.Dialog({title:'Configure letterhead',size:'extra-large',fields,primary_action_label:'Save letterhead',primary_action:async v=>{await api('save',{values:v,name:copy?null:row.name,modified:copy?null:row.modified});d.hide();await home();frappe.show_alert({message:'Letterhead saved',indicator:'green'});}});
 d.$wrapper.addClass('lh-editor');d.show();const pane=$('<div class="lh-preview-pane" style="margin-top:24px;border-top:1px solid #ddd;padding-top:16px"><h3>Live preview</h3><p class="lh-state"></p><iframe title="Letterhead preview" sandbox="" style="width:100%;height:650px;border:1px solid #ddd;background:#eee"></iframe></div>').appendTo(d.$wrapper.find('.modal-body'));
 const pdf=$('<button type="button" class="btn btn-default">Preview print PDF</button>').insertBefore(pane.find('iframe'));
 // Submit PDF preview via a form to avoid putting embedded logo data in a URL.
 pdf.off('click').on('click',()=>{const v=d.get_values();if(!v)return;const form=$('<form method="POST" target="_blank" action="/api/method/sr_hrms.services.letterheads.preview_pdf">').appendTo(document.body);[['values',JSON.stringify(v)],['csrf_token',frappe.csrf_token]].forEach(([name,value])=>$('<input type="hidden">').attr('name',name).val(value).appendTo(form));form[0].submit();form.remove();});
 d.fields_dict.style.df.onchange=async()=>{
   if(d.get_value('style')!=='uploaded' && d.get_value('background')) await d.set_value('background','');
   refresh();
 };
 let timer;async function refresh(){const token=++seq;const v={};fields.forEach(f=>{if(f.fieldname)v[f.fieldname]=d.get_value(f.fieldname);});if(!v.brand||!v.legal_name)return;try{const html=await api('preview',{values:v});if(token!==seq)return;pane.find('iframe')[0].srcdoc=html;pane.find('.lh-state').text('Unsaved preview. Verify spelling, company identity and contact details.');}catch(e){pane.find('.lh-state').text('Check the configuration fields.');}}
 d.$wrapper.on('input change','input,select,textarea',()=>{clearTimeout(timer);timer=setTimeout(refresh,500);});
 d.$wrapper.on('change','.lh-background',e=>{const f=e.target.files[0];if(!f)return;if(f.size>3000000||!['image/png','image/jpeg'].includes(f.type))return frappe.msgprint('Use PNG/JPEG below 3 MB.');const reader=new FileReader();reader.onload=async()=>{await d.set_value('style','uploaded');await d.set_value('background',reader.result);refresh();};reader.readAsDataURL(f);});
 d.$wrapper.on('change','.lh-logo',e=>{const f=e.target.files[0];if(!f)return;if(f.size>500000||!['image/png','image/jpeg'].includes(f.type))return frappe.msgprint('Use PNG/JPEG below 500 KB.');const reader=new FileReader();reader.onload=()=>{d.set_value('logo',reader.result);refresh();};reader.readAsDataURL(f);});
 d.$wrapper.on('click','.lh-remove',()=>{d.set_value('logo','');refresh();});d.$wrapper.on('hidden.bs.modal',()=>{clearTimeout(timer);seq++;});refresh();
 }
 root.on('click','[data-edit]',e=>edit(info.items.find(r=>r.name===e.currentTarget.dataset.edit)));root.on('click','[data-copy]',e=>edit(info.items.find(r=>r.name===e.currentTarget.dataset.copy),true));root.on('click','[data-new]',()=>edit());home();
};
