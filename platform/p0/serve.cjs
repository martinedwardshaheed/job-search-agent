const path=require('node:path'),os=require('node:os'),fs=require('node:fs'),{spawn}=require('node:child_process');
const {chromium}=require('playwright'),{createBroker}=require('./broker.cjs');
(async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'desk-review-')),cv=path.join(dir,'CV.pdf');fs.writeFileSync(cv,'%PDF sample');
 const port=8769,ats=spawn(process.env.PYTHON||'python',[path.resolve(__dirname,'../../tools/bench/mock_ats.py'),'--port',String(port),'--log',path.join(dir,'ats.jsonl')],{stdio:'ignore',windowsHide:true});
 const browser=await chromium.launch({headless:true}),page=await browser.newPage();
 const broker=await createBroker(page,'http://127.0.0.1:'+port,cv);
 await page.goto('http://127.0.0.1:'+port+'/apply/step1');
 console.log('Open this private local review link in your browser: '+broker.url);
 console.log('The link grants human control. Keep it private. Ctrl+C ends the practice session.');
 broker.gate.propose({type:'fill',selector:'#full_name',value:'Sample candidate'});
 let closing=false;
 async function close(){if(closing)return;closing=true;await broker.close();await browser.close();ats.kill();fs.rmSync(dir,{recursive:true,force:true,maxRetries:10,retryDelay:200});process.exit()}
 process.on('SIGINT',close);process.on('SIGTERM',close);
})().catch(e=>{console.error(e.message);process.exit(1)});
