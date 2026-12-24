/* Fixtures: ربط n8n بالشات، تشغيل سير عمل Webhook، وحالته في حالة النوم.
   تشغيل: node tests/n8n-fixtures.mjs */
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert';

const root = new URL('..', import.meta.url).pathname;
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
function loadChat(fetchImpl) {
  const data = {};
  const calls = [];
  const ctx = {
    console, URL, Date, JSON, Promise,
    store: { get: (k, d) => data[k] ?? d, set: (k, v) => { data[k] = v; } },
    reply: t => t,
    taskReply: async (label, steps, fn) => fn(),
    workerDevices: () => data.worker?.url ? [{ url: data.worker.url, token: '' }] : [],
    workerCfg: () => data.worker?.url ? data.worker : null,
    workerTool: async (name, args) => {
      calls.push({ tool: name, args });
      if (name === 'n8n_webhook' && data.failWebhook)
        throw new Error('n8n الداخلي رد بخطأ 404');
      return { json: { ok: true, engine: 'builtin',
        message: 'سير العمل المدمج شغال يا صاحبي 🔀' } };
    },
    wakeReply: async () => 'WAKE',
    geminiPlan: async () => ({ brain: 'Gemini', plan: { summary: 'خطة', steps: [] } }),
    planText: () => '🧠 خطة Gemini',
    fetchT: async (url, opt) => { calls.push({ url, opt }); return fetchImpl(url, opt); },
  };
  vm.createContext(ctx);
  const names = ['normQ', 'n8nCfg', 'n8nBase', 'saveN8n', 'n8nGuide',
    'n8nConnectReply', 'n8nRunReply', 'n8nHealth', 'n8nCommand',
    'wakeCheck', 'wakeStatusText'];
  vm.runInContext(names.map(n => extractFn(html, n)).join('\n'), ctx);
  return { ctx, calls, data };
}
const res = (ok, status, text) => ({ ok, status, text: async () => text });

// ١) «اربط n8n» + رابط: بيتحفظ وبيتقال اتربط
{
  const { ctx, data } = loadChat(async () => res(true, 200, '{}'));
  const t = ctx.n8nCommand('اربط n8n https://fnann-personal-assistant-n8n.hf.space/', null);
  assert.ok(t.includes('n8n اتربط'));
  assert.equal(data.n8n.url, 'https://fnann-personal-assistant-n8n.hf.space');
  assert.equal(data.n8n.path, 'assistant');
  console.log('PASS n8n: connect saves URL');
}
// ٢) ربط من غير رابط: إرشادات، وتشغيل من غير ربط: إرشادات
{
  const { ctx } = loadChat(async () => res(true, 200, '{}'));
  assert.ok(ctx.n8nCommand('اربط n8n', null).includes('جهاز الكلود'));
  assert.ok(ctx.n8nCommand('شغّل سير عمل n8n', null).includes('اربط جهاز الكلود'));
  console.log('PASS n8n: guidance when not connected');
}
// ٣) تشغيل افتراضي: بينادي webhook/assistant بالسر ويرجع النتيجة
{
  const { ctx, calls } = loadChat(async () =>
    res(true, 200, JSON.stringify({ message: 'خلصت يا صاحبي' })));
  ctx.saveN8n('https://x-n8n.hf.space/', 'assistant', 's3cret');
  const t = await ctx.n8nCommand('شغّل سير عمل n8n', null);
  assert.ok(t.includes('خلصت يا صاحبي'));
  assert.equal(calls[0].url, 'https://x-n8n.hf.space/webhook/assistant');
  assert.equal(calls[0].opt.headers['x-n8n-secret'], 's3cret');
  assert.equal(JSON.parse(calls[0].opt.body).source, 'assistant-chat');
  console.log('PASS n8n: run default webhook with secret');
}
// ٤) مسار مسمى + 404: من غير جهاز كلود خطأ عربي، ومعاه احتياطي مدمج ناجح
{
  const { ctx, calls } = loadChat(async () => res(false, 404, 'not found'));
  ctx.saveN8n('https://x-n8n.hf.space', 'assistant', '');
  await assert.rejects(() => ctx.n8nCommand('شغّل سير عمل n8n news', null),
    /مش مفعّل/);
  assert.equal(calls[0].url, 'https://x-n8n.hf.space/webhook/news');
  console.log('PASS n8n: named path, 404 explained in Arabic');
}
{
  const { ctx, calls, data } = loadChat(async () => res(false, 404, 'not found'));
  data.worker = { url: 'https://worker.hf.space' };
  ctx.saveN8n('https://x-n8n.hf.space', 'assistant', '');
  const t = await ctx.n8nCommand('شغّل سير عمل n8n', null);
  assert.ok(t.includes('سير العمل المدمج شغال'));
  assert.ok(t.includes('404'));
  assert.ok(calls.some(c => c.tool === 'workflow_run'));
  console.log('PASS n8n: external 404 falls back to builtin success');
}
// ٤ب) مدمج: n8n_webhook وقع 404 -> workflow_run ينجح بملحوظة صريحة
{
  const { ctx, calls, data } = loadChat(async () => res(true, 200, '{}'));
  data.worker = { url: 'https://worker.hf.space' };
  data.failWebhook = true;
  const t = await ctx.n8nCommand('شغّل سير عمل n8n', null);
  assert.ok(t.includes('سير العمل المدمج شغال'));
  assert.ok(t.includes('نفّذت بالمدمج'));
  assert.deepEqual(calls.map(c => c.tool), ['n8n_webhook', 'workflow_run']);
  console.log('PASS n8n: embedded 404 falls back to builtin success');
}
// ٥) حالة النوم تشمل n8n صاحي/نايم
{
  const { ctx } = loadChat(async url =>
    url.endsWith('/healthz') ? res(true, 200, 'ok') : res(false, 503, ''));
  ctx.saveN8n('https://x-n8n.hf.space', 'assistant', '');
  const rec = await ctx.wakeCheck('test');
  assert.equal(rec.devices.length, 1);
  assert.equal(rec.devices[0].name, 'n8n');
  assert.equal(rec.any_awake, true);
  assert.ok(ctx.wakeStatusText(rec).includes('🔀 n8n: صاحي'));
  console.log('PASS n8n: wake status includes n8n');
}
// ٦) توجيه: حالة n8n -> إيقاظ، وكلام مالوش علاقة -> null
{
  const { ctx } = loadChat(async () => res(true, 200, '{}'));
  assert.equal(await ctx.n8nCommand('حالة n8n', null), 'WAKE');
  assert.equal(ctx.n8nCommand('اعملى ملف ورد عن إدارة الوقت', null), null);
  console.log('PASS n8n: routing');
}
console.log('ALL n8n fixtures PASS');
