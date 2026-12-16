"""Company-scoped, versioned branding stored on ERPNext Letter Head."""
import base64
import json
import re
from io import BytesIO
from html import escape
import frappe
from frappe.utils import cint
from sr_hrms.single_company import company
from sr_hrms.services import assets

FIELD='custom_hrms_branding'


def _eternity_site():
    return getattr(frappe.local, 'site', None) == 'eternityerp.m.frappe.cloud'


def _designs():
    if _eternity_site():
        return ('uploaded', 'eternity')
    return ('uploaded', 'sriaas', 'buopso', 'eternity')


def _available(name):
    # Stock records can contain uploaded artwork instead of their named style.
    return not _eternity_site() or name not in ('HRMS - SRIAAS', 'HRMS - Buopso')


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    create_custom_fields({'Letter Head':[dict(fieldname=FIELD,label='HRMS branding configuration',fieldtype='Code',options='JSON',hidden=1)],
        'Appointment Letter Template':[dict(fieldname='custom_letter_head',label='Letterhead',fieldtype='Link',options='Letter Head')]})
    for name,style,color,legal in [('SRIAAS','sriaas','#245969','SR Institute of Advanced Ayurvedic Sciences Pvt. Ltd.'),('Buopso','buopso','#33744e','BUOPSO PRIVATE LIMITED'),('Eternity','eternity','#3b62a0','ETERNITY E COMMERCE PRIVATE LIMITED')]:
        title='HRMS - '+name
        if not _available(title) or frappe.db.exists('Letter Head',title):continue
        cfg=dict(brand=name,style=style,color=color,legal_name=legal,company=company() if name=='SRIAAS' and company()=='SRIAAS' else '',address='',cin='',email='',phone='',website='',logo='',watermark=1,opacity=6,margin=20,header_height=30,footer_height=30,repeat=1,revision=1)
        if name=='Buopso':cfg.update(cin='U72900HR2020PTC122396',website='www.buopso.com',email='care@buopso.com',phone='8448116623',address='SCO 57, Sector 29, Gurugram - 122009, Haryana')
        if name=='Eternity':cfg.update(cin='U52335HR2022PTC102481',email='care@siyaayurveda.com',phone='8448284854',address='Sector 44, Plot 44, Gurugram, Haryana 122007')
        artwork=__import__('pathlib').Path(__file__).resolve().parents[1]/'public'/'images'/'letterheads'/(style+'.jpeg')
        if artwork.exists():cfg.update(style='uploaded',background='data:image/jpeg;base64,'+base64.b64encode(artwork.read_bytes()).decode(),watermark=0,footer_height=40,company=company())
        doc=frappe.get_doc(dict(doctype='Letter Head',letter_head_name=title,source='HTML',content='<p>'+escape(name)+'</p>',is_default=0))
        doc.set(FIELD,json.dumps(cfg));doc.insert(ignore_permissions=True)


def config(doc):return json.loads(doc.get(FIELD) or '{}')


@frappe.whitelist()
def listing():
    assets.require_hr()
    result=[]
    for name in frappe.get_all('Letter Head',filters={FIELD:['is','set']},pluck='name'):
        if not _available(name):continue
        doc=frappe.get_doc('Letter Head',name);cfg=config(doc)
        if (cfg.get('company') or '') not in ('',company()):continue
        result.append(dict(cfg,name=name,modified=str(doc.modified),disabled=doc.disabled))
    response = dict(company=company(),items=result)
    if _eternity_site():
        response.update(designs=_designs(), default_design='eternity', default_color='#3b62a0')
    return response


def snapshot(name):
    if not name:return None
    if not _available(name):frappe.throw('Choose an available company letterhead.')
    doc=frappe.get_doc('Letter Head',name);cfg=config(doc)
    if doc.disabled or cfg.get('company')!=company():frappe.throw('Choose an enabled letterhead assigned to this company.')
    return dict(cfg,name=name)


