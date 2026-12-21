// Dates in the Desk: day-month order with the month's name, 24-hour clock, and the zone named.
const {test}=require('node:test'),assert=require('node:assert/strict'),path=require('node:path'),os=require('node:os'),fs=require('node:fs');
const esbuild=require('esbuild');
const build=fs.mkdtempSync(path.join(os.tmpdir(),'desk-when-'));
esbuild.buildSync({entryPoints:[path.resolve(__dirname,'../src/when.ts')],outfile:path.join(build,'when.cjs'),bundle:true,platform:'node',format:'cjs',logLevel:'silent'});
const {formatWhen,formatDay,formatTime}=require(path.join(build,'when.cjs'));

test('unambiguous dates with the time zone named; invalid input says Unknown',()=>{
 const t='2026-03-04T09:30:00Z';
 assert.match(formatWhen(t,'Asia/Dubai'),/^4 Mar 2026, 13:30 (GST|GMT\+4)$/);   // the zone's short name depends on the ICU data
 assert.equal(formatWhen(t,'UTC'),'4 Mar 2026, 09:30 UTC');
 assert.equal(formatWhen(Date.parse(t),'Asia/Dubai'),formatWhen(new Date(t),'Asia/Dubai'));
 assert.equal(formatDay(t,'Asia/Dubai'),'4 Mar 2026');
 assert.equal(formatDay('2026-03-04T22:00:00Z','Asia/Dubai'),'5 Mar 2026','the day is the zone\'s day');
 assert.match(formatTime(t,'Asia/Dubai'),/^13:30 (GST|GMT\+4)$/);
 for(const bad of ['not a date',NaN])assert.equal(formatWhen(bad),'Unknown');
 assert.doesNotMatch(formatWhen(t),/\d+\/\d+\/\d+/,'never numeric month/day order');
 assert.match(formatWhen(t),/(GMT|UTC)|[A-Z]{3,}/,'the zone is always named');
});
