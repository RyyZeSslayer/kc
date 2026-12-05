const {chromium}=require('playwright');const assert=require('node:assert/strict');
(async()=>{const b=await chromium.launch();try{const p=await b.newPage({offline:true});
await p.goto(require('node:url').pathToFileURL(require('node:path').resolve(__dirname,'../local/index.html')).href);await p.waitForFunction(()=>started);
const open=key=>p.evaluate(k=>{compose(db.appeals[0],k)},key);
const submit=()=>p.locator('#modal-submit').click();
for(const k of ['uk','omsu','prescription']){
await open(k);await p.locator('[name=body]').fill('Пишите на resident@example.com');await submit();
await p.getByRole('alert').filter({hasText:'Текст письма'}).waitFor();}
await open('uk');const initial=await p.evaluate(()=>db.letters.length);
const upload=(name,mimeType,buffer)=>p.locator('[name=files]').setInputFiles({name,mimeType,buffer});
await upload('a.pdf','application/pdf',Buffer.from('%PDF-'));await submit();await p.getByText(/этого формата нельзя проверить/).waitFor();
await upload('a.txt','text/plain',Buffer.from('Телефон: +7 911 123-45-67'));await submit();await p.getByText(/Вложение 1.*телефон/).waitFor();
const png=await p.evaluate(()=>{const c=document.createElement('canvas');c.width=c.height=128;const ctx=c.getContext("2d");ctx.fillStyle="white";ctx.fillRect(0,0,128,128);return c.toDataURL().split(',')[1]});
await upload('private-name.png','image/png',Buffer.from(png,'base64'));await submit();await p.getByText('Проверка перед регистрацией').waitFor();
assert.equal(await p.evaluate(()=>db.letters.length),initial);await p.locator('[data-privacy-review] input').first().check();await submit();assert.equal(await p.evaluate(()=>db.letters.length),initial);
await p.locator('[data-privacy-review] input').last().check();await p.locator('[name=subject]').fill('Повторная проверка');assert.equal(await p.locator('[data-privacy-review] input').count(),0);
await submit();await p.locator('[data-privacy-review] img').waitFor();const img=p.locator('[data-privacy-review] img');await img.click({position:{x:10,y:10}});await img.click({position:{x:80,y:80}});
for(const box of await p.locator('[data-privacy-review] input').all())await box.check();await submit();
await p.waitForTimeout(100);console.log(await p.locator('#modal').innerText());await p.waitForFunction(()=>!currentModal&&!pending);assert.equal(await p.evaluate(()=>db.letters[0].attachments[0].name),'Фото-1.jpg');assert.ok(await p.evaluate(async()=>{const img=new Image();img.src=db.letters[0].attachments[0].data;await img.decode();const c=document.createElement('canvas'),ctx=c.getContext('2d');ctx.drawImage(img,0,0);return ctx.getImageData(40,40,1,1).data[0]<35 && ctx.getImageData(110,110,1,1).data[0]>220}));console.log('Checked UK, OMSU, prescription, blocked PDF and sensitive TXT, photo review, invalidation and final journal entry.');
}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1});
