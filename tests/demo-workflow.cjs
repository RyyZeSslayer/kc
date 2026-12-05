const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch();try{
const p=await browser.newPage({offline:true});
await p.goto(require('node:url').pathToFileURL(require('node:path').resolve(__dirname,'../local/index.html')).href);await p.waitForFunction(()=>started);
const r=await p.evaluate(()=>{
 const original=db.appeals[0], b=building(original);
 const base={...original,description:'Протекает кровля',publicDescription:'Протекает кровля',category:'Кровля'};
 const fresh={...base,id:'reg-new',createdAt:today()},old={...base,id:'reg-old',createdAt:addDays(today(),-3)};
 db.appeals=[fresh,old];db.visits=[{appealId:old.id,date:addDays(today(),-2),result:'eliminated',status:'done'}];
 const again=recurrence(b,'Кровля',[old,fresh]);const other=recurrence(b,'Лифт',[{...fresh,category:'Лифт'}]);
 const before=planningDays();db.daysOff=[before[0]];const next=planningDays();
 inspector(db.inspectors[0].id).absentDays=next;
 return [again.count,other===undefined,next.length,!next.includes(before[0]),!availableVisit(old,db.inspectors[0].id,next),
 analyseReply('Устраним до 10 января','2026-12-28').dates,
 analyseReply('Проведём осмотр до 9 января. Ремонт завершим до 12 января.','2026-12-28').sources.length];
});
assert.deepEqual(r,[1,true,4,true,true,['2027-01-10'],2]);
await p.reload();await p.waitForFunction(()=>started);
await p.evaluate(()=>{db.demoMailOffline=true;compose(db.appeals[0],'uk')});
await p.locator('#modal-submit').click();await p.locator('[data-privacy-review] input').check();await p.locator('#modal-submit').click();
await p.waitForFunction(()=>db.letters[0]?.delivery==='failed'&&!pending);
await p.evaluate(()=>go('letters'));await p.locator('[data-action=demo-mail-toggle]').click();const count=await p.evaluate(()=>db.letters.length);
await p.locator('[data-action=demo-retry]').first().click();await p.waitForFunction(()=>db.letters[0].delivery==='delivered'&&!pending);
assert.equal(await p.evaluate(()=>db.letters.length),count);await p.reload();await p.waitForFunction(()=>started);
assert.equal(await p.evaluate(()=>db.letters[0].delivery),'delivered');
await p.evaluate(()=>go('letters'));
await p.locator('[data-action=demo-inbox]').click();await p.locator('#modal-submit').click();
await p.waitForFunction(()=>db.incoming.some(l=>l.sourceId)&&!pending);
const imported=await p.evaluate(()=>db.incoming.length);
await p.locator('[data-action=demo-inbox]').click();
assert.equal(await p.evaluate(()=>db.incoming.length),imported);
const blocked=await p.evaluate(()=>{
 const a=db.appeals.find(x=>x.inspectorId && !x.commonCaseId);
 const days=planningDays();for(const i of db.inspectors)i.absentDays=days;
 db.visits=[];db.appeals=[a];a.stage='assigned';a.knmDue=days[3];delete a.calendarAlert;
 scheduleFourDays();return db.visits.length===0 && a.calendarAlert===true;
});assert.ok(blocked);
console.log('Recurrence, calendar exceptions, January evidence and persistent retry without duplicate OK');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
