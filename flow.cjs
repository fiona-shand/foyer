const {JSDOM}=require('jsdom'), assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const url='http://127.0.0.1:8172'
const proc=spawn('python',['-m','uvicorn','main:app','--port','8172'],{env:{...process.env,FOYER_DB:'test-flow-'+process.pid+'.db',ELEVENLABS_API_KEY:''},stdio:'inherit'})
async function until(check){
 for(let i=0;i<80;i++){if(await check())return;await new Promise(r=>setTimeout(r,50))}
 throw Error('Timed out: '+check)
}
async function run(){
 await until(()=>fetch(url).then(r=>r.ok).catch(()=>false))
 const dom=await JSDOM.fromURL(url,{runScripts:'dangerously',beforeParse(w){w.AbortSignal=AbortSignal;w.fetch=(path,opt)=>fetch(url+path,opt)}})
 const doc=dom.window.document, $=id=>doc.getElementById(id)
 const day=$('brief').elements.day.value
 $("manual").click()
 $('guided').click()
 for(const v of ['Birthday dinner',day,'25','2000']){
 $('reply').value=v;$('dialog').requestSubmit()
 }
 await until(()=>!$('send').hidden)
 assert.match($('answer').textContent,/Garden Room.*1,500/)
 const guests=$('brief').elements.guests
 guests.value='30';guests.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
 assert.ok($('send').hidden)
 $('brief').requestSubmit()
 await until(()=>!$('send').hidden)
 assert.match($('answer').textContent,/1,650/)
 $('send').click()
 await until(()=>$('notice').textContent.includes('saved'))
 $('reviewBtn').click()
 await until(()=>doc.querySelector('article button'))
 doc.querySelector('article button').click()
 await until(()=>doc.querySelector('article textarea')?.readOnly)
 console.log('PASS guided intake, corrected quote, review and approval')
 const parsed=dom.window.extract("I am planning a birthday dinner for 25 people on Friday, the 12th of March, 2027, and my budget is 2,000 pounds.")
 assert.deepEqual(JSON.parse(JSON.stringify(parsed)),{occasion:"birthday dinner",day:"2027-03-12",guests:25,budget:2000})
 assert.equal(Object.keys(dom.window.extract("Yep.")).length,0)
 const aliases=dom.window.toolBrief({event_type:'birthday party',event_date:'2026-12-25',guest_count:2,budget_gbp:100})
 assert.deepEqual({...aliases},{occasion:'birthday party',day:'2026-12-25',guests:2,budget:100})
 dom.window.close()
}
run().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>proc.kill())
proc.on('exit',()=>require('fs').rmSync('test-flow-'+process.pid+'.db',{force:true}))