def validate(values):
    v=frappe.parse_json(values) or {};out={}
    for key in ('brand','legal_name','address','cin','email','phone','website'):
        out[key]=assets.text(v.get(key),key,key in ('brand','legal_name'),1000 if key=='address' else 200)
    if v.get('company') not in ('',None,company()):frappe.throw('Letterhead company is outside your HRMS scope.',frappe.PermissionError)
    out['company']=v.get('company') or ''
    out['style']=v.get('style')
    if out['style'] not in _designs():frappe.throw('Choose a supported letterhead design.')
    out['color']=v.get('color') or '#245969'
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',out['color']):frappe.throw('Choose a six-digit hex colour.')
    for key,low,high,default in [('opacity',0,15,6),('margin',15,30,20),('header_height',25,45,30),('footer_height',25,45,30)]:
        value=cint(v.get(key,default))
        if not low<=value<=high:frappe.throw(f'{key} must be between {low} and {high}.')
        out[key]=value
    for key in ('watermark','repeat','default'):out[key]=cint(bool(cint(v.get(key))))
    logo=v.get('logo') or ''
    if logo:
        from PIL import Image
        try:
            if len(logo)>700000 or not re.match(r'^data:image/(png|jpeg);base64,',logo):raise ValueError()
            image=Image.open(BytesIO(base64.b64decode(logo.split(',')[1],validate=True)))
            if image.width*image.height>4000000:raise ValueError()
            image.thumbnail((900,300));buff=BytesIO();image.convert('RGBA').save(buff,format='PNG')
            logo='data:image/png;base64,'+base64.b64encode(buff.getvalue()).decode()
        except Exception:frappe.throw('Use a PNG/JPEG logo below 500 KB and 4 megapixels.')
    background=v.get('background') or ''
    if background:
        from PIL import Image
        try:
            if len(background)>4200000 or not re.match(r'^data:image/(png|jpeg);base64,',background):raise ValueError()
            raw=base64.b64decode(background.split(',')[1],validate=True)
            image=Image.open(BytesIO(raw))
            if image.format not in ('PNG','JPEG') or image.width*image.height>20000000:raise ValueError()
            image.verify()
        except Exception:frappe.throw('Use a PNG/JPEG letterhead below 3 MB and 20 megapixels.')
    if out['style']=='uploaded' and not background:frappe.throw('Upload the full-page letterhead image.')
    out['background']=background
    out['logo']=logo
    return out


@frappe.whitelist(methods=['POST'])
def save(values,name=None,modified=None):
    assets.require_hr();frappe.get_doc('Company',company(),for_update=True)
    if _eternity_site() and not _available(name or (frappe.parse_json(values) or {}).get('name')):
        frappe.throw('Choose an available company letterhead.')
    cfg=validate(values)
    if name:
        doc=frappe.get_doc('Letter Head',name,for_update=True)
        if (config(doc).get('company') or '') not in ('',company()):frappe.throw('Access denied.',frappe.PermissionError)
        if str(doc.modified)!=str(modified):frappe.throw('Letterhead changed. Reload before saving.')
    else:doc=frappe.new_doc('Letter Head');doc.letter_head_name=assets.text(frappe.parse_json(values).get('name'),'Template name',True,140)
    cfg['revision']=cint(config(doc).get('revision'))+1
    if cfg['default'] and not cfg['company']:frappe.throw('Assign a company before setting its default.')
    if cfg['default']:
        for row in listing()['items']:
            if row['name']!=name and row.get('default') and row.get('company')==company():
                other=frappe.get_doc('Letter Head',row['name']);old=config(other);old['default']=0;old['revision']=cint(old.get('revision'))+1;other.set(FIELD,json.dumps(old));other.save(ignore_permissions=True)
    doc.source='HTML';doc.content=header(cfg);doc.footer=footer(cfg)
    doc.set(FIELD,json.dumps(cfg));doc.disabled=cint(bool(cint(frappe.parse_json(values).get('disabled'))));doc.save(ignore_permissions=True)
    return dict(cfg,name=doc.name,modified=str(doc.modified),disabled=doc.disabled)


def default_name():
    return next((r['name'] for r in listing()['items'] if r.get('default') and not r['disabled'] and r['company']==company()),'')


def header(cfg):
    logo='<img src="'+cfg['logo']+'" alt="'+escape(cfg['brand'],quote=True)+'">' if cfg.get('logo') else '<strong>'+escape(cfg['brand'])+'</strong>'
    return '<div class="lh-header">'+logo+'<div class="lh-rule"></div></div>'


def footer(cfg):
    lines=[cfg.get('legal_name'),('CIN: '+cfg['cin']) if cfg.get('cin') else '',cfg.get('address'),' | '.join(cfg[k] for k in ('email','phone','website') if cfg.get(k))]
    return '<div class="lh-footer">'+'<div>'+('</div><div>'.join(escape(x) for x in lines if x))+'</div></div>'


