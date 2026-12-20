// Visible text must not carry double-encoded UTF-8 (for example "Â·" for "·" or "â€¦" for "…").
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const MOJIBAKE=/Ã.|Â[\u00a0-\u00bf]|â[^\x00-\x7f]|ï»¿/;
test('desktop and P0 sources are clean UTF-8 without mojibake',()=>{
 const roots=[path.resolve(__dirname,'../src'),path.resolve(__dirname,'../../p0')];
 const bad=[];
 for(const root of roots)for(const name of fs.readdirSync(root)){
  if(!/\.(ts|tsx|js|cjs|html|css)$/.test(name))continue;
  const text=fs.readFileSync(path.join(root,name),'utf8');
  text.split('\n').forEach((line,i)=>{if(MOJIBAKE.test(line))bad.push(`${path.basename(root)}/${name}:${i+1}`)});
 }
 assert.deepEqual(bad,[]);
});
