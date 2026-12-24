import fs from 'node:fs';import vm from 'node:vm';import assert from 'node:assert';
const root=new URL('..',import.meta.url).pathname;
function load(props,fetchImpl){const store={...props},calls=[];
 const ctx={console,PropertiesService:{getScriptProperties:()=>({getProperty:k=>store[k]??null,setProperty:(k,v)=>store[k]=String(v)})},
 UrlFetchApp:{fetch:(u,o)=>{calls.push({u,o});return fetchImpl(u,o);}},HtmlService:{},ContentService:{},ScriptApp:{},DriveApp:{},SpreadsheetApp:{},Utilities:{},Session:{},GmailApp:{},MimeType:{}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync(root+'cloud/Code.gs','utf8'),ctx);
 ctx.sheetRows_=()=>[];ctx.logQuota_=()=>{};ctx.logProvider_=()=>{};ctx.saveResult_=()=>{};
 ctx.sheet_=()=>({appendRow:()=>{}});return{ctx,calls,store};}
const res=(c,o)=>({getResponseCode:()=>c,getContentText:()=>JSON.stringify(o)});
const ok=t=>res(200,{candidates:[{content:{parts:[{text:t}]}}]});
// fast -> lite first, short output
{const{ctx,calls}=load({GEMINI_API_KEY:'k'},()=>ok('تمام'));
 const out=ctx.chat_({text:'ازيك'});assert.equal(out.tier,'fast');
 assert.ok(calls[0].u.includes('gemini-3.5-flash-lite'));
 assert.equal(JSON.parse(calls[0].o.payload).generationConfig.maxOutputTokens,512);
 assert.ok(typeof out.latencyMs==='number');console.log('PASS fast lite');}
// important -> strong pro first
{const{ctx,calls}=load({GEMINI_API_KEY:'k'},()=>ok('تحليل'));
 const out=ctx.chat_({text:'حلل العقد ده بدقة وقارن البنود'});assert.equal(out.tier,'strong');
 assert.ok(calls[0].u.includes('gemini-2.5-pro'));console.log('PASS strong important');}
// correction -> strong + previous context + learn
{const{ctx,calls}=load({GEMINI_API_KEY:'k'},()=>ok('الصح كذا'));
 const out=ctx.chat_({text:'انت عملت حاجة غلط',correction:true,previousQuestion:'س؟',previousAnswer:'غلط'});
 assert.equal(out.tier,'strong');assert.equal(out.correction,true);
 assert.ok(calls[0].u.includes('gemini-2.5-pro'));
 assert.ok(JSON.parse(calls[0].o.payload).contents[0].parts[0].text.includes('الرد الغلط'));
 console.log('PASS correction strong');}
// quota on lite -> next fast model
{const{ctx,calls}=load({GEMINI_API_KEY:'k'},u=>u.includes('3.5-flash-lite')?res(429,{error:{message:'quota retry in 60s'}}):ok('تاني'));
 const out=ctx.chat_({text:'ازيك'});assert.equal(out.text,'تاني');assert.equal(calls.length,2);
 console.log('PASS quota switch');}
// secret blocked, no call
{const{ctx,calls}=load({GEMINI_API_KEY:'k'},()=>ok('x'));
 const out=ctx.chat_({text:'api_key: abcdefghijklmnop'});assert.equal(out.privacy,'secret-blocked');assert.equal(calls.length,0);
 console.log('PASS privacy');}
// chat html markers
const html=fs.readFileSync(root+'index.html','utf8');
for(const m of ['GEMINI_FAST_MODELS','GEMINI_STRONG_MODELS','isCorrectionMsg','lastExchange','بيصلّح بالنسخة الأقوى'])assert.ok(html.includes(m),m);
console.log('PASS chat markers');
