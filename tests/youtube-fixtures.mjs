/* Fixtures: قناة يوتيوب في الشات (YouTube Data API).
   تشغيل: node tests/youtube-fixtures.mjs */
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert';

const root = new URL('..', import.meta.url).pathname;
const html = fs.readFileSync(root + 'index.html', 'utf8');
assert.ok(html.includes('id="mYouTubeChannel"'), 'menu button missing');
assert.ok(html.includes('📺 قناة يوتيوب'), 'menu label missing');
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
  const data = { worker: { url: 'https://dev.hf.space', token: 't' },
                 cloud: { url: 'https://cloud.example' } };
  const calls = [];
  const ctx = {
    console, URL, Date, JSON, Promise,
    document: { createElement: () => ({ appendChild() {}, style: {} }) },
    store: { get: (k, d) => data[k] ?? d, set: (k, v) => { data[k] = v; } },
    reply: t => t,
    taskReply: async (label, steps, fn) => fn(),
    workerCfg: () => data.worker?.url ? data.worker : null,
    cloudCall: async (action, payload) => {
      calls.push({ cloud: action, payload }); return { ok: true }; },
    geminiPlan: async () => ({ brain: 'Gemini',
      plan: { summary: 'خطة', steps: [] } }),
    planText: () => '🧠 خطة Gemini',
    lastMediaFile: { name: 'clip.mp4', type: 'video/mp4' },
    workerTool: async (name, args) => {
      calls.push({ tool: name, args });
      const action = args[0];
      if (action === 'status') return { json: {
        oauth_connected: true, oauth_client_set: true, api_key_set: true,
        channel_id: 'UC123', channel_title: 'قناتي',
        quota: 'كوتا ١٠٬٠٠٠ وحدة/يوم' } };
      if (action === 'connect_start') return { json: {
        authorize_url: 'https://accounts.google.com/o/oauth2/v2/auth?x=1' } };
      if (action === 'connect_finish') return { json: {
        connected: true, channel_id: 'UC123', channel_title: 'قناتي',
        note: 'قناة يوتيوب اتربطت 📺✅' } };
      if (action === 'search') return { json: { quota_cost: 100, results: [
        { title: 'فيديو', channel: 'قناة',
          url: 'https://www.youtube.com/watch?v=abc' }] } };
      if (action === 'upload') return { json: {
        url: 'https://www.youtube.com/watch?v=new1', quota_cost: 1600,
        note: 'الفيديو اترفع بخصوصية «private»' } };
      if (action === 'update') return { json: {
        url: 'https://www.youtube.com/watch?v=abc12345678',
        quota_cost: 50 } };
      if (action === 'disconnect') return { json: { note: 'فصلت القناة' } };
      return { json: {} };
    },
  };
  vm.createContext(ctx);
  const names = ['normQ', 'youtubeWorker', 'youtubeNeedWorker',
    'youtubeGuide', 'youtubeStatusText', 'youtubeRemember',
    'youtubePrivacy', 'youtubeCommand'];
  vm.runInContext('let ytPendingUpload=null;\n' +
    names.map(n => extractFn(html, n)).join('\n'), ctx);
  return { ctx, calls, data };
}

// ١) الإعدادات: إرشادات Google Cloud والأسرار بره الشات والكوتا
{
  const { ctx } = loadChat();
  const r = ctx.youtubeCommand('إعدادات قناة يوتيوب', null);
  assert.ok(r.includes('YouTube Data API v3') &&
            r.includes('YOUTUBE_OAUTH_CLIENT_SECRET') &&
            r.includes('مش في الشات') && r.includes('١٠٬٠٠٠'));
  console.log('PASS youtube: settings guide + secrets + quota');
}
// ٢) الحالة + حفظ حالة القناة في السحابة من غير أسرار
{
  const { ctx, calls, data } = loadChat();
  const r = await ctx.youtubeCommand('حالة قناة يوتيوب', null);
  assert.ok(r.includes('قناتي') && r.includes('مربوط ✅'));
  assert.equal(data.youtubeChannel.channel_id, 'UC123');
  const save = calls.find(c => c.cloud === 'saveYouTubeChannel');
  assert.ok(save && !JSON.stringify(save).match(/token|secret|key/i));
  console.log('PASS youtube: status + cloud state without secrets');
}
// ٣) الربط: رابط موافقة ثم إكمال من رابط الرجوع
{
  const { ctx, data } = loadChat();
  const r = await ctx.youtubeCommand('اربط قناة يوتيوب', null);
  assert.ok(r.text.includes('رابط الموافقة') && data.ytPendingConnect);
  const done = await ctx.youtubeCommand(
    'https://example.github.io/app/?code=abc&state=xyz', null);
  assert.ok(done.includes('اتربطت') && !data.ytPendingConnect);
  console.log('PASS youtube: OAuth connect start/finish');
}
// ٤) البحث
{
  const { ctx, calls } = loadChat();
  const r = await ctx.youtubeCommand('ابحث في يوتيوب عن عقارات مدينتي', null);
  assert.ok(r.includes('watch?v=abc') && r.includes('100'));
  assert.equal(calls.find(c => c.tool === 'youtube').args[1],
               'عقارات مدينتي');
  console.log('PASS youtube: search');
}
// ٥) الرفع: تجهيز خاص افتراضيًا، وتنفيذ بس بعد موافقة صريحة
{
  const { ctx, calls } = loadChat();
  const prep = ctx.youtubeCommand(
    'ارفع الفيديو ده على يوتيوب عنوانه شقة في مدينتي', null);
  assert.ok(prep.includes('الخصوصية: private') &&
            prep.includes('وافق على نشر يوتيوب'));
  assert.ok(!calls.some(c => c.args && c.args[0] === 'upload'));
  const r = await ctx.youtubeCommand('وافق على نشر يوتيوب', null);
  assert.ok(r.includes('watch?v=new1'));
  const up = calls.find(c => c.args && c.args[0] === 'upload');
  assert.equal(up.args[8], true);          // approved وصل للجهاز
  assert.equal(up.args[7], 'private');     // خاص افتراضيًا
  assert.ok(up.args[9] && up.args[9].__file);
  console.log('PASS youtube: upload approval gate + private default');
}
// ٦) التحديث: تجهيز ثم موافقة
{
  const { ctx, calls, data } = loadChat();
  const prep = ctx.youtubeCommand(
    'حدّث فيديو يوتيوب https://youtu.be/abc12345678 عنوانه عنوان جديد',
    null);
  assert.ok(prep.includes('وافق على تحديث يوتيوب'));
  assert.equal(data.ytPendingUpdate.videoId, 'abc12345678');
  const r = await ctx.youtubeCommand('وافق على تحديث يوتيوب', null);
  assert.ok(r.includes('اتحدّث'));
  assert.equal(calls.find(c => c.args && c.args[0] === 'update').args[8],
               true);
  console.log('PASS youtube: update approval gate');
}
// ٧) من غير جهاز كلود: إرشاد واضح
{
  const { ctx, data } = loadChat();
  data.worker = {};
  const r = ctx.youtubeCommand('حالة قناة يوتيوب', null);
  assert.ok(r.includes('جهاز الكلود') && r.includes('📺 قناة يوتيوب'));
  console.log('PASS youtube: needs worker');
}
console.log('ALL YOUTUBE FIXTURES PASS');
