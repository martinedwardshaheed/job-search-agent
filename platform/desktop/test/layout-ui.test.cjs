// P5 screen map at 1440 px and 390 px: every screen reachable by keyboard, focus follows navigation,
// no sideways scrolling, one heading per screen, named controls and text (not colour-only) status.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {_electron}=require('../../p0/node_modules/playwright');
const executablePath=require('electron');
const SCREENS=['Today','Decisions','Live desk','Jobs','Inbox','Connections','Activity'];

test('screen map: keyboard, focus, headings and no overflow at 1440 and 390 px',{timeout:120000},async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-layout-ui-'));
 const env={...process.env,DESK_DATA_DIR:dir};delete env.ELECTRON_RUN_AS_NODE;
 let app;
 try{
  app=await _electron.launch({executablePath,args:[path.resolve(__dirname,'..')],env});
  const page=await app.firstWindow();await page.waitForFunction(()=>window.desk);
  await page.getByRole('heading',{name:'Today',level:2}).waitFor();
  // Keyboard: the first Tab reaches the skip link, which moves focus to the current screen's heading.
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(()=>document.activeElement.textContent),'Skip to content');
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(()=>document.activeElement.id),'screen-today-title');
  // Tabbing from the top reaches every destination in order; Enter opens it and focuses its heading.
  for(const name of SCREENS){
   await page.evaluate(()=>document.querySelector('.skip').focus());   // start from the top of the tab order
   let found=false;
   for(let i=0;i<12&&!found;i++){
    await page.keyboard.press('Tab');
    found=await page.evaluate(n=>document.activeElement?.closest('nav')!==null&&document.activeElement.textContent.startsWith(n),name);
   }
   assert.ok(found,`Tab did not reach ${name}`);
   await page.keyboard.press('Enter');
   const id=await page.evaluate(()=>document.activeElement.id);
   assert.match(id,/^screen-[a-z]+-title$/,`focus after opening ${name}`);
   assert.equal(await page.evaluate(()=>document.activeElement.textContent),name);
   assert.equal(await page.locator('nav button[aria-current="page"]').innerText().then(t=>t.split('\n')[0]),name);
   // Every shown time reads the same way: "4 Mar 2026, 13:30 GST", never a numeric month/day order.
   for(const t of await page.locator('time').allInnerTexts())assert.match(t,/^\d{1,2} [A-Z][a-z]{2} \d{4}, \d{2}:\d{2} \S+$/,`${name}: ${t}`);
  }
  for(const [width,height] of [[1440,900],[390,844]]){
   await app.evaluate(({BrowserWindow},[w,h])=>{const b=BrowserWindow.getAllWindows()[0];b.setMinimumSize(320,320);b.setContentSize(w,h)},[width,height]);
   await page.waitForFunction(w=>Math.abs(window.innerWidth-w)<=20,width);
   for(const name of SCREENS){
    await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name}).click();
    const report=await page.evaluate(()=>{
     const visible=e=>!!(e.offsetWidth||e.offsetHeight||e.getClientRects().length);
     const main=document.querySelector('main');
     const headings=[...main.querySelectorAll('h2')].filter(visible);
     const unnamed=[...document.querySelectorAll('button,a,[tabindex="0"]')].filter(visible).filter(e=>!(e.getAttribute('aria-label')||e.textContent).trim());
     const imgs=[...document.querySelectorAll('img')].filter(i=>!i.getAttribute('alt'));
     return {overflow:document.documentElement.scrollWidth-window.innerWidth,headings:headings.map(h=>h.textContent),unnamed:unnamed.length,imgs:imgs.length,
      h1:document.querySelectorAll('h1').length,navVisible:visible(document.querySelector('nav'))};
    });
    assert.ok(report.overflow<=0,`${width}px ${name}: scrolls sideways by ${report.overflow}px`);
    assert.deepEqual(report.headings,[name],`${width}px ${name}: headings`);
    assert.equal(report.unnamed,0);assert.equal(report.imgs,0);assert.equal(report.h1,1);assert.equal(report.navVisible,true);
   }
   // On a phone every destination stays visible without sideways scrolling of the navigation.
   const hidden=await page.evaluate(()=>[...document.querySelectorAll('nav button')].filter(b=>{const r=b.getBoundingClientRect();return r.right>window.innerWidth||r.left<0}).length);
   assert.equal(hidden,0,`${width}px: navigation items off screen`);
  }
  // Two-pane live desk at desktop width, one column at phone width.
  await page.getByRole('navigation',{name:'Desk'}).getByRole('button',{name:'Live desk'}).click();
  const cols=()=>page.evaluate(()=>getComputedStyle(document.querySelector('.live')).gridTemplateColumns.split(' ').length);
  assert.equal(await cols(),1);
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(1440,900));
  await page.waitForFunction(()=>window.innerWidth>1000);
  assert.equal(await cols(),2);
 }finally{if(app)await app.close();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200})}
});
