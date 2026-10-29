(() => {
  const esc=value=>frappe.utils.escape_html(String(value??''));
  const api=async(method,args)=>(await frappe.call({method:'sr_hrms.services.profile_documents.'+method,args})).message;
  async function open(employee){
    const dialog=new frappe.ui.Dialog({title:'Employee documents',size:'extra-large',fields:[{fieldtype:'HTML',fieldname:'documents'}]});
    const root=dialog.fields_dict.documents.$wrapper;dialog.show();
    const load=async()=>{root.text('Loading documents…');render(await api('overview',{employee}));};
    function render(data){
      root.html('<p>Documents are read-only. HR must request a correction before an employee can replace a file.</p>'+data.documents.map((d,index)=>`<article class="card p-3 mb-3"><h4>${esc(d.label)}</h4><p>${esc(d.filename)} · Version ${d.version} · ${esc(d.status)}</p><small>${esc(d.uploaded_on||'')}</small>${d.reason?`<p>${esc(d.reason)}</p>`:''}<div class="mt-2"><button class="btn btn-default" data-preview="${index}">Preview</button> <a class="btn btn-default" href="${esc(d.url)}" target="_blank" rel="noopener">Download</a>${data.is_hr&&d.latest?` <button class="btn btn-default" data-correct="${index}">Request correction</button> <a class="btn btn-default" href="/app/joining?application=${encodeURIComponent(d.application)}">Review in Joining</a>`:''}</div>${!data.is_hr&&d.latest&&d.correction_open?`<label class="mt-2">Upload requested correction<input type="file" accept=".pdf,.png,.jpg,.jpeg" data-upload="${index}"></label>`:''}<div class="document-preview mt-2"></div></article>`).join('')+
        data.letters.map((d,index)=>`<article class="card p-3 mb-3"><h4>${esc(d.label)}</h4><p>${esc(d.status)}</p><button class="btn btn-default" data-letter="${index}">Preview / download letter</button></article>`).join('')+
        (!data.documents.length&&!data.letters.length?'<p>No documents have been linked yet.</p>':''));
      root.find('[data-preview]').on('click',function(){
        const d=data.documents[Number(this.dataset.preview)],box=$(this).closest('article').find('.document-preview');
        if(box.children().length){box.empty();return;}
        if(!/\.(pdf|png|jpe?g)$/i.test(d.filename)){box.text('Preview is unavailable for this file type. Use Download.');return;}
        const url=d.url+'&preview=1';
        box.html(/\.pdf$/i.test(d.filename)?`<iframe title="${esc(d.label)}" src="${esc(url)}" style="width:100%;height:65vh;border:0"></iframe>`:`<img alt="${esc(d.label)}" src="${esc(url)}" style="max-width:100%;max-height:65vh">`);
      });
      root.find('[data-letter]').on('click',function(){window.open(data.letters[Number(this.dataset.letter)].url,'_blank','noopener');});
      root.find('[data-correct]').on('click',function(){const d=data.documents[Number(this.dataset.correct)];
        frappe.prompt([{fieldname:'reason',fieldtype:'Small Text',label:'Required correction',reqd:1}],async values=>{
          await api('request_correction',{employee,application:d.application,code:d.code,reason:values.reason});await load();
        },'Request document correction');
      });
      root.find('[data-upload]').on('change',async function(){
        const input=this,file=input.files[0],d=data.documents[Number(input.dataset.upload)];if(!file)return;
        const feedback=$('<p role="status"></p>').insertAfter(input);input.disabled=true;
        try{
          if(file.size>20*1024*1024)throw Error('Maximum upload size is 20 MB.');
          feedback.text('Uploading correction…');
          const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('Cannot read file.'));reader.readAsDataURL(file);});
          render(await api('upload_correction',{employee,application:d.application,code:d.code,filename:file.name,content}));
          frappe.show_alert('Correction uploaded. HR verification is pending.');
        }catch(error){feedback.addClass('text-danger').text(error.message||'Upload failed. Please retry.');input.value='';input.disabled=false;}
      });
    }
    await load();
  }
  frappe.ui.form.on('Employee',{refresh(frm){
    const hr=frappe.session.user==='Administrator'||['HR HRO','HR Manager HRO','Admin HRO'].some(role=>frappe.user.has_role(role));
    if(!frm.is_new()&&(hr||frm.doc.user_id===frappe.session.user))frm.add_custom_button('Documents',()=>open(frm.doc.name));
  }});
})();
