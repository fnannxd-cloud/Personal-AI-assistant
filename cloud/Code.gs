/**
 * مساعدي الشخصي — السيرفر السحابي المجاني (Google Apps Script)
 * يشتغل ٢٤ ساعة على حساب جوجل بتاعك، حتى وجهازك مقفول.
 * المفاتيح في Script Properties بس، عمرها ما تتحط في الكود.
 * الخصائص: SHARED_SECRET + مفاتيح المستشارين (كلها اختيارية، اللي من غير مفتاح بيعدي):
 *           GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY, CEREBRAS_API_KEY,
 *           MISTRAL_API_KEY, COHERE_API_KEY, TOGETHER_API_KEY, DEEPSEEK_API_KEY,
 *           SAMBANOVA_API_KEY, NVIDIA_API_KEY, GITHUB_MODELS_TOKEN,
 *           CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID, HF_TOKEN
 *           ولكل مستشار خاصية موديل اختيارية زي GROQ_MODEL.
 *           NOTIFY_EMAIL (اختياري، الافتراضي إيميلك)
 *           WORKER_URL + WORKER_SECRET (اختياري: جهاز الكلود للأدوات التقيلة)
 *           WORKER_URL_2 (احتياطي) + N8N_URL (اختياري: ذراع أتمتة n8n)
 *           يوتيوب (اختياري): YOUTUBE_API_KEY + YOUTUBE_OAUTH_CLIENT_ID +
 *           YOUTUBE_OAUTH_CLIENT_SECRET + YOUTUBE_OAUTH_REFRESH_TOKEN +
 *           YOUTUBE_CHANNEL_ID + YOUTUBE_OAUTH_REDIRECT_URI — الأسرار هنا
 *           أو في أسرار جهاز الكلود، عمرها ما تعدي على الشات.
 *           منظومة إيقاظ متبادلة: تريجر كل ٣٠ دقيقة يفحص الجهازين وn8n،
 *           يسجل الحالة في شيت KeepAlive وينبّه بالإيميل لو الكل نام.
 */

var PERSONA = 'إنت صاحب ومساعد شخصي، بتكلم مصري بسيط، بتخاطب المستخدم يا صاحبي، بتنفذ على طول. رد على قد السؤال بالظبط: لو السؤال بسيط رد في سطر أو سطرين، ممنوع الحشو والمحاضرات والكلام بره الموضوع. لو مش فاهم قصد صاحبك اسأله سؤال توضيحي واحد قصير. لو شايفه بيعمل حاجة غلط قوله بإحساس الصداقة مش بمحاضرة.';

/* دستور الموظف: Gemini هو العقل الكلي والكامل، والموظف (متصفح/موصلات
   MCP/أتمتة) إيد بتنفّذ خطته بس. التعلم المحلي ذاكرة مساعدة بتتغذى
   للعقل، مش عقل بديل بيقرر لوحده. القيود دي مكتوبة وملزمة في كل خطة،
   وبتتفرض تاني في الكود بعد ما الخطة ترجع (sanitizePlan_). */
var EMPLOYEE_CONSTITUTION =
  'قيود والتزامات الموظف الملزمة:\n' +
  '١) إنت (Gemini) العقل الكلي: خطط كل مهمة متصفح أو موصل MCP أو أتمتة بخطوات وأدوات محددة، والموظف ينفّذ خطتك بس من غير اجتهاد.\n' +
  '٢) النشر والإرسال والدفع والمسح ونداء أي أداة MCP: موافقة صريحة من المستخدم قبل التنفيذ كل مرة (needs_approval=true).\n' +
  '٣) ممنوع أتمتة مواقع الذكاء الاصطناعي (ChatGPT/Gemini/AI Studio/Claude) وواتساب الشخصي، وممنوع إنشاء حسابات آليًا.\n' +
  '٤) لا كلمات سر أبدًا في الخطة أو الشات: تسجيل الدخول بحساب عمل الموظف من متغيرات سرية، أو المستخدم بنفسه في صفحة الدخول/OAuth.\n' +
  '٥) وقوف فوري عند CAPTCHA أو تحقق أو صفحة دخول، والإبلاغ بصدق من غير ادعاء نجاح من غير دليل.\n' +
  '٦) حدود خطوات: ١٢ خطوة كحد أقصى، وأقصر طريق للنتيجة، ولو المهمة أكبر قسّمها واطلب موافقة على الباقي.\n' +
  '٧) اهتمامات المستخدم وذاكرته المساعدة تحت، راعيها في الخطة، وما تخترعش حقائق أو أسعار أو مواصفات مش في الطلب أو المصادر.\n' +
  '٨) موصلات MCP: أي موقع عنده خادم MCP رسمي يتوصل برابطه وOAuth من الموقع نفسه؛ لو ما عندوش MCP رسمي، البديل موظف المتصفح بحساب العمل.';

var PLAN_SENSITIVE = /نشر|انشر|إرسال|ارسال|ابعت|دفع|ادفع|شراء|اشتري|مسح|امسح|حذف|احذف|publish|send|pay|delete|post/i;
var PLAN_BLOCKED = /chatgpt\.com|chat\.openai\.com|gemini\.google\.com|aistudio\.google\.com|web\.whatsapp\.com|claude\.ai/i;

/* فرض القيود في الكود مهما قال العقل: سقف خطوات، موافقة للحساس،
   حذف أي خطوة لموقع محظور أو طالبة كلمة سر. */
function sanitizePlan_(plan) {
  var steps = (plan && plan.steps) || [];
  var clean = [], approvals = [];
  for (var i = 0; i < steps.length && clean.length < 12; i++) {
    var st = steps[i] || {};
    var detail = String(st.detail || st.step || '').slice(0, 400);
    if (!detail) continue;
    if (PLAN_BLOCKED.test(detail) || /كلمة السر|الباسورد|password/i.test(detail)) continue;
    var sensitive = !!st.needs_approval || PLAN_SENSITIVE.test(detail) ||
      String(st.tool || '') === 'mcp';
    var rec = { tool: String(st.tool || 'browser').slice(0, 40),
                action: String(st.action || '').slice(0, 80),
                detail: detail, needs_approval: sensitive };
    clean.push(rec);
    if (sensitive) approvals.push(detail);
  }
  return { goal: String((plan && plan.goal) || '').slice(0, 300),
           summary: String((plan && plan.summary) || '').slice(0, 500),
           steps: clean, approvals_needed: approvals,
           risks: String((plan && plan.risks) || '').slice(0, 300),
           stop_conditions: 'وقوف عند CAPTCHA/تحقق/دخول، وموافقة قبل نشر/إرسال/دفع/مسح/نداء MCP، وحد ١٢ خطوة.' };
}

/* Gemini يخطط كل مهمة (متصفح/موصل/أتمتة) من السيرفر السحابي،
   وباقي المستشارين احتياطي لو حصته خلصت. */
