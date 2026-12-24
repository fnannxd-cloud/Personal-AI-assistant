import fs from 'node:fs';
const html=fs.readFileSync(new URL('../index.html',import.meta.url),'utf8');
const gs=fs.readFileSync(new URL('../cloud/Code.gs',import.meta.url),'utf8');
const worker=fs.readFileSync(new URL('../worker/app.py',import.meta.url),'utf8');
const assert=(c,m)=>{if(!c)throw new Error(m)};
for(const k of ['gmail','canva','figma','notion','slack','zoom','asana','monday','clickup','linear','atlassian','github','gitlab','sentry','vercel','cloudflare','huggingface','supabase','neon','airtable','box','hubspot','salesforce','intercom','stripe','paypal','shopify','square','zapier']){
 assert(html.includes(`['${k}'`)||html.includes(`'${k}'`), 'catalog chat '+k);
 assert(worker.includes(`"${k}"`), 'catalog worker '+k);}
assert((gs.match(/free: true/g)||[]).length===12,'12 free advisors');
assert(gs.includes("name: 'DeepSeek'")&&/DeepSeek[^}]*free: false/.test(gs),'deepseek disabled paid');
assert(gs.includes('ALLOW_PAID_ADVISORS'),'paid gate');
assert(gs.includes('classifySensitivity_')&&gs.includes('sanitizeForAdvisor_')&&gs.includes('PrivacyAudit'),'privacy server');
assert(html.includes('classifySensitivity')&&html.includes('sanitizeForAdvisor')&&html.includes('privacyAudit'),'privacy chat');
assert(gs.includes('OPEN_SOURCE_UNTRUSTED')&&gs.includes('enabled: false'),'open source disabled');
// extract classify/sanitize from chat and run
const m=html.match(/function classifySensitivity[\s\S]*?function auditPrivacy/);
assert(m,'extract privacy');
const fn=new Function(m[0].replace(/function auditPrivacy$/,'')+';return {classifySensitivity,sanitizeForAdvisor};')();
assert(fn.classifySensitivity('ما عاصمة مصر؟')==='public','public');
assert(fn.classifySensitivity('إيميلي a@b.com')==='personal','personal');
assert(fn.classifySensitivity('api_key: abc123')==='secret','secret');
const clean=fn.sanitizeForAdvisor('a@b.com 01012345678 api_key: xyz');
assert(!clean.includes('a@b.com')&&!clean.includes('01012345678')&&!clean.includes('xyz'),'sanitize '+clean);
console.log('privacy-catalog fixtures PASS');
