/* Fixtures: كوتا Gemini لكل موديل، تنقّل بين الموديلات والمستشارين،
   رد عربي قصير بدل الخطأ الخام، وسؤال حالة الجلسة محلي من غير مستشار.
   تشغيل: node tests/quota-fixtures.mjs */
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert';

const root = new URL('..', import.meta.url).pathname;
const quotaMsg = 'You exceeded your current quota, please check your plan and billing details. ' +
  'Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, ' +
  'limit: 20, model: gemini-3.8-flash, description: Generate content requests per day limit exceeded ' +
  'on Free Tier. Please retry in 17h3m31.815009511s.';
const rawFragments = ['exceeded your current quota', 'generativelanguage', 'Please retry', 'billing'];

/* ---------- cloud/Code.gs في بيئة Apps Script وهمية ---------- */
function loadCodeGs(props, fetchImpl, employeeRows) {
  const store = { ...props };
  const calls = [];
  const ctx = {
    console,
    PropertiesService: { getScriptProperties: () => ({
      getProperty: k => store[k] ?? null,
      setProperty: (k, v) => { store[k] = String(v); },
    }) },
    UrlFetchApp: { fetch: (url, opt) => { calls.push(url); return fetchImpl(url, opt); } },
    HtmlService: {}, ContentService: {}, ScriptApp: {}, DriveApp: {},
    SpreadsheetApp: {}, Utilities: {}, Session: {}, GmailApp: {}, MimeType: {},
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(root + 'cloud/Code.gs', 'utf8'), ctx);
  ctx.sheetRows_ = name => name === 'Employee' ? (employeeRows || []) : [];
  ctx.logQuota_ = () => {}; ctx.logProvider_ = () => {}; ctx.saveResult_ = () => {};
  return { ctx, calls, store };
}
const res = (code, obj) => ({ getResponseCode: () => code, getContentText: () => JSON.stringify(obj) });
const geminiOk = text => res(200, { candidates: [{ content: { parts: [{ text }] } }] });
const geminiQuota = () => res(429, { error: { message: quotaMsg } });

// ١) موديل كوتا -> الموديل اللي بعده بنفس المفتاح يرد، مع تهدئة للأول
{
  const { ctx, calls, store } = loadCodeGs({ GEMINI_API_KEY: 'k' },
    url => url.includes('gemini-3.5-flash-lite') ? geminiQuota() : geminiOk('رد الموديل التاني'));
  const out = ctx.chat_({ text: 'ازيك' });
  assert.equal(out.text, 'رد الموديل التاني');
  assert.equal(out.model, 'gemini-2.5-flash-lite');
  assert.equal(calls.length, 2);
  assert.ok(JSON.parse(store.ADVISOR_COOLDOWN)['Gemini|gemini-3.5-flash-lite'] > Date.now());
  console.log('PASS cloud: quota model -> next Gemini model');
}
// ٢) كل الموديلات كوتا -> عربي قصير + وقت إعادة، من غير خطأ خام
{
  const { ctx } = loadCodeGs({ GEMINI_API_KEY: 'k' }, () => geminiQuota());
  const out = ctx.chat_({ text: 'ازيك' });
  assert.equal(out.quota, true);
  assert.ok(out.text.includes('حصة المستشار المجانية خلصت'));
  assert.ok(out.text.includes('17 ساعة'));
  assert.ok(Math.abs(out.retryAfterMs - (17 * 3600 + 3 * 60 + 31.815) * 1000) < 2000);
  for (const f of rawFragments) assert.ok(!out.text.includes(f), 'raw leaked: ' + f);
  console.log('PASS cloud: all quota -> short Arabic + retry time');
}
// ٣) Gemini كله كوتا + Groq مربوط -> Groq يرد
{
  const { ctx } = loadCodeGs({ GEMINI_API_KEY: 'k', GROQ_API_KEY: 'g' },
    url => url.includes('generativelanguage') ? geminiQuota()
      : res(200, { choices: [{ message: { content: 'رد Groq' } }] }));
  const out = ctx.chat_({ text: 'ازيك' });
  assert.equal(out.text, 'رد Groq');
  assert.equal(out.provider, 'Groq');
  console.log('PASS cloud: Gemini quota -> other advisor');
}
// ٤) سؤال حالة الجلسة محلي، المستشار ما يتناداش أصلًا
{
  const { ctx, calls } = loadCodeGs({ GEMINI_API_KEY: 'k' },
    () => { throw new Error('advisor must not be called'); },
    [[new Date(), 'employee@example.com', 'canva.com: محظور عند تحقق الموقع (Cloudflare) — مش مسجل دخوله']]);
  const out = ctx.chat_({ text: 'هو انت كده سجلت دخول بالفعل ولا واقف عند التحقق ؟' });
  assert.equal(out.local, true);
  assert.ok(out.text.includes('واقف عند تحقق الموقع'));
  assert.equal(calls.length, 0);
  console.log('PASS cloud: session question answered locally');
}

