// Read-only browser gate against an empty live library; requires Playwright WebKit.
const fs=require('node:fs'),assert=require('node:assert/strict'),{webkit}=require('playwright');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8766';
const cred=process.env.KNOTERA_CREDENTIALS_FILE?JSON.parse(fs.readFileSync(process.env.KNOTERA_CREDENTIALS_FILE,'utf8')):null;
(async()=>{const browser=await webkit.launch();try{
 const context=await browser.newContext({...(cred?{httpCredentials:{username:cred.username,password:cred.password}}:{}),viewport:{width:1440,height:960},reducedMotion:'reduce'});
 const boot=await(await context.request.get(base+'/api/studia/bootstrap')).json();
 assert.deepEqual(boot.materials,[]);assert.deepEqual(boot.subjects,[]);
 const page=await context.newPage(),errors=[],demoImages=[];page.on('request',r=>{if(/assets\/knotera\/(book\/p-|pages\/page-)/.test(r.url()))demoImages.push(r.url())});page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.fulfill({status:200,json:{ok:true,saved:true}}));
 await page.goto(base+'/course-library-v2/knotera.html#home',{waitUntil:'domcontentloaded'});
 await page.locator('#home').waitFor({state:'visible',timeout:15000});
 assert.equal(await page.locator('#home .sring').count(),1);
 await page.locator('#home .sring[data-sub=in]').click();
 await page.locator('#home button[data-putpdf=in]').waitFor();
 assert.ok(!(await page.locator('body').innerText()).includes('Temporary beta smoke test'));
 assert.deepEqual(errors,[]);assert.deepEqual(demoImages,[]);if(process.env.KNOTERA_SCREENSHOT)await page.screenshot({path:process.env.KNOTERA_SCREENSHOT});
 console.log('PASS: empty account opens empty library with upload onboarding and no rendering errors');
}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exit(1)});