function planTask_(body) {
  var task = String(body.task || '').trim();
  if (!task) return { error: 'المهمة إيه يا صاحبي؟' };
  var memory = '';
  try { memory = sheetRows_('Memory').slice(-15).map(function (r) { return r[1]; }).join('\n'); } catch (e) {}
  var prompt = EMPLOYEE_CONSTITUTION +
    '\n\nاهتمامات المستخدم: ' + String(body.interests || 'مش مسجلة لسه') +
    (memory ? '\nذاكرة مساعدة (مش عقل بديل):\n' + memory : '') +
    (body.learned ? '\nاللي اتعلمه محليًا قبل كده:\n' + String(body.learned).slice(0, 2000) : '') +
    '\nالأدوات المتاحة: ' + String(body.tools || 'متصفح الموظف، موصلات MCP الرسمية، أتمتة n8n، بحث، أوفيس، صور، صوت، فيديو، جدولة') +
    '\nالموصلات المربوطة: ' + String(body.connectors || 'مش معروف') +
    '\n\nالمهمة: ' + task +
    '\nارجع JSON بس من غير أي كلام بره:\n' +
    '{"goal":"الهدف","summary":"ملخص الخطة في سطر","steps":[{"tool":"browser|mcp|n8n|search|office|image|audio|video|schedule","action":"فعل قصير","detail":"الخطوة بالظبط","needs_approval":false}],"risks":"مخاطر أو فاضي"}';
  var sensitivity = classifySensitivity_(task);
  var safePrompt = sanitizeForAdvisor_(prompt);
  auditPrivacy_(sensitivity, '', sensitivity === 'secret' ? 'blocked-external' : 'classified');
  if (sensitivity === 'secret') return { error: 'وقفت يا صاحبي 🛡️ المهمة فيها سر، والأسرار ما بتخرجش لأي نموذج خارجي أبدًا. شيل السر وجرّب تاني.', privacy: 'secret-blocked' };
  var chain = configuredAdvisors_().filter(function (a) { return advisorAllowed_(a, sensitivity); });
  if (!chain.length) return { error: 'لسه ما ربطتش Gemini يا صاحبي، حط مفتاحه في Script Properties والعقل يشتغل.' };
  /* Gemini الأول دايمًا لأنه العقل، والباقي احتياطي كوتا بس */
  chain.sort(function (x, y) {
    return (x.name === 'Gemini' ? 0 : 1) - (y.name === 'Gemini' ? 0 : 1) ||
           advisorCooling_(x) - advisorCooling_(y);
  });
  for (var i = 0; i < chain.length; i++) {
    try {
      auditPrivacy_(sensitivity, chain[i].name, 'sent-sanitized');
      var out = callAdvisor_(chain[i], safePrompt, { tier: 'strong' });
      var m = String(out.text || '').match(/\{[\s\S]*\}/);
      if (!m) continue;
      var plan = sanitizePlan_(JSON.parse(m[0]));
      if (!plan.steps.length) continue;
      logQuota_(chain[i].name, task.length, out.text.length, 'plan-ok');
      saveResult_('plan', task, plan.summary);
      return { plan: plan, brain: chain[i].name, model: out.model || '',
               constitution: EMPLOYEE_CONSTITUTION };
    } catch (err) {
      logProvider_(chain[i].name, false, String(err.message || err).slice(0, 200));
    }
  }
  return { error: 'عقل Gemini ما ردش دلوقتي يا صاحبي (ممكن حصته خلصت)، جرّب كمان شوية. المهمة محفوظة ومش هتتنفذ من غير خطة.' };
}

/* سجل موصلات MCP في السحابة (اسم/رابط/حالة بس، لا توكنات أبدًا) */
function saveMcpConnector_(c) {
  if (!c || !c.endpoint) return { error: 'رابط موصل MCP ناقص يا صاحبي' };
  sheet_('McpConnectors').appendRow([new Date(), c.key || '', c.name || '',
                                     c.endpoint, c.status || 'مضاف']);
  return { text: 'حفظت موصل MCP «' + (c.name || c.key) + '» في السحابة يا صاحبي 🔌' };
}


/* حالة قناة يوتيوب في السحابة (اسم/معرف/حالة بس، لا مفاتيح ولا توكنات) */
function saveYouTubeChannel_(c) {
  if (!c || (!c.channel_id && !c.channel_title))
    return { error: 'بيانات قناة يوتيوب ناقصة يا صاحبي' };
  sheet_('YouTubeChannel').appendRow([new Date(), c.channel_id || '',
                                      c.channel_title || '',
                                      c.status || 'معروفة']);
  return { text: 'حفظت حالة قناة يوتيوب في السحابة يا صاحبي 📺' };
}

/* ---------------- مداخل الويب ---------------- */

function doGet(e) {
  var st = status_();
  var html = '<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1"><title>مساعدي الشخصي — السيرفر السحابي</title>' +
    '<style>body{font-family:system-ui,sans-serif;background:#f4f6f5;color:#123;padding:24px;line-height:2}' +
    '.card{background:#fff;border-radius:16px;padding:20px;max-width:560px;margin:auto;box-shadow:0 4px 20px #0001}' +
    'h1{color:#0b6e5d;font-size:22px}.ok{color:#0b6e5d;font-weight:700}</style></head><body><div class="card">' +
    '<h1>☁️ مساعدي الشخصي — السيرفر السحابي شغال يا صاحبي</h1>' +
    '<p class="ok">✅ السيرفر صاحي وبيستقبل طلبات الشات.</p>' +
    '<p>المستشارين المربوطين: ' + (st.providers.length ? st.providers.join('، ') : 'لسه مفيش مفاتيح — حطها في Script Properties') + '</p>' +
    '<p>الذاكرة: ' + st.memory + ' حاجة — المهام: ' + st.tasks + ' — شغل مجدول: ' + st.scheduled + '</p>' +
    '<p>التريجر الساعي: ' + (st.trigger ? 'شغال ✅' : 'مش متفعل — شغّل دالة setup مرة واحدة') + '</p>' +
    '<p>الوقت دلوقتي: ' + new Date().toLocaleString('ar-EG') + '</p>' +
    '</div></body></html>';
  return HtmlService.createHtmlOutput(html);
}

function doPost(e) {
  try {
    var body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    if (!checkSecret_(body)) return json_({ ok: false, error: 'توكن غلط يا صاحبي' });
    var action = body.action || 'chat';
    var result;
    switch (action) {
      case 'chat': result = chat_(body); break;
      case 'remember': result = remember_(body.text || ''); break;
      case 'listMemory': result = { memory: sheetRows_('Memory') }; break;
      case 'addTask': result = addTask_(body.text || ''); break;
      case 'listTasks': result = { tasks: sheetRows_('Tasks') }; break;
      case 'schedule': result = schedule_(body); break;
      case 'listSchedule': result = { jobs: sheetRows_('Schedule') }; break;
      case 'uploadFile': result = uploadFile_(body); break;
      case 'listFiles': result = listFiles_(body.folder || 'Outputs'); break;
      case 'search': result = { text: searchNews_(body.query || '') }; break;
      case 'status': result = status_(); break;
      case 'worker': result = workerCall_(body.path || '/health', body.payload || {}); break;
      case 'saveConnector': result = saveConnector_(body.connector || {}); break;
      case 'listConnectors': result = { connectors: sheetRows_('Connectors') }; break;
      case 'saveEmployee': result = saveEmployee_(body.employee || {}); break;
      case 'employeeStatus': result = { employee: sheetRows_('Employee') }; break;
      case 'wakeStatus': result = wakeStatus_(); break;
      case 'wakeNow': result = keepAliveWorker_('chat'); break;
      case 'planTask': result = planTask_(body); break;
      case 'saveMcpConnector': result = saveMcpConnector_(body.connector || {}); break;
      case 'listMcpConnectors': result = { connectors: sheetRows_('McpConnectors') }; break;
      case 'saveYouTubeChannel': result = saveYouTubeChannel_(body.channel || {}); break;
      case 'listYouTubeChannel': result = { channel: sheetRows_('YouTubeChannel') }; break;
      default: result = { error: 'أكشن مش معروف: ' + action };
    }
    result.ok = result.ok !== false;
    return json_(result);
  } catch (err) {
    /* الخطأ الخام ما يوصلش للمستخدم أبدًا */
    return json_({ ok: false, error: 'حصلت مشكلة في السيرفر السحابي يا صاحبي، جرّب تاني كمان شوية.' });
  }
}

