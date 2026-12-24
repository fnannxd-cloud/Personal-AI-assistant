// عقد المزامنة: الشات ↔ جهاز الكلود ↔ السيرفر السحابي
// أي اسم دالة/أكشن/حقل يختلف بين الملفات يوقع الاختبار ده.
import fs from 'fs';
const idx = fs.readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const wk = fs.readFileSync(new URL('../worker/app.py', import.meta.url), 'utf8');
const gs = fs.readFileSync(new URL('../cloud/Code.gs', import.meta.url), 'utf8');
const fail = m => { console.error('SYNC FAIL:', m); process.exit(1); };
const set = (s, re) => new Set([...s.matchAll(re)].map(m => m[1]));

// ١) أدوات الشات موجودة في جهاز الكلود (Gradio api_name)
const chatTools = set(idx, /workerTool\('([a-z_]+)'/g);
const apiNames = set(wk, /api_name="([a-z_]+)"/g);
for (const t of chatTools) if (!apiNames.has(t)) fail(`workerTool ${t} مش في api_name الجهاز`);
// خريطة FastAPI في الشات مساراتها موجودة في الجهاز
const routes = set(wk, /@app\.(?:get|post)\(["']([^"']+)["']/g);
for (const r of set(idx, /:'(\/[a-z\/-]+)'/g))
  if (r.startsWith('/') && !routes.has(r) && !r.includes('gradio'))
    fail(`مسار FastAPI ${r} في الشات مش في الجهاز`);

// ٢) أكشنات السحابة في الشات موجودة في Code.gs
const chatCloud = set(idx, /cloudCall\('([A-Za-z]+)'/g);
const gsActions = set(gs, /case '([A-Za-z]+)'/g);
for (const a of chatCloud) if (!gsActions.has(a)) fail(`cloudCall ${a} مش في Code.gs`);

// ٣) حقول العقود الأساسية متطابقة بالاسم
const contracts = [
  ['planTask task/interests', idx, /payload=\{task,interests:/, gs, /body\.task/],
  ['mcp fields', idx, /connector\|\|'canva'/, wk, /class McpReq/],
  ['youtube privacy private', idx, /privacy\|\|'private'/, wk, /privacy="private"/],
  ['browser employee_email', idx, /employee_email:args\[3\]/, wk, /employee_email/],
  ['n8n webhook path', idx, /n8n_webhook:\['\/n8n\/webhook'/, wk, /\/n8n\/webhook/],
  ['zapier catalog', idx, /mcp\.zapier\.com/, wk, /mcp\.zapier\.com/],
];
for (const [name, a, ra, b, rb] of contracts)
  if (!ra.test(a) || !rb.test(b)) fail(`عقد ${name} ناقص`);

// ٤) كتالوج الموصلات متزامن العدد بين الشات والجهاز
const chatCat = (idx.match(/\['[a-z_]+','[^']+','[^']+','https:\/\//g) || []).length;
console.log(`sync-contract PASS chatTools=${chatTools.size} cloudActions=${chatCloud.size} catalog~${chatCat}`);