def decorate(markup,cfg,without=False):
    if not cfg:return markup
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(markup,'html.parser')
    if cfg.get('background'):
        css=soup.new_tag('style');css.string=f".sheet{{position:relative;box-sizing:border-box;min-height:297mm;padding:{cfg['header_height']+12}mm {cfg['margin']}mm {cfg['footer_height']+12}mm!important;background-color:white!important;background-size:100% 100%!important;background-repeat:no-repeat!important}}.sheet>footer{{margin-top:auto!important;padding-top:5mm!important}}"
        soup.head.append(css)
        for i,sheet in enumerate(soup.select('.sheet') or [soup.body]):
            for el in sheet.select(':scope > header'):el.decompose()
            if not without and (i==0 or cfg['repeat']):sheet['style']=sheet.get('style','')+';background-image:url("'+cfg['background']+'")!important;'
        return str(soup)
    color=cfg['color'];margin=cfg['margin'];hh=cfg['header_height'];fh=cfg['footer_height']
    css=soup.new_tag('style');css.string=f'''
.sheet{{position:relative;padding-left:{margin}mm!important;padding-right:{margin}mm!important;padding-top:8mm!important;isolation:isolate}}
.lh-header{{height:{hh}mm;display:flex;align-items:center;gap:18px;border-top:5px solid {color};margin-bottom:9mm;position:relative;z-index:1;flex-shrink:0}}.lh-header img{{max-width:65mm;max-height:20mm;object-fit:contain}}.lh-header strong{{font:bold 30px Arial;color:{color}}}.lh-rule{{height:5px;background:{color};flex:1}}
.lh-footer{{min-height:{fh}mm;font:10px/1.5 Arial;color:#263747;border-bottom:9px solid {color};padding:8px 0 10px;overflow-wrap:anywhere}}.lh-footer div:first-child{{font-weight:bold;font-size:12px}}
.sheet>footer{{display:block!important;margin-top:auto!important;padding-top:10mm!important;border-top:0!important;position:relative;z-index:1}}
.lh-watermark{{position:absolute;top:38%;left:15%;width:70%;text-align:center;opacity:{cfg['opacity']/100};pointer-events:none;z-index:-1;font:bold 70px Arial;color:{color}}}.lh-watermark img{{width:100%;max-height:90mm;object-fit:contain}}
.lh-buopso .lh-rule{{height:25mm;background:repeating-linear-gradient(90deg,transparent 0,transparent 16px,#dce4df 16px,#dce4df 17px),repeating-linear-gradient(0deg,transparent 0,transparent 16px,#dce4df 16px,#dce4df 17px);opacity:.5}}.lh-buopso .lh-footer{{border-bottom-width:12px;border-image:linear-gradient(120deg,#182232 25%,#cdd1d3 25%,#cdd1d3 70%,{color} 70%) 1}}
.lh-eternity .lh-footer{{border-right:12px solid {color}}}.lh-sriaas .lh-header{{border-top:0;border-bottom:5px solid {color}}}
@media print{{.sheet{{padding:0!important;min-height:0!important}}.lh-header,.lh-footer,.lh-watermark{{display:none!important}}}}
@media screen and (max-width:650px){{.lh-header strong{{font-size:23px}}.lh-header img{{max-width:45mm}}}}
''';soup.head.append(css)
    sheets=soup.select('.sheet') or [soup.body]
    for i,sheet in enumerate(sheets):
        sheet['class']=sheet.get('class',[])+['lh-'+cfg['style']]
        for h in sheet.select(':scope > header'):h.decompose()
        f=sheet.select_one(':scope > footer')
        if not f:f=soup.new_tag('footer');sheet.append(f)
        # Existing document reference/integrity text stays below company contact details.
        if not without and (i==0 or cfg['repeat']):
            sheet.insert(0,BeautifulSoup(header(cfg),'html.parser'))
            f.insert(0,BeautifulSoup(footer(cfg),'html.parser'))
            if cfg['watermark']:
                water=soup.new_tag('div',attrs={'class':'lh-watermark'})
                if cfg.get('logo'):water.append(BeautifulSoup('<img src="'+cfg['logo']+'">','html.parser'))
                else:water.string=cfg['brand']
                sheet.insert(1,water)
    return str(soup)


