const {JSDOM}=require('jsdom'), assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const url='http://127.0.0.1:8173'
const proc=spawn('python',['-m','uvicorn','main:app','--port','8173'],{env:{...process.env,FOYER_VENUE:'juniper-yard',FOYER_DB:'test-venue-'+process.pid+'.db',ELEVENLABS_API_KEY:''},stdio:'inherit'})
async function until(check){
 for(let i=0;i<80;i++){if(await check())return;await new Promise(r=>setTimeout(r,50))}
 throw Error('Timed out: '+check)
}
async function run(){
 await until(()=>fetch(url).then(r=>r.ok).catch(()=>false))
 const dom=await JSDOM.fromURL(url,{runScripts:'dangerously',beforeParse(w){w.AbortSignal=AbortSignal;w.fetch=(path,opt)=>fetch(url+path,opt)}})
 const doc=dom.window.document, $=id=>doc.getElementById(id)
 assert.equal(doc.title,'Foyer · Juniper Yard')
 assert.match(doc.getElementById('help').textContent,/Iris.*dollars/s)
 const reads=(text,want)=>assert.deepEqual(JSON.parse(JSON.stringify(dom.window.extract(text,new Date(2026,11,23)))),want,text)
 reads("A holiday party for thirty people on January 8th, budget is five thousand dollars",{day:"2027-01-08",occasion:"holiday party",guests:30,budget:5000})
 reads("My budget is two thousand, five hundred dollars",{budget:2500})
 reads("Christmas Day 2026, about $2,027",{day:"2026-12-25",budget:2027})
 $('manual').click()
 const fields=$('brief').elements,friday=new Date();friday.setDate(friday.getDate()+21+(5-friday.getDay()+7)%7)
 for(const [key,value] of Object.entries({occasion:'Engagement party',day:dom.window.eval('isoDay')(friday),guests:'25',budget:'100'}))fields[key].value=value
 $('brief').requestSubmit()
 await until(()=>!$('send').hidden)
 assert.match($('answer').textContent,/closest alternatives.*\$3,360/)
 console.log('PASS second venue from config alone')
 dom.window.close()
}
run().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>proc.kill())
proc.on('exit',()=>require('fs').rmSync('test-venue-'+process.pid+'.db',{force:true}))
