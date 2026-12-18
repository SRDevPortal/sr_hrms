frappe.ui.form.on('Joining Checklist Template', {
  refresh(frm) {
    frm.set_df_property('requirements','hidden',1);
    frm.add_custom_button('Edit checklist', () => {
      const rows=JSON.parse(frm.doc.requirements||'[]');
      const dialog=new frappe.ui.Dialog({title:'Joining document requirements',size:'extra-large',fields:[
        {fieldname:'help',fieldtype:'HTML',options:'<p>Approval items are checked before Employee conversion. Joining items block activation until completed. Existing applications keep their own checklist snapshot.</p>'},
        {fieldname:'items',fieldtype:'Table',data:rows,in_place_edit:true,fields:[
          {fieldname:'code',label:'Stable code',fieldtype:'Data',in_list_view:1,reqd:1},
          {fieldname:'label',label:'Document / requirement',fieldtype:'Data',in_list_view:1,reqd:1},
          {fieldname:'applies',label:'Applies to',fieldtype:'Select',options:'All\nExperienced',default:'All',in_list_view:1},
          {fieldname:'required',label:'Required',fieldtype:'Check',in_list_view:1},
          {fieldname:'stage',label:'Due stage',fieldtype:'Select',options:'Approval\nJoining',default:'Approval',in_list_view:1},
          {fieldname:'waivable',label:'Allow authorized waiver',fieldtype:'Check',in_list_view:1}
        ]}],primary_action_label:'Apply checklist',primary_action(values){frm.set_value('requirements',JSON.stringify(values.items.map(r=>Object.fromEntries(['code','label','applies','required','stage','waivable'].map(k=>[k,r[k]])))));dialog.hide();frm.save();}});
      dialog.show();
    });
    frm.set_intro('Use Edit checklist to change requirements. Changes apply to new applications only.');
  }
});

frappe.ui.form.on('Joining Checklist Template', {
  async refresh(frm) {
    const name = frm.doc.name;
    const config = await frappe.xcall('sr_hrms.services.company_workflows.editor_options');
    if (!config?.fields || frm.doc.name !== name) return;
    frm.add_custom_button(__('Mandatory details'), () => {
      const required = new Set(JSON.parse(frm.doc.required_candidate_fields || 'null') || config.required);
      const keys = Object.keys(config.fields);
      const dialog = new frappe.ui.Dialog({
        title: __('Mandatory candidate details'),
        fields: keys.map(key => ({
          fieldname: key, fieldtype: 'Check', label: config.fields[key], default: Number(required.has(key)),
          read_only: Number(['first_name','date_of_birth','mobile_no','address','pan_number','aadhaar_number'].includes(key)),
        })),
        primary_action_label: __('Apply to draft'),
        async primary_action() {
          const fields = keys.filter(key => Number(dialog.get_value(key)));
          await frm.set_value('required_candidate_fields', JSON.stringify(fields));
          dialog.hide();
        },
      });
      dialog.show();
    });
  },
});