/* ---------- index.html: استخراج الدوال النقية وتجربتها ---------- */
const html = fs.readFileSync(root + 'index.html', 'utf8');
function extractFn(src, name) {
  const i = src.search(new RegExp('(?:async\\s+)?function\\s+' + name + '\\s*\\('));
  assert.ok(i >= 0, 'missing ' + name);
  let j = src.indexOf('{', i), depth = 0;
  for (let k = j; k < src.length; k++) {
    if (src[k] === '{') depth++;
    if (src[k] === '}' && --depth === 0) return src.slice(i, k + 1);
  }
  throw new Error('unbalanced ' + name);
}
function loadChat({ cloud, brain, employee, fetchImpl }) {
  const data = { brain: brain || {}, quotaCooldown: {}, browserJobs: [] };
  const calls = [];
  const ctx = {
    console, URL,
    PERSONA: 'persona',
    EMPLOYEE_SITES: [{ name: 'Canva', aliases: ['كانفا', 'canva'], url: 'https://www.canva.com/' }],
    store: { get: (k, d) => data[k] ?? d, set: (k, v) => { data[k] = v; } },
    employeeIdentity: () => employee || null,
    cloudCall: async () => cloud || null,
    fetchT: async (url, opt) => { calls.push(url); return fetchImpl(url, opt); },
    lastAdvisorNotice: null,
  };
  vm.createContext(ctx);
  const names = ['normQ', 'siteHost', 'isSessionStatusQuestion', 'sessionStatusAnswers',
    'isQuotaMsg', 'isRawProviderError', 'parseRetryMs', 'humanRetryAr', 'quotaNoticeAr',
    'noteQuota', 'quotaCooldown', 'modelCoolingLeft', 'setModelCooldown', 'isCorrectionMsg', 'taskTier', 'advisorText'];
  vm.runInContext("const GEMINI_FAST_MODELS=['gemini-3.5-flash-lite','gemini-2.5-flash-lite','gemini-3.8-flash','gemini-2.5-flash'];const GEMINI_STRONG_MODELS=['gemini-2.5-pro','gemini-3.8-flash'];\n"+names.map(n => extractFn(html, n)).join('\n'), ctx);
  return { ctx, calls, data };
}
const fetchRes = (ok, status, obj) => ({ ok, status, json: async () => obj });

// ٥) سيرفر قديم بيرجع خطأ خام + مفتاح مباشر: كوتا موديل -> اللي بعده يرد
{
  const { ctx, calls } = loadChat({
    cloud: { text: 'المستشارين كلهم تعبانين دلوقتي يا صاحبي (Gemini: ' + quotaMsg + ')' },
    brain: { key: 'k' },
    fetchImpl: url => url.includes('gemini-3.5-flash-lite')
      ? fetchRes(false, 429, { error: { message: quotaMsg } })
      : fetchRes(true, 200, { candidates: [{ content: { parts: [{ text: 'رد مباشر' }] } }] }),
  });
  const t = await ctx.advisorText('ازيك');
  assert.equal(t, 'رد مباشر');
  assert.equal(calls.length, 2);
  console.log('PASS chat: raw cloud error swallowed, next model answers');
}
// ٦) كوتا من السيرفر ومفيش بديل -> ملحوظة عربية قصيرة بوقت إعادة
{
  const { ctx } = loadChat({ cloud: { quota: true, retryAfterMs: 17 * 3600000, text: 'x' } });
  const t = await ctx.advisorText('ازيك');
  assert.equal(t, null);
  assert.ok(ctx.lastAdvisorNotice.text.includes('حصة المستشار المجانية خلصت'));
  assert.ok(ctx.lastAdvisorNotice.text.includes('17 ساعة'));
  for (const f of rawFragments) assert.ok(!ctx.lastAdvisorNotice.text.includes(f));
  console.log('PASS chat: quota notice is short Arabic');
}
// ٧) سؤال التحقق محلي، والأمر وقائمة الجلسات ما يتبلعوش
{
  const employee = { email: 'employee@example.com', sessions: {
    'canva.com': { site: 'Canva', status: 'محظور عند تحقق الموقع (Cloudflare) — مش مسجل دخوله', at: '2026-12-24T16:51:00' } } };
  const { ctx } = loadChat({ employee });
  assert.equal(ctx.isSessionStatusQuestion('هو انت كده سجلت دخول بالفعل ولا واقف عند التحقق ؟'), true);
  assert.equal(ctx.isSessionStatusQuestion('سجل دخول الموظف فى كانفا'), false);
  assert.equal(ctx.isSessionStatusQuestion('حالة جلسات الموظف'), false);
  const answers = ctx.sessionStatusAnswers('هو انت سجلت دخول ولا واقف عند التحقق؟');
  assert.ok(answers[0].includes('لسه ما سجلش دخوله'));
  assert.ok(answers[0].includes('Cloudflare'));
  assert.ok(Math.abs(ctx.parseRetryMs(quotaMsg) - (17 * 3600 + 3 * 60 + 31.815) * 1000) < 2000);
  console.log('PASS chat: session question local, command preserved');
}
console.log('ALL QUOTA FIXTURES PASS');