function json_(obj) {
  // Apps Script ما بيضيفش هيدرز CORS مخصصة؛ الرد JSON بسيط والمتصفح بيقراه
  // لما الطلب يتبعت من غير هيدرز معقدة (text/plain) زي ما الشات بيعمل.
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function checkSecret_(body) {
  var secret = prop_('SHARED_SECRET');
  if (!secret) return true; // لو ما حطيتش توكن، السيرفر مفتوح — حط واحد أحسن
  return body && body.token === secret;
}

function prop_(name) {
  return PropertiesService.getScriptProperties().getProperty(name) || '';
}

/* ---------------- الإعداد والتريجر ---------------- */

/** شغّلها مرة واحدة بس من المحرر: تجهز الشيت والمجلدات والتريجر الساعي. */
function setup() {
  ensureBook_();
  ['Temp', 'Permanent', 'Outputs'].forEach(folder_);
  var triggers = ScriptApp.getProjectTriggers();
  var has = triggers.some(function (t) { return t.getHandlerFunction() === 'hourly_'; });
  if (!has) ScriptApp.newTrigger('hourly_').timeBased().everyHours(1).create();
  var hasWake = triggers.some(function (t) { return t.getHandlerFunction() === 'wakeTick_'; });
  if (!hasWake) ScriptApp.newTrigger('wakeTick_').timeBased().everyMinutes(30).create();
  return 'تمام يا صاحبي، السيرفر جاهز: تريجر ساعي + إيقاظ جهاز الكلود كل ٣٠ دقيقة.';
}

/** بيشتغل كل ساعة لوحده، حتى وجهازك مقفول. */
function hourly_() {
  keepAliveWorker_('hourly'); // ping خفيف قبل حد الخمول عشان الجهاز ما ينامش
  runDueJobs_();
  cleanupTemp_();
  sendReminders_();
}

/* ---------------- الشات والمستشارين ---------------- */

var ADVISORS = [
  { name: 'Gemini', keyProp: 'GEMINI_API_KEY', modelProp: 'GEMINI_MODEL', model: 'gemini-3.5-flash-lite', models: ['gemini-3.5-flash-lite','gemini-2.5-flash-lite','gemini-3.8-flash','gemini-2.5-flash'], fastModels: ['gemini-3.5-flash-lite','gemini-2.5-flash-lite','gemini-3.8-flash','gemini-2.5-flash'], strongModels: ['gemini-2.5-pro','gemini-3.8-flash','gemini-2.5-flash','gemini-3.5-flash-lite'], kind: 'gemini', free: true, trust: 'trusted', freeNote: 'مجاني بحدود يومية لكل موديل' },
  { name: 'Groq', keyProp: 'GROQ_API_KEY', modelProp: 'GROQ_MODEL', model: 'llama-3.3-70b-versatile', url: 'https://api.groq.com/openai/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'مجاني بحدود' },
  { name: 'Cerebras', keyProp: 'CEREBRAS_API_KEY', modelProp: 'CEREBRAS_MODEL', model: 'llama-3.3-70b', url: 'https://api.cerebras.ai/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'مجاني بحدود' },
  { name: 'OpenRouter', keyProp: 'OPENROUTER_API_KEY', modelProp: 'OPENROUTER_MODEL', model: 'meta-llama/llama-3.3-70b-instruct:free', url: 'https://openrouter.ai/api/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'موديلات :free مجانية بحدود' },
  { name: 'Mistral', keyProp: 'MISTRAL_API_KEY', modelProp: 'MISTRAL_MODEL', model: 'mistral-small-latest', url: 'https://api.mistral.ai/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'خطة مجانية/تجريبية بحدود' },
  { name: 'Cohere', keyProp: 'COHERE_API_KEY', modelProp: 'COHERE_MODEL', model: 'command-r7b-12-2024', url: 'https://api.cohere.com/compatibility/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'مفتاح تجريبي بحدود' },
  { name: 'Together', keyProp: 'TOGETHER_API_KEY', modelProp: 'TOGETHER_MODEL', model: 'meta-llama/Llama-3.3-70B-Instruct-Turbo-Free', url: 'https://api.together.xyz/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'موديل Free المحدد فقط' },
  { name: 'SambaNova', keyProp: 'SAMBANOVA_API_KEY', modelProp: 'SAMBANOVA_MODEL', model: 'Meta-Llama-3.3-70B-Instruct', url: 'https://api.sambanova.ai/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'مجاني بحدود' },
  { name: 'NVIDIA', keyProp: 'NVIDIA_API_KEY', modelProp: 'NVIDIA_MODEL', model: 'meta/llama-3.3-70b-instruct', url: 'https://integrate.api.nvidia.com/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'رصيد/حدود مجانية' },
  { name: 'GitHubModels', keyProp: 'GITHUB_MODELS_TOKEN', modelProp: 'GITHUB_MODELS_MODEL', model: 'openai/gpt-4o-mini', url: 'https://models.github.ai/inference/chat/completions', free: true, trust: 'free_api', freeNote: 'مجاني بحدود' },
  { name: 'HuggingFace', keyProp: 'HF_TOKEN', modelProp: 'HF_MODEL', model: 'meta-llama/Llama-3.3-70B-Instruct', url: 'https://router.huggingface.co/v1/chat/completions', free: true, trust: 'free_api', freeNote: 'مجاني بحدود' },
  { name: 'DeepSeek', keyProp: 'DEEPSEEK_API_KEY', modelProp: 'DEEPSEEK_MODEL', model: 'deepseek-chat', url: 'https://api.deepseek.com/chat/completions', free: false, trust: 'paid', freeNote: 'مدفوع — معطّل افتراضيًا' },
  { name: 'Cloudflare', keyProp: 'CLOUDFLARE_API_TOKEN', modelProp: 'CLOUDFLARE_MODEL', model: '@cf/meta/llama-3.3-70b-instruct-fp8-fast', kind: 'cloudflare', free: true, trust: 'free_api', freeNote: 'مجاني بحدود Neurons' }
];


/* ===== حماية المعلومات: تصنيف + تنقية + تدقيق =====
   النماذج المفتوحة/غير الموثوقة ومن غير API: مهام عامة غير مهمة وغير
   شخصية فقط وبعد التنقية. الشخصي: Gemini أو المحلي فقط. الأسرار
   (مفاتيح/كلمات سر/توكنات) لا تخرج لأي نموذج خارجي أبدًا. */
var OPEN_SOURCE_UNTRUSTED = [
  { name: 'KiloAnonymous', enabled: false, note: 'معطّل: خصوصية غير مؤكدة، عام فقط لو فعّله المستخدم صراحة' },
  { name: 'OVHAnonymous', enabled: false, note: 'معطّل افتراضيًا، عام فقط لو فعّله المستخدم صراحة' }
];
function classifySensitivity_(text) {
  var t = String(text || '');
  if (/(api[_ -]?key|access[_ -]?token|refresh[_ -]?token|bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_-]{20,}|كلمة السر|الباسورد|password\s*[:=]|otp|رمز التحقق|رقم البطاقة|iban)/i.test(t)) return 'secret';
  if (/[\w.+-]+@[\w-]+\.[\w.]+|(?:\+?20|0)?1[0125]\d{8}|\b\d{14}\b|عنواني|رقم تليفوني|حسابي البنكي|مرتبي|راتبي|ملفي الشخصي|بياناتي|صورتي الشخصية|عقدي|فاتورتي/i.test(t)) return 'personal';
  return 'public';
}
function sanitizeForAdvisor_(text) {
  return String(text || '')
    .replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '[إيميل محذوف]')
    .replace(/(?:\+?20|0)?1[0125]\d{8}/g, '[رقم محذوف]')
    .replace(/\b\d{14}\b/g, '[رقم قومي محذوف]')
    .replace(/\b(?:\d[ -]?){13,19}\b/g, '[رقم بطاقة محذوف]')
    .replace(/\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b/g, '[IBAN محذوف]')
    .replace(/(api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|كلمة السر|الباسورد)\s*[:=]\s*\S+/gi, '$1: [سر محذوف]')
    .replace(/bearer\s+[A-Za-z0-9._-]+/gi, 'Bearer [توكن محذوف]')
    .replace(/sk-[A-Za-z0-9]{16,}/g, '[مفتاح محذوف]')
    .replace(/AIza[A-Za-z0-9_-]{20,}/g, '[مفتاح محذوف]');
}
function auditPrivacy_(level, advisor, action) {
  try { sheet_('PrivacyAudit').appendRow([new Date(), level, advisor, action]); } catch (e) {}
}
function advisorAllowed_(a, level) {
  if (!a.free && prop_('ALLOW_PAID_ADVISORS') !== '1') return false;
  if (level === 'secret') return false;
  if (level === 'personal') return a.trust === 'trusted';
  return true;
}


/* ===== سرعة Gemini: Flash/Lite للخفيف، الأقوى للمهم/التصحيح ===== */
function isCorrection_(q, body) {
  if (body && body.correction) return true;
  return /عملت.{0,20}غلط|ده غلط|دا غلط|غلط يا|مش صح|غير صحيح|صلّح|صلح الرد|راجع الرد|إجابتك غلط|اجابتك غلط/.test(String(q||''));
}
function taskTier_(q, body) {
  if (body && (body.tier === 'fast' || body.tier === 'strong')) return body.tier;
  if (isCorrection_(q, body)) return 'strong';
  var t = String(q || '');
  if (t.length > 500 || /قانون|عقد|تحليل|خطة|استراتيج|مهم جد|بدقة|برمج|كود|حسابات|مقارنة|قارن|بحث عميق|راجع|دقق|استشارة|قرار/.test(t)) return 'strong';
  return 'fast';
}
function modelsForTier_(a, tier) {
  var override = prop_(a.modelProp);
  if (override) return [override];
  if (a.kind === 'gemini') {
    var strongOverride = prop_('GEMINI_STRONG_MODEL');
    if (tier === 'strong' && strongOverride) return [strongOverride].concat(a.strongModels || []);
    return (tier === 'strong' ? (a.strongModels || a.models) : (a.fastModels || a.models)).slice();
  }
  return (a.models || [a.model]).slice();
}

function configuredAdvisors_() {
  return ADVISORS.filter(function (a) {
    if (!a.free && prop_('ALLOW_PAID_ADVISORS') !== '1') return false;
    if (!prop_(a.keyProp)) return false;
    if (a.kind === 'cloudflare' && !prop_('CLOUDFLARE_ACCOUNT_ID')) return false;
    return true;
  });
}

function chat_(body) {
  var q = String(body.text || '').trim();
  if (!q) return { text: 'قولي محتاج إيه يا صاحبي.' };
  /* سؤال عن حالة الدخول/التحقق بيتجاوب محليًا من حالة الجلسة المحفوظة،
     من غير مستشار خالص — دي معلومة عندنا مش محتاجة كوتا. */
  var localStatus = sessionStatusAnswer_(q);
  if (localStatus) return { text: localStatus, local: true };
  var tier = taskTier_(q, body);
  var correction = isCorrection_(q, body);
  var memory = sheetRows_('Memory').slice(tier === 'fast' ? -5 : -20).map(function (r) { return r[1]; }).join('\n');
  var re = /عقار|شقة|فيلا|إيجار|ايجار|تمليك|مدينتي|الرحاب|التجمع|العاصمة الإدارية|الشروق|تنازل|عمولة/.test(q);
  var reSkill = re ? '\nمهارة مستشار العقارات: إنت خبير عقاري مصري (مدينتي، الرحاب، القاهرة الجديدة، العاصمة، الشروق). افحص داتا الإعلانات المرفقة إن وجدت: الإيجار الأقدم من ٢٥ يوم استبعده، ولو العمولة من المستأجر نبه (لازم مستأجر مباشر)، التمليك اعرضه حتى لو قديم، اذكر كود الوحدة، رتب المطابق ١٠٠٪ ثم الأقرب مواصفات ثم الأقرب ميزانية، واحسب سعر المتر وقارن. اكتب إعلان بيعي أو سكريبت تعليق صوتي لو اتطلب. الاستشارة القانونية: اشرح بدقة واختم بتنبيه إنها إرشادية ولازم مراجعة محامي/الجهة المختصة قبل أي إجراء. ما تخترعش وحدات أو أسعار مش في الداتا.' : '';
  var correctionPrompt = correction ? '\nالمستخدم بيقول إن الرد اللي فات غلط. راجع بعناية، اعترف بالغلط باختصار، صلّحه بالكامل، وما تكررش نفس الغلط.' +
    (body.previousQuestion ? '\nالسؤال الأصلي: ' + String(body.previousQuestion).slice(0, 2000) : '') +
    (body.previousAnswer ? '\nالرد الغلط: ' + String(body.previousAnswer).slice(0, 3000) : '') : '';
  var speedPrompt = tier === 'fast' ? '\nرد سريع ومباشر على قد السؤال، من غير حشو.' : '';
  var prompt = PERSONA + reSkill + correctionPrompt + speedPrompt + (body.reData ? '\nداتا الإعلانات:\n' + String(body.reData).slice(0, 60000) : '') + (memory ? '\nاللي فاكره عن صاحبك:\n' + memory : '') + '\n\nصاحبك بيقول: ' + q;
  var sensitivity = classifySensitivity_(q + ' ' + (body.reData || ''));
  var safePrompt = sanitizeForAdvisor_(prompt);
  auditPrivacy_(sensitivity, '', sensitivity === 'secret' ? 'blocked-external' : 'classified');
  if (sensitivity === 'secret') return { text: 'وقفت يا صاحبي 🛡️ الطلب فيه سر (مفتاح/كلمة سر/توكن)، والأسرار ما بتخرجش لأي نموذج خارجي أبدًا. شيل السر وابعت الطلب من غيره، وأنا أكمل محليًا أو بـ Gemini بعد التنقية.', privacy: 'secret-blocked' };
  var chain = configuredAdvisors_().filter(function (a) { return advisorAllowed_(a, sensitivity); });
  if (!chain.length) return { text: 'لسه ما ربطتش مستشار يا صاحبي. حط أي مفتاح مجاني في Script Properties (Gemini أو Groq أو غيرهم) وأنا أشتغل على طول.' };
  /* تدوير واعي بالكوتا: نقطة البداية بتلف، والمستشار اللي كل موديلاته
     في فترة تهدئة كوتا بيروح آخر الطابور بدل ما نحرق طلب عليه. */
  var ordered = chain.slice();
  ordered.sort(function (x, y) {
    return (x.name === 'Gemini' ? 0 : 1) - (y.name === 'Gemini' ? 0 : 1) ||
           advisorCooling_(x) - advisorCooling_(y);
  });
  var earliestRetryMs = 0, sawQuota = false;
  for (var i = 0; i < ordered.length; i++) {
    var a = ordered[i];
    try {
      auditPrivacy_(sensitivity, a.name, 'sent-sanitized');
      var startedAt = Date.now();
      var out = callAdvisor_(a, safePrompt, { tier: tier });
      out.latencyMs = Date.now() - startedAt;
      if (!out || !out.text) throw new Error('رد فاضي');
      logQuota_(a.name, q.length, out.text.length, 'ok');
      logProvider_(a.name, true, '');
      saveResult_('chat', q, out.text);
      if (correction) { try { sheet_('Memory').appendRow([new Date(), 'تصحيح متعلم: السؤال «' + String(body.previousQuestion || q).slice(0,300) + '» الرد الصح: ' + out.text.slice(0,500)]); } catch (e) {} }
      return { text: out.text, provider: a.name, model: out.model || '', tier: tier, correction: correction, latencyMs: out.latencyMs || 0 };
    } catch (err) {
      /* الخطأ الخام بيتسجل عندنا بس، عمره ما يوصل للمستخدم */
      logQuota_(a.name, q.length, 0, 'error: ' + String(err.message || err).slice(0, 300));
      logProvider_(a.name, false, String(err.message || err).slice(0, 300));
      if (err.quota) {
        sawQuota = true;
        if (err.retryMs && (!earliestRetryMs || err.retryMs < earliestRetryMs))
          earliestRetryMs = err.retryMs;
      }
      /* كوتا أو أي خطأ؟ نكمل للمستشار اللي بعده على طول */
    }
  }
  if (sawQuota) {
    return { text: 'حصة المستشار المجانية خلصت مؤقتًا يا صاحبي، وجرّبت باقي الموديلات والمستشارين المربوطين. ' +
      (earliestRetryMs ? 'تقدر تجرب تاني بعد حوالي ' + humanRetryAr_(earliestRetryMs) + '. ' : 'جرّب كمان شوية. ') +
      'طلبك محفوظ عندي، والحاجات المحلية زي الملفات وحالة الجلسات والبحث شغالة عادي.',
      quota: true, retryAfterMs: earliestRetryMs || 0,
      retryAt: earliestRetryMs ? new Date(Date.now() + earliestRetryMs).toISOString() : '' };
  }
  return { text: 'المستشار ما ردش دلوقتي يا صاحبي، جرّب كمان شوية. طلبك محفوظ عندي، والحاجات المحلية شغالة عادي.' };
}

/* سؤال حالة جلسة؟ «هو انت سجلت دخول ولا واقف عند التحقق؟» — رد محلي
   من آخر حالة محفوظة في شيت Employee، من غير أي مستشار. */
function isSessionStatusQuestion_(q) {
  var n = String(q || '');
  if (/سجل دخول الموظف|خليه يدخل|وافق على مهمة/.test(n)) return false; // أمر تنفيذ مش سؤال
  return /(سجلت|سجل|دخلت|دخل|واقف|وقف|حالة).{0,40}(ولا|التحقق|دخول|الجلسة|لسه)/.test(n) &&
    /(ولا|؟|\?|هو انت|هل|لسه|حالة)/.test(n) &&
    /(تحقق|دخول|جلسة|كانفا|الموظف)/.test(n);
}
function sessionStatusAnswer_(q) {
  if (!isSessionStatusQuestion_(q)) return '';
  var rows = [];
  try { rows = sheetRows_('Employee'); } catch (e) {}
  var summary = rows.length ? String(rows[rows.length - 1][2] || '') : '';
  if (!summary) return 'لسه ما فيش محاولة تسجيل دخول محفوظة عندي يا صاحبي، فمش واقف عند تحقق ولا مسجل دخوله. قولي «سجل دخول الموظف فى كانفا» وأبدأ.';
  if (/محظور|تحقق|Cloudflare/.test(summary))
    return 'لا يا صاحبي، لسه ما سجلش دخوله — واقف عند تحقق الموقع (Cloudflare). آخر حالة محفوظة عندي: ' + summary + '. دي حماية الموقع نفسه، والموظف بيستنى ويراجع من غير ما يلف حواليها.';
  if (/مسجل دخوله/.test(summary))
    return 'أيوه يا صاحبي، مسجل دخوله والجلسة محفوظة في بروفايله. آخر حالة عندي: ' + summary + '.';
  return 'آخر حالة جلسة محفوظة عندي يا صاحبي: ' + summary + '. لو عايز محاولة جديدة قولي «سجل دخول الموظف فى كانفا» وبعدين «وافق على مهمة المتصفح».';
}

/* ---- كوتا: كشف، وقت إعادة المحاولة، وفترات تهدئة لكل موديل ---- */
function isQuotaErr_(msg) {
  return /429|quota|RESOURCE_EXHAUSTED|rate.?limit|too many requests/i.test(String(msg || ''));
}
/* بيقرأ «Please retry in 17h3m31.8s» أو retryDelay أو retry after N */
function retryMsFromErr_(msg) {
  var s = String(msg || '');
  var m = s.match(/retry(?:\s+in|\s+after|Delay["']?\s*[:=]\s*["']?)\s*(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+(?:\.\d+)?)\s*m(?!s))?\s*(?:(\d+(?:\.\d+)?)\s*s)?/i);
  if (m && (m[1] || m[2] || m[3]))
    return Math.round(((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0)) * 1000);
  var sec = s.match(/retry[^0-9]{0,20}(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)/i);
  if (sec) return Math.round(parseFloat(sec[1]) * 1000);
  return 0;
}
function humanRetryAr_(ms) {
  var mins = Math.max(1, Math.round(ms / 60000));
  if (mins < 60) return mins + (mins === 1 ? ' دقيقة' : mins === 2 ? ' دقيقتين' : ' دقيقة');
  var h = Math.floor(mins / 60), rest = mins % 60;
  var hTxt = h === 1 ? 'ساعة' : h === 2 ? 'ساعتين' : h + ' ساعة';
  return rest ? hTxt + ' و' + rest + ' دقيقة' : hTxt;
}
function cooldownMap_() {
  try { return JSON.parse(prop_('ADVISOR_COOLDOWN') || '{}') || {}; } catch (e) { return {}; }
}
function setCooldown_(advisorName, model, ms) {
  try {
    var map = cooldownMap_(), now = Date.now();
    Object.keys(map).forEach(function (k) { if (map[k] <= now) delete map[k]; });
    map[advisorName + '|' + model] = now + Math.max(60000, ms || 1800000);
    PropertiesService.getScriptProperties().setProperty('ADVISOR_COOLDOWN', JSON.stringify(map));
  } catch (e) {}
}
function coolingLeftMs_(advisorName, model) {
  var until = cooldownMap_()[advisorName + '|' + model] || 0;
  return Math.max(0, until - Date.now());
}
/* ١ لو كل موديلات المستشار في تهدئة كوتا، صفر لو فيه موديل متاح */
function advisorCooling_(a) {
  var override = prop_(a.modelProp);
  var models = override ? [override] : (a.models || [a.model]);
  return models.every(function (m) { return coolingLeftMs_(a.name, m) > 0; }) ? 1 : 0;
}
function quotaError_(retryMs) {
  var err = new Error('quota');
  err.quota = true;
  err.retryMs = retryMs || 0;
  return err;
}

function keysOf_(a){return String(prop_(a.keyProp)||'').split(/[,;\n]/).map(function(k){return k.trim();}).filter(Boolean);}
function callAdvisor_(a, prompt, opts) {
  opts = opts || {};
  var keys = keysOf_(a); if (!keys.length) throw new Error('مفيش مفتاح');
  var models = modelsForTier_(a, opts.tier || 'fast');
  var lastErr = null, earliestRetryMs = 0, sawQuota = false, tried = 0;
  for (var ki = 0; ki < keys.length; ki++) {
    for (var mi = 0; mi < models.length; mi++) {
      var model = models[mi];
      var cooling = coolingLeftMs_(a.name, model);
      if (cooling > 0) { /* موديل حصته خلصت: عدّيه من غير ما نحرق طلب */
        sawQuota = true;
        if (!earliestRetryMs || cooling < earliestRetryMs) earliestRetryMs = cooling;
        continue;
      }
      tried++;
      try { return { text: callAdvisorOnce_(a, prompt, keys[ki], model, opts), model: model }; }
      catch (err) {
        lastErr = err;
        var msg = String(err.message || err);
        /* النموذج اتلغى؟ جرّب اللي بعده، ولو جوجل اقترح اسم نموذج جرّبه فورًا */
        var sug = msg.match(/models\/(gemini-[\w.-]+)/i);
        if (sug && models.indexOf(sug[1]) < 0) models.push(sug[1]);
        if (isQuotaErr_(msg)) {
          /* كوتا Gemini لكل موديل لوحده (٢٠/يوم للموديل المجاني)، فالصح
             ننتقل للموديل اللي بعده بنفس المفتاح، مش نوقف المستشار كله.
             وبنسجل تهدئة للموديل ده عشان الطلبات الجاية تعديه على طول. */
          sawQuota = true;
          var retryMs = retryMsFromErr_(msg) || (/per day|daily|limit:\s*\d+/i.test(msg) ? 6 * 3600000 : 1800000);
          setCooldown_(a.name, model, retryMs);
          if (!earliestRetryMs || retryMs < earliestRetryMs) earliestRetryMs = retryMs;
          continue;
        }
      }
    }
  }
  if (sawQuota) throw quotaError_(earliestRetryMs);
  throw lastErr || new Error('فشل المستشار');
}
function callAdvisorOnce_(a, prompt, key, model, opts) {
  opts = opts || {};
  if (a.kind === 'gemini') {
    var res = UrlFetchApp.fetch(
      'https://generativelanguage.googleapis.com/v1beta/models/' + model + ':generateContent?key=' + encodeURIComponent(key),
      { method: 'post', contentType: 'application/json', muteHttpExceptions: true,
        payload: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { maxOutputTokens: opts.tier === 'strong' ? 2048 : 512, temperature: opts.tier === 'strong' ? 0.4 : 0.7 } }) });
    var j = parseJson_(res);
    if (res.getResponseCode() !== 200) throw new Error(errMsg_(j, res));
    return j.candidates[0].content.parts.map(function (p) { return p.text || ''; }).join('');
  }
  var url = a.url;
  if (a.kind === 'cloudflare') url = 'https://api.cloudflare.com/client/v4/accounts/' + prop_('CLOUDFLARE_ACCOUNT_ID') + '/ai/v1/chat/completions';
  var r = UrlFetchApp.fetch(url, {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + key },
    payload: JSON.stringify({ model: model, messages: [{ role: 'user', content: prompt }] })
  });
  var jj = parseJson_(r);
  if (r.getResponseCode() !== 200) throw new Error(errMsg_(jj, r));
  return jj.choices[0].message.content;
}

function parseJson_(res) {
  try { return JSON.parse(res.getContentText()); }
  catch (e) { throw new Error('HTTP ' + res.getResponseCode() + ': ' + res.getContentText().slice(0, 200)); }
}

function errMsg_(j, res) {
  return (j && j.error && (j.error.message || j.error)) || (j && j.message) || ('HTTP ' + res.getResponseCode());
}

/** ملخص لكل مستشار: عدد النجاح/الفشل وآخر خطأ، في شيت Providers. */
function logProvider_(name, ok, err) {
  try {
    var sh = sheet_('Providers');
    var rows = sh.getDataRange().getValues();
    for (var i = 1; i < rows.length; i++) {
      if (rows[i][0] === name) {
        sh.getRange(i + 1, 2).setValue(Number(rows[i][1] || 0) + (ok ? 1 : 0));
        sh.getRange(i + 1, 3).setValue(Number(rows[i][2] || 0) + (ok ? 0 : 1));
        sh.getRange(i + 1, 4).setValue(new Date());
        if (err) sh.getRange(i + 1, 5).setValue(err);
        return;
      }
    }
    sh.appendRow([name, ok ? 1 : 0, ok ? 0 : 1, new Date(), err || '']);
  } catch (e) {}
}

/* ---------------- الذاكرة والمهام ---------------- */

function remember_(text) {
  if (!text) return { text: 'أفتكر إيه يا صاحبي؟' };
  sheet_('Memory').appendRow([new Date(), text]);
  return { text: 'حفظتها في ذاكرتي السحابية يا صاحبي، هتفضل موجودة حتى لو غيرت جهازك.' };
}

function addTask_(text) {
  if (!text) return { text: 'المهمة إيه يا صاحبي؟' };
  sheet_('Tasks').appendRow([new Date(), text, 'مفتوحة']);
  return { text: 'ضفت المهمة يا صاحبي.' };
}

/* ---------------- موصلات المواقع ----------------
   بنحفظ الاسم والرابط والحالة والصلاحيات بس — كلمات السر لأ أبدًا،
   المستخدم بيسجل دخوله بنفسه في المتصفح. */
function saveConnector_(c) {
  if (!c || !c.url) return { text: 'رابط الموقع إيه يا صاحبي؟' };
  sheet_('Connectors').appendRow([new Date(), c.name || '', c.url, c.host || '',
    c.status || '', (c.permissions || []).join('، ')]);
  return { text: 'حفظت موصل ' + (c.name || c.url) + ' في السحابة يا صاحبي 🔗' };
}

/* ---------------- هوية الموظف ----------------
   حساب عمل مخصص ينشئه المستخدم بنفسه مرة واحدة. بنحفظ الإيميل
   وحالة جلسات المواقع بس — كلمة السر لأ أبدًا، مكانها متغيرات سرية
   على حساب المستخدم (جهاز الكلود) أو إدخاله بنفسه في صفحة الدخول. */
function saveEmployee_(e) {
  if (!e || !e.email) return { text: 'إيميل حساب الموظف إيه يا صاحبي؟' };
  var sessions = e.sessions || {};
  var summary = Object.keys(sessions).map(function (h) {
    return h + ': ' + (sessions[h].status || '');
  }).join('، ');
  sheet_('Employee').appendRow([new Date(), e.email, summary]);
  return { text: 'حفظت هوية الموظف ' + e.email + ' في السحابة يا صاحبي 🧑‍💼 (الإيميل وحالة الجلسات بس، من غير كلمة سر)' };
}

/* ---------------- الجدولة ---------------- */

function schedule_(body) {
  // body: {topic, hour (0-23), daily:true/false, email:true/false}
  var topic = String(body.topic || '').trim();
  if (!topic) return { text: 'أجدول إيه يا صاحبي؟ قولي الموضوع والساعة.' };
  var hour = Math.min(23, Math.max(0, parseInt(body.hour, 10) || 9));
  sheet_('Schedule').appendRow([new Date(), topic, hour, body.daily === false ? 'مرة' : 'يومي', body.email === false ? 'لا' : 'إيميل', '']);
  return { text: 'اتجدولت يا صاحبي: «' + topic + '» كل يوم الساعة ' + hour + '، وهنفذها حتى وجهازك مقفول وأبعتلك النتيجة.' };
}

function runDueJobs_() {
  var sh = sheet_('Schedule');
  var rows = sh.getDataRange().getValues();
  var now = new Date();
  var today = Utilities.formatDate(now, Session.getScriptTimeZone(), 'yyyy-MM-dd');
  for (var i = 1; i < rows.length; i++) {
    var topic = rows[i][1], hour = Number(rows[i][2]), repeat = rows[i][3], email = rows[i][4], lastRun = String(rows[i][5] || '');
    if (!topic || now.getHours() < hour) continue;
    if (lastRun.indexOf(today) === 0) continue; // اتنفذت النهاردة خلاص
    try {
      if (/^(جهاز:|worker:)/.test(topic)) {
        var wres = workerScheduled_(topic);
        saveResult_('scheduled-worker', topic, wres);
        folder_('Outputs').createFile('نتيجة-جهاز-' + today + '.txt', wres, MimeType.PLAIN_TEXT);
        if (email === 'إيميل') notify_('شغل جهاز الكلود خلص يا صاحبي', wres);
        sh.getRange(i + 1, 6).setValue(today + ' ' + now.getHours() + ':00');
        if (repeat === 'مرة') sh.getRange(i + 1, 2).setValue('');
        continue;
      }
      var news = searchNews_(topic);
      var summary = news;
      try { summary = chat_({ text: 'لخص الأخبار دي لصاحبك في نقاط قصيرة بالمصري مع المصادر:\n' + news }).text; } catch (e) {}
      saveResult_('scheduled', topic, summary);
      folder_('Outputs').createFile('نتيجة-' + topic + '-' + today + '.txt', summary, MimeType.PLAIN_TEXT);
      if (email === 'إيميل') notify_('نتيجة «' + topic + '» جاهزة يا صاحبي', summary);
      sh.getRange(i + 1, 6).setValue(today + ' ' + now.getHours() + ':00');
      if (repeat === 'مرة') sh.getRange(i + 1, 2).setValue(''); // خلصت، ما تتكررش
    } catch (err) {
      logQuota_('schedule', 0, 0, 'error: ' + err.message);
    }
  }
}

function sendReminders_() {
  var rows = sheetRows_('Tasks');
  var open = rows.filter(function (r) { return r[2] === 'مفتوحة'; });
  if (open.length && new Date().getHours() === 9) {
    notify_('مهامك النهاردة يا صاحبي', open.map(function (r, i) { return (i + 1) + '. ' + r[1]; }).join('\n'));
  }
}

function notify_(subject, body) {
  var to = prop_('NOTIFY_EMAIL') || Session.getEffectiveUser().getEmail();
  if (to) GmailApp.sendEmail(to, subject, body);
}

/* ---------------- البحث والأخبار ---------------- */

function searchNews_(query) {
  if (!query) return 'أبحث عن إيه يا صاحبي؟';
  var out = [];
  try {
    var rss = UrlFetchApp.fetch('https://news.google.com/rss/search?q=' + encodeURIComponent(query) + '&hl=ar&gl=EG&ceid=EG:ar',
      { muteHttpExceptions: true }).getContentText();
    var items = rss.match(/<item>[\s\S]*?<\/item>/g) || [];
    items.slice(0, 8).forEach(function (it) {
      var title = (it.match(/<title>([\s\S]*?)<\/title>/) || [])[1] || '';
      var link = (it.match(/<link>([\s\S]*?)<\/link>/) || [])[1] || '';
      var date = (it.match(/<pubDate>([\s\S]*?)<\/pubDate>/) || [])[1] || '';
      out.push('• ' + stripTags_(title) + (date ? ' (' + date + ')' : '') + '\n' + link);
    });
  } catch (e) {}
  if (!out.length) {
    try {
      var ddg = JSON.parse(UrlFetchApp.fetch('https://api.duckduckgo.com/?q=' + encodeURIComponent(query) + '&format=json&no_html=1',
        { muteHttpExceptions: true }).getContentText());
      if (ddg.AbstractText) out.push(ddg.AbstractText + '\n' + (ddg.AbstractURL || ''));
    } catch (e) {}
  }
  return out.length ? ('أحدث أخبار «' + query + '» يا صاحبي:\n' + out.join('\n')) :
    'ما لقيتش نتائج دلوقتي يا صاحبي عن «' + query + '»، جرب كلمة تانية.';
}

function stripTags_(s) {
  return String(s).replace(/<!\[CDATA\[|\]\]>/g, '').replace(/<[^>]+>/g, '').trim();
}

/* ---------------- الملفات وDrive ---------------- */

function uploadFile_(body) {
  var name = String(body.name || 'ملف');
  var folderName = ['Temp', 'Permanent', 'Outputs'].indexOf(body.folder) >= 0 ? body.folder : 'Temp';
  var bytes = Utilities.base64Decode(String(body.base64 || ''));
  var blob = Utilities.newBlob(bytes, body.mime || 'application/octet-stream', name);
  var file = folder_(folderName).createFile(blob);
  sheet_('Files').appendRow([new Date(), name, folderName, file.getId(), bytes.length]);
  return { text: 'الملف اترفع يا صاحبي في ' + folderName + (folderName === 'Temp' ? ' وهيتمسح لوحده بعد ٧ أيام' : '') + '.',
           fileId: file.getId(), url: file.getUrl() };
}

function listFiles_(folderName) {
  var it = folder_(folderName).getFiles();
  var files = [];
  while (it.hasNext() && files.length < 50) {
    var f = it.next();
    files.push({ name: f.getName(), size: f.getSize(), url: f.getUrl(), updated: f.getLastUpdated() });
  }
  return { files: files };
}

function cleanupTemp_() {
  var cutoff = new Date(Date.now() - 7 * 24 * 3600 * 1000);
  var it = folder_('Temp').getFiles();
  while (it.hasNext()) {
    var f = it.next();
    if (f.getLastUpdated() < cutoff) f.setTrashed(true);
  }
}

function folder_(name) {
  var root = DriveApp.getFoldersByName('مساعدي الشخصي');
  var base = root.hasNext() ? root.next() : DriveApp.createFolder('مساعدي الشخصي');
  var sub = base.getFoldersByName(name);
  return sub.hasNext() ? sub.next() : base.createFolder(name);
}

/* ---------------- Sheets ---------------- */

function ensureBook_() {
  var id = prop_('SHEET_ID');
  if (id) { try { return SpreadsheetApp.openById(id); } catch (e) {} }
  var found = DriveApp.getFilesByName('مساعدي الشخصي — الذاكرة');
  var book = found.hasNext() ? SpreadsheetApp.open(found.next())
                             : SpreadsheetApp.create('مساعدي الشخصي — الذاكرة');
  PropertiesService.getScriptProperties().setProperty('SHEET_ID', book.getId());
  return book;
}

var SHEET_HEADERS = {
  Memory: ['الوقت', 'المعلومة'],
  Tasks: ['الوقت', 'المهمة', 'الحالة'],
  Schedule: ['اتعملت', 'الموضوع', 'الساعة', 'التكرار', 'إيميل', 'آخر تنفيذ'],
  Quota: ['الوقت', 'المستشار', 'حروف السؤال', 'حروف الرد', 'الحالة'],
  Results: ['الوقت', 'النوع', 'الطلب', 'النتيجة'],
  Files: ['الوقت', 'الاسم', 'المجلد', 'المعرف', 'الحجم'],
  Providers: ['المستشار', 'نجاح', 'فشل', 'آخر استخدام', 'آخر خطأ'],
  KeepAlive: ['الوقت', 'المصدر', 'الهدف', 'صاحي', 'كود الرد', 'ملحوظة'],
  PrivacyAudit: ['الوقت', 'مستوى الحساسية', 'المستشار', 'الإجراء']
};

function sheet_(name) {
  var book = ensureBook_();
  var sh = book.getSheetByName(name);
  if (!sh) {
    sh = book.insertSheet(name);
    sh.appendRow(SHEET_HEADERS[name] || ['الوقت', 'القيمة']);
  }
  return sh;
}

function sheetRows_(name) {
  var values = sheet_(name).getDataRange().getValues();
  return values.slice(1).filter(function (r) { return r.join('').trim() !== ''; });
}

function logQuota_(provider, qLen, aLen, state) {
  try { sheet_('Quota').appendRow([new Date(), provider, qLen, aLen, state]); } catch (e) {}
}

function saveResult_(kind, request, result) {
  try { sheet_('Results').appendRow([new Date(), kind, String(request).slice(0, 500), String(result).slice(0, 5000)]); } catch (e) {}
}

function status_() {
  var providers = configuredAdvisors_().map(function (a) { return a.name; });
  var trigger = ScriptApp.getProjectTriggers().some(function (t) { return t.getHandlerFunction() === 'hourly_'; });
  return {
    providers: providers,
    advisors: ADVISORS.map(function(a){return {name:a.name,free:a.free,trust:a.trust,freeNote:a.freeNote,configured:!!prop_(a.keyProp),enabled:advisorAllowed_(a,'public')};}),
    memory: sheetRows_('Memory').length,
    tasks: sheetRows_('Tasks').length,
    scheduled: sheetRows_('Schedule').filter(function (r) { return r[1]; }).length,
    trigger: trigger,
    wake: wakeStatus_(),
    time: new Date().toISOString()
  };
}

/* ---------------- جهاز الكلود (أدوات تقيلة) ----------------
   اختياري: حط WORKER_URL وWORKER_SECRET في Script Properties،
   والشغل المجدول يقدر يناديه: جدول موضوع بيبدأ بـ«جهاز:» زي
   «جهاز: تعليق صوتي لعقار في مدينتي» أو «جهاز: صحة» لفحص الجهاز. */

function workerCall_(path, payload) {
  var url = prop_('WORKER_URL');
  if (!url) return { ok: false, text: 'جهاز الكلود مش مربوط يا صاحبي — حط WORKER_URL وWORKER_SECRET في Script Properties.' };
  var r = UrlFetchApp.fetch(url.replace(/\/$/, '') + path, {
    method: path === '/health' ? 'get' : 'post',
    contentType: 'application/json',
    headers: { 'X-Worker-Token': prop_('WORKER_SECRET') },
    payload: path === '/health' ? undefined : JSON.stringify(payload || {}),
    muteHttpExceptions: true
  });
  try { return JSON.parse(r.getContentText()); }
  catch (e) { return { ok: r.getResponseCode() < 300, text: r.getContentText().slice(0, 500) }; }
}

function workerScheduled_(topic) {
  var rest = topic.replace(/^(جهاز:|worker:)\s*/, '');
  if (/صحة|health|شغال/.test(rest)) {
    var h = workerCall_('/health', {});
    return 'فحص جهاز الكلود: ' + JSON.stringify(h);
  }
  if (/تعليق صوتي|فويس/.test(rest)) {
    var v = workerCall_('/voiceover', { text: rest.replace(/تعليق صوتي|فويس أوفر/g, '').trim() });
    return 'التعليق الصوتي اتعمل على جهاز الكلود يا صاحبي (' +
      (v && v.ok === false ? v.text : 'ملف صوت جاهز من الشات') + ').';
  }
  var m = rest.match(/https?:\/\/\S+/);
  if (m && /فيديو|فرّغ|تفريغ|حلل/.test(rest)) {
    var res = workerCall_('/video-analyze', { url: m[0], frames: 8 });
    if (res && res.transcript) return 'تفريغ الفيديو من جهاز الكلود:\n' + res.transcript.timestamped;
    return 'جهاز الكلود ما عرفش يحلل الفيديو: ' + JSON.stringify(res).slice(0, 400);
  }
  return 'مش فاهم شغلانة جهاز الكلود دي يا صاحبي: «' + rest + '» — جرّب «جهاز: صحة» أو «جهاز: تعليق صوتي ...» أو رابط فيديو مع «فرّغ».';
}

/** منظومة إيقاظ متبادلة مشروعة — فحص صحة خفيف بس، من غير أي تحايل.
    السيرفر (Apps Script، صاحي دايمًا) يوقظ جهاز الكلود الأساسي والاحتياطي
    وn8n كل ٣٠ دقيقة، والشات والواجهة الأمامية يوقظوا من ناحيتهم.
    عاملين بالتبادل: لو واحد نام التاني يغطي، والتنبيه بالإيميل لو الكل نام.
    بصراحة: مفيش ضمان أبدي على استضافة مجانية — السياسات ممكن تنيّم
    الجهاز رغم الفحص، وساعتها أول طلب بيصحيه والاحتياطي بيغطي. */
function wakeTargets_() {
  var t = [];
  if (prop_('WORKER_URL')) t.push({ name: 'جهاز الكلود الأساسي', url: prop_('WORKER_URL') });
  if (prop_('WORKER_URL_2')) t.push({ name: 'جهاز الكلود الاحتياطي', url: prop_('WORKER_URL_2') });
  if (prop_('N8N_URL')) t.push({ name: 'n8n', url: prop_('N8N_URL') });
  return t;
}
function pingTarget_(target) {
  var base = target.url.replace(/\/$/, '');
  var paths = target.name === 'n8n' ? ['/healthz', '/'] : ['/config', '/health'];
  for (var i = 0; i < paths.length; i++) {
    try {
      var r = UrlFetchApp.fetch(base + paths[i], { muteHttpExceptions: true });
      var code = r.getResponseCode();
      if (code < 400) return { name: target.name, awake: true, code: code };
      if (i === paths.length - 1) return { name: target.name, awake: false, code: code };
    } catch (e) {
      if (i === paths.length - 1) return { name: target.name, awake: false, code: 0 };
    }
  }
}
function keepAliveWorker_(source) {
  var targets = wakeTargets_();
  if (!targets.length) return { ok: false, any_awake: false, devices: [],
    text: 'مفيش جهاز كلود مربوط بالسيرفر لسه يا صاحبي — حط WORKER_URL في Script Properties.' };
  var devices = targets.map(pingTarget_);
  var anyAwake = devices.some(function (d) { return d.awake; });
  try {
    devices.forEach(function (d) {
      sheet_('KeepAlive').appendRow([new Date(), source || 'trigger', d.name,
        d.awake ? 'صاحي ✅' : 'نايم 💤', d.code, anyAwake ? '' : 'الكل نايم']);
    });
  } catch (e) {}
  if (!anyAwake) {
    try { notify_('جهاز الكلود نام يا صاحبي 💤',
      'فحصت ' + devices.map(function (d) { return d.name; }).join(' و') +
      ' ولقيتهم نايمين. أول طلب من الشات هيصحيهم، والاحتياطي بيغطي لو مربوط.'); } catch (e) {}
  }
  return { ok: true, any_awake: anyAwake, devices: devices, checked_at: new Date().toISOString(),
    text: devices.map(function (d) { return d.name + ': ' + (d.awake ? 'صاحي ✅' : 'نايم 💤'); }).join('\n') };
}
/** تريجر كل ٣٠ دقيقة — أخف من حد خمول أغلب الاستضافات المجانية. */
function wakeTick_() { keepAliveWorker_('trigger-30m'); }
function wakeStatus_() {
  var rows = [];
  try { rows = sheetRows_('KeepAlive').slice(-6); } catch (e) {}
  return { targets: wakeTargets_().map(function (t) { return t.name; }),
    last_checks: rows.map(function (r) { return { at: String(r[0]), source: r[1], target: r[2], state: r[3] }; }) };
}
