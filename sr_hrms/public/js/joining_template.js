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
