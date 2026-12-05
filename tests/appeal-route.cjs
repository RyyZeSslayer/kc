const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { pathToFileURL } = require('node:url');
const { resolve } = require('node:path');

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true });
    const errors = [];
    page.setDefaultTimeout(5000);
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(pathToFileURL(resolve(__dirname, '../local/index.html')).href);
    const button = name => page.getByRole('button', { name, exact: true });
    const field = name => page.locator('#modal-form [name="' + name + '"]');
    const submit = () => page.locator('#modal-submit').click();
    const registerExternal = async () => {
      await submit();
      await page.getByText("Проверка перед регистрацией",{exact:true}).waitFor();
      for (const check of await page.locator('[data-privacy-review] input').all()) await check.check();
      await submit();
    };
    await button('Новое обращение').click();
    await field('description').fill('Из водосточной воронки капает на входную дверь');
    await submit();
    const id = await page.evaluate(() => detailId);
    await page.evaluate(id => openAppeal(id), id);
    await button('Подготовить запросы').click();
    await registerExternal();
    await registerExternal();
    assert.ok(await page.evaluate(id => Object.values(appeal(id).recipients).every(r => r.dueAt===workDays(r.sentAt,3)), id));
    for (const key of ['uk', 'omsu']) {
      await page.evaluate(() => go('letters'));
      await button('Разобрать входящее письмо').click();
      await page.locator('[data-picker=f-key]').click();
      await page.locator('.picker-options').getByRole('button',{name:key==='uk'?'УК':'ОМСУ',exact:true}).click();
      await field('subject').fill('Ответ по делу ' + id);
      await field('body').fill('Осмотр проведен. Работы выполнены, нарушение устранено.');
      await submit();
      await submit();
    }
    await page.evaluate(id => openAppeal(id), id);
    await button('Подготовить ответ гражданину').click();
    await submit();
    await page.waitForFunction(id => appeal(id).stage==='closed'&&!pending,id);
    await page.reload();
    await page.waitForFunction(id => started&&appeal(id)?.stage==='closed',id);
    assert.ok(await page.evaluate(id => db.incoming.filter(l=>l.appealId===id).length===2 &&
      db.letters.filter(l=>l.appealId===id&&l.delivery==='delivered').length===3,id));

    const target = await page.evaluate(() => {
      const v=db.visits.find(v=>v.status==='planned'&&v.kind==='initial'&&v.date>=today());
      const a=appeal(v.appealId);
      role='inspector';inspectorId=v.inspectorId;openAppeal(a.id);
      return {appealId:a.id,visitId:v.id};
    });
    const completeVisit = async (id, result, note) => {
      await page.locator('[data-action="result"][data-id="'+id+'"]').first().click();
      await field('observation').fill(note);
      await button('Собрать черновик').click();
      await page.locator('[data-picker=f-outcome]').click();
      const label={violation:'Нарушение выявлено, выдано предписание',not_eliminated:'Нарушение не устранено',eliminated:'Нарушение устранено'}[result];
      await page.locator('.picker-options').getByRole('button',{name:label,exact:true}).click();
    };
    await page.locator('[data-action="compose-notice"][data-id="'+target.appealId+'"]').click();
    await submit();
    assert.ok(await page.evaluate(id=>visit(id).noticeSentAt,target.visitId));
    await completeVisit(target.visitId,'violation','Покрытие разрушено. Выявлено нарушение.');
    const today = await page.evaluate(() => today());
    const visitDate = await page.evaluate(id=>visit(id).date,target.visitId);
    await field('dueAt').fill(visitDate);
    await submit();
    const attachPrescription = () => field('files').setInputFiles({
      name:'prescription.txt', mimeType:'text/plain', buffer:Buffer.from('Восстановить покрытие.')
    });
    await attachPrescription();
    await registerExternal();
    await page.waitForFunction(({appealId,visitId})=>!!presc(appeal(appealId))&&visit(visitId).status==='done',target).catch(async error=>{throw Error((await page.locator('#modal-error').textContent().catch(()=>''))||error.message);});
    // Simulate the passage of the prescription deadline in the demo database.
    const repeatId = await page.evaluate(id => {
      const a=appeal(id);
      presc(a).dueAt=addDays(today(),-1);
      const old=db.visits.find(v=>v.appealId===id&&v.kind==='repeat'&&v.status==='planned');
      if(!old)commit();
      const v=db.visits.find(v=>v.appealId===id&&v.kind==='repeat'&&v.status==='planned');
      inspectorId=v.inspectorId;openAppeal(id);
      return v.id;
    },target.appealId);
    await completeVisit(repeatId,'not_eliminated','Покрытие не восстановлено.');
    await submit();
    await page.waitForFunction(id=>appeal(id).stage==='escalated'&&appeal(id).residentDraft?.reportId,target.appealId);
    await button('Подготовить новое предписание').click();
    await field('due').fill(today);
    await submit();
    await attachPrescription();
    await registerExternal();
    await page.waitForFunction(id=>db.prescriptions.filter(p=>p.appealId===id).length>=2&&!pending,target.appealId);
    assert.ok(await page.evaluate(id=>db.visits.some(v=>v.appealId===id&&v.kind==='repeat'&&v.status==='planned'&&v.date>presc(appeal(id)).dueAt),target.appealId));
    const finalVisit = await page.evaluate(id=>{
      const v=db.visits.find(v=>v.appealId===id&&v.kind==='repeat'&&v.status==='planned');
      inspectorId=v.inspectorId;openAppeal(id);return v.id;
    },target.appealId);
    await completeVisit(finalVisit,'eliminated','Покрытие восстановлено. Нарушение устранено.');
    await submit();
    await page.evaluate(id=>{role='admin';openAppeal(id)},target.appealId);
    await button('Подготовить ответ гражданину').click();
    await submit();
    await page.waitForFunction(id=>appeal(id).stage==='closed'&&!pending,target.appealId);
    await page.reload();
    await page.waitForFunction(({appealId})=>started&&appeal(appealId)?.stage==='closed',target);
    assert.ok(await page.evaluate(id=>db.letters.some(l=>l.reportId===id&&l.delivery==='delivered'),finalVisit));
    assert.deepEqual(errors, []);
    console.log('Both organization replies reach the resident; notice, prescription and second follow-up persist.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
