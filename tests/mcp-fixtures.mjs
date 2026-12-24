/* Fixtures: موصلات MCP الرسمية في الشات (Canva OAuth).
   تشغيل: node tests/mcp-fixtures.mjs */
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
function loadChat() {
  const data = { worker: { url: 'https://dev.hf.space', token: 't' } };
  const calls = [];
  const ctx = {
    console, URL, Date, JSON, Promise,
    document: { createElement: () => ({ appendChild() {}, style: {} }) },
    store: { get: (k, d) => data[k] ?? d, set: (k, v) => { data[k] = v; } },
    reply: t => t,
    taskReply: async (label, steps, fn) => fn(),
    workerCfg: () => data.worker?.url ? data.worker : null,
    workerTool: async (name, args) => {
      calls.push({ tool: name, args });
      const action = args[0];
      if (action === 'status')
        return { json: { connected: !!data.mcpConnected,
          endpoint: 'https://mcp.canva.com/mcp', note: 'حالة' } };
      if (action === 'connect_start')
        return { json: { authorize_url: 'https://mcp.canva.com/authorize?x=1' } };
      if (action === 'connect_finish')
        return { json: { connected: true, note: 'التوكن على الجهاز' } };
      if (action === 'design')
        return { json: { design_url: 'https://www.canva.com/design/ABC',
          export_url: 'https://export.example/x.png' } };
      if (action === 'disconnect')
        return { json: { note: 'شيله من الأسرار كمان' } };
      return { json: {} };
    },
  };
  vm.createContext(ctx);
  const names = ['normQ', 'mcpWorker', 'mcpNeedWorker', 'mcpCommand'];
  vm.runInContext(names.map(n => extractFn(html, n)).join('\n'), ctx);
  return { ctx, calls, data };
}

// ١) حالة: مش مربوط، وبيتقال الخادم الرسمي
{
  const { ctx } = loadChat();
  const r = await ctx.mcpCommand('موصلات MCP', null);
  assert.ok(r.text.includes('mcp.canva.com/mcp') && r.text.includes('مش مربوط'));
  console.log('PASS mcp: status not connected');
}
// ٢) ربط: رابط موافقة OAuth وحالة انتظار الكود
{
  const { ctx, data } = loadChat();
  const r = await ctx.mcpCommand('اربط كانفا الرسمي', null);
  assert.ok(r.text.includes('موافقة') && data.mcpPendingConnect);
  console.log('PASS mcp: connect_start authorize');
}
// ٣) لصق رابط الرجوع: إكمال الربط ومسح الانتظار
{
  const { ctx, data, calls } = loadChat();
  data.mcpPendingConnect = { at: 'x' };
  const r = await ctx.mcpCommand(
    'https://fnannxd-cloud.github.io/Personal-AI-assistant/?code=abc123&state=xyz', null);
  assert.ok(r.text.includes('اتربط') && !data.mcpPendingConnect);
  assert.equal(calls[0].args[0], 'connect_finish');
  console.log('PASS mcp: connect_finish from redirect URL');
}
// ٤) موافقة إنشاء تصميم رسمي: بينفذ ويرجع الروابط
{
  const { ctx, data } = loadChat();
  data.mcpPendingDesign = { brief: 'بوستر عقار' };
  const r = await ctx.mcpCommand('وافق على إنشاء تصميم Canva الرسمي', null);
  assert.ok(r.text.includes('canva.com/design/ABC') && !data.mcpPendingDesign);
  console.log('PASS mcp: approved official design');
}
// ٥) فصل
{
  const { ctx } = loadChat();
  const r = await ctx.mcpCommand('افصل كانفا الرسمي', null);
  assert.ok(r.text.includes('فصلت'));
  console.log('PASS mcp: disconnect');
}
// ٦) من غير جهاز كلود: إرشاد واضح والبديل المدمج
{
  const { ctx, data } = loadChat();
  data.worker = {};
  const r = ctx.mcpCommand('اربط كانفا الرسمي', null);
  assert.ok(r.includes('جهاز الكلود') && r.includes('المدمج'));
  console.log('PASS mcp: needs worker, fallback noted');
}
console.log('ALL MCP FIXTURES PASS');