@frappe.whitelist()
def preview(values):
    assets.require_hr();cfg=validate(values)
    return decorate('<html><head><style>body{background:#eee}.sheet{background:white;width:210mm;min-height:297mm;box-sizing:border-box;margin:20px auto;display:flex;flex-direction:column;font:16px/1.8 Georgia}h1{font-size:24px}footer{font:10px Arial}</style></head><body><main class="sheet"><h1>Experience &amp; Relieving Letter</h1><p>To Whom It May Concern</p><p>This preview shows the selected letterhead. Employee details and approved letter wording will appear here.</p><p>For the company<br>Authorized HR signatory</p><footer>PREVIEW ONLY</footer></main></body></html>',cfg)


def pdf_bytes(markup,cfg,without=False,document_note=''):
    """Reserve physical page margins, then place branding on every requested page."""
    import pdfkit
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import ImageReader
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from pypdf import PdfReader,PdfWriter
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(markup,'html.parser')
    for el in soup.select('.lh-header,.lh-footer,.lh-watermark,.toolbar'):el.decompose()
    for sheet in soup.select('.sheet'):
        sheet.attrs.pop('style',None)
    if cfg.get('background'):
        for css in soup.find_all('style'):
            css.string=re.sub(r'background(?:-color|-image)?\s*:[^;}]+;?', '', css.get_text(),flags=re.I)
    style=soup.new_tag('style');style.string='body{background:transparent!important;margin:0!important;padding:0!important}.sheet{background:transparent!important;width:auto!important;min-height:0!important;padding:0!important;margin:0!important;border:0!important;box-shadow:none!important;display:block!important}.sheet>footer{display:none!important}';soup.head.append(style)
    reader=PdfReader(BytesIO(pdfkit.from_string(str(soup),False,options={'page-size':'A4','margin-top':str(cfg['header_height']+12)+'mm','margin-bottom':str(cfg['footer_height']+12)+'mm','margin-left':str(cfg['margin'])+'mm','margin-right':str(cfg['margin'])+'mm','disable-javascript':'','disable-local-file-access':'','encoding':'UTF-8','quiet':''})))
    writer=PdfWriter();mm=72/25.4;color=HexColor(cfg['color'])
    for index,page in enumerate(reader.pages):
        w,h=float(page.mediabox.width),float(page.mediabox.height);m=cfg['margin']*mm
        if cfg.get('background'):
            # Qt paints an opaque white viewport despite transparent HTML.
            # Remove only its large origin-aligned white fill, preserving text and other shapes.
            stream=page.get_contents();ops=stream.operations;fill=None;clean=[]
            for operands,operator in ops:
                if operator in (b'scn',b'rg'):fill=list(operands)
                if operator in (b'f',b'f*') and fill==[1,1,1] and clean and clean[-1][1]==b're':
                    rect=clean[-1][0]
                    if len(rect)==4 and rect[2]>500 and rect[3]>500:
                        clean.pop();continue
                clean.append((operands,operator))
            stream.operations=clean;page.replace_contents(stream)

        buf=BytesIO();c=canvas.Canvas(buf,pagesize=(w,h))
        if not without and (not index or cfg['repeat']) and not cfg.get('background'):
            c.setFillColor(color);c.setStrokeColor(color)
            if cfg.get('logo'):c.drawImage(ImageReader(BytesIO(base64.b64decode(cfg['logo'].split(',')[1]))),m,h-32*mm,width=65*mm,height=20*mm,preserveAspectRatio=True,anchor='sw',mask='auto')
            else:c.setFont('Helvetica-Bold',24);c.drawString(m,h-23*mm,cfg['brand'])
            c.setLineWidth(3);c.line(m,h-(cfg['header_height']+5)*mm,w-m,h-(cfg['header_height']+5)*mm)
            lines=[cfg['legal_name'],('CIN: '+cfg['cin']) if cfg.get('cin') else '',cfg.get('address'),' | '.join(cfg[k] for k in ('email','phone','website') if cfg.get(k))]
            para=Paragraph('<br/>'.join(escape(x) for x in lines if x),ParagraphStyle('brand',fontName='Helvetica',fontSize=8,leading=11,textColor=HexColor('#263747')))
            _,height=para.wrap(w-2*m,1000)
            if height+(18 if document_note else 0)>(cfg['footer_height']-4)*mm:frappe.throw('Footer text exceeds the reserved area. Increase footer height or shorten contact details.')
            para.drawOn(c,m,12*mm+(18 if document_note else 0));c.rect(0,0,w,5*mm,fill=1,stroke=0)
            if cfg['style']=='buopso':c.setFillColor(HexColor('#182232'));c.rect(0,0,w*.25,5*mm,fill=1,stroke=0)
            if cfg['style']=='eternity':c.setFillColor(color);c.rect(w-5*mm,0,5*mm,35*mm,fill=1,stroke=0)
            if cfg['style']=='sriaas':
                c.setFillColor(color);p=c.beginPath();p.moveTo(w*.55,h-12*mm);p.lineTo(w,h-12*mm);p.lineTo(w,h-18*mm);p.lineTo(w*.52,h-18*mm);p.close();c.drawPath(p,fill=1,stroke=0)
                c.setFillColor(HexColor('#396298'));c.rect(w*.65,0,w*.35,5*mm,fill=1,stroke=0)
            elif cfg['style']=='buopso':
                c.setStrokeColor(HexColor('#e3e8e5'));c.setLineWidth(.5)
                for x in range(4):
                    for y in range(3):c.rect(w-60*mm+x*10*mm,h-30*mm+y*7*mm,8*mm,10*mm,fill=0,stroke=1)
                c.setFillColor(color);c.rect(0,h-3*mm,w*.4,3*mm,fill=1,stroke=0)
                c.setFillColor(HexColor('#cdd1d3'));p=c.beginPath();p.moveTo(w*.2,0);p.lineTo(w*.35,0);p.lineTo(w*.30,9*mm);p.lineTo(w*.15,9*mm);p.close();c.drawPath(p,fill=1,stroke=0)
            else:
                c.setFillColor(color);p=c.beginPath();p.moveTo(w,10*mm);p.lineTo(w-16*mm,24*mm);p.lineTo(w,42*mm);p.lineTo(w,32*mm);p.lineTo(w-7*mm,24*mm);p.lineTo(w,18*mm);p.close();c.drawPath(p,fill=1,stroke=0)
            if cfg['watermark']:
                c.saveState();c.setFillAlpha(cfg['opacity']/100);c.setStrokeAlpha(cfg['opacity']/100)
                if cfg.get('logo'):c.drawImage(ImageReader(BytesIO(base64.b64decode(cfg['logo'].split(',')[1]))),w*.2,h*.35,width=w*.6,height=h*.3,preserveAspectRatio=True,anchor='c',mask='auto')
                else:c.setFont('Helvetica-Bold',min(65,450/max(len(cfg['brand']),1)));c.drawCentredString(w/2,h/2,cfg['brand'])
                c.restoreState()
        if document_note:
            note=Paragraph(escape(document_note).replace('\n','<br/>'),ParagraphStyle('document-note',fontName='Helvetica',fontSize=7,leading=8,textColor=HexColor('#677484')))
            _,nh=note.wrap(w-2*m,1000)
            if nh>18:frappe.throw('Document footer is too long. Shorten footer wording.')
            note.drawOn(c,m,(cfg['footer_height']+5)*mm if cfg.get('background') else 24)
        c.setFillColor(HexColor('#677484'));c.setFont('Helvetica',7)
        if cfg.get('background'):c.drawString(m,(cfg['footer_height']+2)*mm,f'Page {index+1} of {len(reader.pages)}')
        else:c.drawRightString(w-m,20,f'Page {index+1} of {len(reader.pages)}')
        c.save();page.merge_page(PdfReader(BytesIO(buf.getvalue())).pages[0])
        if cfg.get('background') and not without and (not index or cfg['repeat']):
            backdrop=BytesIO();bc=canvas.Canvas(backdrop,pagesize=(w,h))
            bc.drawImage(ImageReader(BytesIO(base64.b64decode(cfg['background'].split(',')[1]))),0,0,width=w,height=h)
            bc.save();underlay=PdfReader(BytesIO(backdrop.getvalue())).pages[0]
            underlay.merge_page(page);page=underlay
        writer.add_page(page)
    out=BytesIO();writer.write(out);return out.getvalue()


@frappe.whitelist()
def preview_pdf(values):
    assets.require_hr();cfg=validate(values)
    frappe.local.response.update(type='pdf',filename='letterhead-preview.pdf',filecontent=pdf_bytes(preview(values),cfg))
