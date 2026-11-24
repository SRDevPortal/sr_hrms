const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
test('calendar escapes holiday labels and keeps equal responsive columns',async()=>{
 let html=''; const body={appendTo(){return this},text(){},html(s){html=s}};
 const page={main:{},add_field(){return {get_value:()=> '2026-10-01'}},add_inner_button(){},set_primary_action(){}};
 const frappe={pages:{'holiday-calendar-hro':{}},ui:{make_app_page:()=>page},utils:{escape_html:s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')},session:{user:'x'},user_roles:[],boot:{hro_company:'C'},datetime:{get_today:()=> '2026-10-01'},call:async()=>({message:{month:'2026-10-01',company:'C',holidays:[{holiday_date:'2026-10-02',description:'<img onerror=x>',holiday_type:'National',holiday_list:'India'}]}})};
 vm.runInNewContext(fs.readFileSync('sr_hrms/page/holiday_calendar_hro/holiday_calendar_hro.js','utf8'),{frappe,$:()=>body,__:s=>s});
 const wrapper={};frappe.pages['holiday-calendar-hro'].on_page_load(wrapper);await wrapper.refresh_holidays();
 assert.ok(html.includes('&lt;img onerror=x&gt;'));assert.ok(!html.includes('<img'));
 assert.ok(html.includes('table-layout:fixed'));assert.ok(html.includes('overflow-wrap:anywhere'));assert.ok(html.includes('table-responsive'));
});
