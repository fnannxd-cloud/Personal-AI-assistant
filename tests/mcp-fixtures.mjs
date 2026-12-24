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
    cloudCall: async (action) => action === 'planTask'
      ? { brain: 'Gemini', plan: { goal: 'هدف', summary: 'خطة العقل',
          steps: [
            { tool: 'mcp', detail: 'انشر النتيجة على الموقع', needs_approval: false },
            { tool: 'browser', detail: 'افتح https://chatgpt.com وانسخ', needs_approval: false },
            { tool: 'browser', detail: 'اطلب كلمة السر من المستخدم', needs_approval: false },
          ] } }
      : null,
    advisorConnected: () => true,
    advisorText: async () => null,
    learnedList: () => [],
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
      if (action === 'list')
        return { json: { connectors: [
          { connector: 'canva', name: 'Canva', endpoint: 'https://mcp.canva.com/mcp', connected: !!data.mcpConnected },
          ...(data.added ? [{ connector: 'notion', name: 'Notion', endpoint: 'https://mcp.notion.com/mcp', connected: false }] : []),
        ] } };
      if (action === 'add') { data.added = true;
        return { json: { connector: 'notion', name: args[4] || 'Notion',
          endpoint: args[5], note: 'ضفت موصل MCP «Notion»' } }; }
      if (action === 'call')
        return { json: { text: 'نتيجة الأداة الرسمية' } };
      if (action === 'tools')
        return { json: { tools: [{ name: 'search', description: 'بحث' }] } };
      if (action === 'remove')
        return { json: { note: 'مسحت الموصل' } };
      return { json: {} };
    },
  };
  vm.createContext(ctx);
  const names = ['normQ', 'userInterests', 'interestsReply',
    'sanitizePlanClient', 'geminiPlan', 'planText', 'mcpWorker',
    'noOfficialMcpReply', 'mcpNeedWorker', 'mcpLocalList', 'mcpRememberLocal', 'mcpKeyFrom',
    'mcpCommand'];
  const consts = html.match(/const NO_MCP_SERVICES=\[[\s\S]*?\];/)[0] + '\n' + html.match(/const EMPLOYEE_CONSTITUTION=\[[\s\S]*?\];/)[0]
    + '\n' + html.match(/const MCP_CATALOG=\[[\s\S]*?\]\s*\.map\([^;]*;/)[0]
    + '\n' + html.match(/const MCP_ALIASES=\{[^}]*\};/)[0];
  vm.runInContext(consts + '\n' + names.map(n => extractFn(html, n)).join('\n'), ctx);
  return { ctx, calls, data };
}

// ١) حالة: مش مربوط، وبيتقال الخادم الرسمي
{
  const { ctx } = loadChat();
  const r = await ctx.mcpCommand('موصلات MCP', null);
  assert.ok(r.text.includes('mcp.canva.com/mcp') && r.text.includes('مش مربوط') && r.text.includes('ضيف موصل MCP'));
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
// ٧) إضافة موصل عام برابطه + ظهوره في السجل
{
  const { ctx, data } = loadChat();
  const r = await ctx.mcpCommand('ضيف موصل MCP اسمه Notion رابطه https://mcp.notion.com/mcp', null);
  assert.ok(r.text.includes('ضفت موصل') && data.mcpConnectors[0].key === 'notion');
  const list = await ctx.mcpCommand('موصلات MCP', null);
  assert.ok(list.text.includes('Notion') && list.text.includes('mcp.notion.com/mcp'));
  console.log('PASS mcp: add generic connector by URL + registry list');
}
// ٨) نداء أداة: تجهيز ثم موافقة صريحة ثم خطة Gemini مقيدة
{
  const { ctx, data, calls } = loadChat();
  data.mcpConnectors = [{ key: 'notion', name: 'Notion', endpoint: 'https://mcp.notion.com/mcp' }];
  const prep = ctx.mcpCommand('شغّل أداة search على موصل notion', null);
  assert.ok(prep.includes('موافقة صريحة') && data.mcpPendingCall.tool === 'search');
  const r = await ctx.mcpCommand('وافق على نداء MCP', null);
  assert.ok(r.text.includes('خطة Gemini') && r.text.includes('نتيجة الأداة الرسمية'));
  assert.ok(!r.text.includes('chatgpt.com') && !r.text.includes('كلمة السر من المستخدم'));
  assert.ok(r.text.includes('محتاجة موافقتك')); // النشر اتفرضت عليه الموافقة
  const call = calls.find(c => c.args[0] === 'call');
  assert.equal(call.args[8], true); // approved وصل للجهاز
  console.log('PASS mcp: tool call approval + Gemini plan sanitized');
}
// ٩) اهتمامات المستخدم تتحفظ للعقل
{
  const { ctx, data } = loadChat();
  const r = ctx.interestsReply('اهتم بالعقارات في مدينتي', null);
  assert.ok(r.includes('حفظت اهتمامك') && data.interests.length === 1);
  console.log('PASS brain: interests saved for Gemini');
}
// ١٠) صيغة ربط عادية لخدمة كتالوج = موصّل رسمي، مش فتح موقع
{
  for (const [phrase, key] of [
    ['اربط كانفا', 'canva'], ['اربط مع كانفا', 'canva'],
    ['اربط نوشن', 'notion'], ['اربط جيميل', 'gmail'],
    ['اربط zapier', 'zapier'], ['اربط زابير', 'zapier'],
    ['اربط موصل notion', 'notion'],
  ]) {
    const { ctx, data, calls } = loadChat();
    const r = await ctx.mcpCommand(phrase, null);
    assert.ok(r && r.text.includes('موافقة'), phrase);
    assert.equal(data.mcpPendingConnect.key, key, phrase);
    assert.equal(calls[0].args[0], 'connect_start', phrase);
    assert.equal(calls[0].args[3], key, phrase);
  }
  console.log('PASS mcp: plain connect phrases route to official MCP');
}
// ١١) الربط MCP رسمي فقط: موقع/متصفح لخدمة كتالوج = رسمي، وبلا MCP = رد صريح
{
  for (const phrase of ['اربط موقع كانفا', 'اربط كانفا على المتصفح']) {
    const { ctx, data, calls } = loadChat();
    const r = await ctx.mcpCommand(phrase, null);
    assert.ok(r && r.text.includes('موافقة'), phrase);
    assert.equal(data.mcpPendingConnect.key, 'canva', phrase);
    assert.equal(calls[0].args[0], 'connect_start', phrase);
  }
  for (const phrase of ['اربط فيسبوك', 'اربط انستجرام', 'اربط يوتيوب', 'اربط موقع https://example.com']) {
    const { ctx, calls } = loadChat();
    const r = ctx.mcpCommand(phrase, null);
    assert.ok(r && r.includes('مالهاش موصّل MCP رسمي') && r.includes('مهمة متصفح موظف'), phrase);
    assert.equal(calls.length, 0, phrase); // ما فتحش موقع كموصّل
  }
  console.log('PASS mcp: official-only connect, no-MCP explicit reply');
}
console.log('ALL MCP FIXTURES PASS');
