// Local-only test: fixture must contain synthetic documents and a temporary HR session.
const {chromium}=require('playwright');
const fs=require('fs');
const assert=require('assert');
(async()=>{
  const [fixturePath,outputDir]=process.argv.slice(2);
  const f=JSON.parse(fs.readFileSync(fixturePath,'utf8'));
  const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,args:['--no-sandbox']});
  try {
    const context=await browser.newContext({viewport:{width:1440,height:1000}});
    await context.addCookies([{name:'sid',value:f.sid,url:'http://localhost:8022'}]);
    const page=await context.newPage();const errors=[];let downloads=0;
    page.on('pageerror',e=>errors.push(e.message));page.on('download',()=>downloads++);
    await page.goto('http://localhost:8022/app/joining');
    await page.locator(`.open-app[data-name="${f.name}"]`).click();
    const imageDoc=page.locator('.doc').filter({has:page.getByRole('heading',{name:'10th academic testimonial',exact:true})});
    await imageDoc.getByRole('button',{name:'Preview latest',exact:true}).click();
    await imageDoc.locator('.document-preview img').waitFor();
    await page.waitForFunction(()=>document.querySelector('.document-preview img')?.naturalWidth>0);
    await imageDoc.getByRole('button',{name:'Preview latest',exact:true}).click();
    assert.equal(await imageDoc.locator('.document-preview').count(),0);
    await imageDoc.getByRole('button',{name:'Preview latest',exact:true}).click();
    await imageDoc.locator('.document-preview img').waitFor();
    await imageDoc.getByRole('button',{name:'Verify',exact:true}).click();
    await imageDoc.locator('.badge').filter({hasText:'Verified'}).waitFor();
    const pdfDoc=page.locator('.doc').filter({has:page.getByRole('heading',{name:'Aadhaar card photocopy',exact:true})});
    const responsePromise=page.waitForResponse(r=>r.url().endsWith('joining.download'));
    await pdfDoc.getByRole('button',{name:'Preview latest',exact:true}).click();
    const response=await responsePromise;assert(response.ok());assert((await response.body()).subarray(0,5).equals(Buffer.from('%PDF-')));
    await pdfDoc.locator('iframe[title="PDF preview: Aadhaar card photocopy"]').waitFor();
    await pdfDoc.scrollIntoViewIfNeeded();
    await page.waitForTimeout(2000); // Allow the browser PDF renderer to paint before visual inspection.
    await page.screenshot({path:outputDir+'/joining-pdf-preview.png'});
    await page.setViewportSize({width:390,height:844});
    assert(await pdfDoc.locator('iframe').isVisible());
    assert(await pdfDoc.locator('iframe').evaluate(el=>el.getBoundingClientRect().width<=390));
    await pdfDoc.getByRole('button',{name:'Verify',exact:true}).click();
    await pdfDoc.locator('.badge').filter({hasText:'Verified'}).waitFor();
    assert.equal(downloads,0);assert.deepEqual(errors,[]);
    const result={imagePreview:true,pdfBytesAndEmbeddedViewer:true,closeAndReopen:true,verifyFromPreview:true,mobilePreviewFits:true,forcedDownloads:downloads,errors};
    fs.writeFileSync(outputDir+'/joining-preview-results.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
