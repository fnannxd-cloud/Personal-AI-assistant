# ☁️ السيرفر السحابي المجاني — بيشتغل وجهازك مقفول

ده سيرفر صغير بيشتغل على حساب جوجل بتاعك ٢٤ ساعة، من غير ما تدفع حاجة
ومن غير بطاقة. هو اللي هيعمل الشغل المجدول (أخبار، تذكيرات، تنضيف ملفات)
حتى وجهازك مقفول، وهيخزن ذاكرتك ومهامك وملفاتك في Drive وSheets بتوعك.

## التركيب مرة واحدة (٥ دقايق)

1. افتح [script.google.com](https://script.google.com) وسجل دخول بحساب جوجل بتاعك.
2. دوس **مشروع جديد** (New project).
3. امسح أي كود موجود، والصق كود ملف `Code.gs` كله مكانه.
4. من الشمال دوس ⚙️ **إعدادات المشروع** (Project Settings)، وانزل لحد
   **خصائص النص البرمجي** (Script Properties)، ودوس **إضافة خاصية** وحط:
   - `SHARED_SECRET` = أي كلمة سر من عندك (دي اللي هتحطها في الشات بعد كده)
   - `GEMINI_API_KEY` = مفتاح Gemini المجاني من [AI Studio](https://aistudio.google.com/apikey)
   - اختياري: `GROQ_API_KEY` و`OPENROUTER_API_KEY` كمستشارين احتياطي
     (لو كوتا واحد خلصت، بيكمل على اللي بعده لوحده)
5. ارجع للمحرر، اختار دالة `setup` من فوق ودوس **تشغيل** (Run).
   هيطلب منك توافق على الصلاحيات (Drive وSheets وGmail) — دي صلاحيات
   لحسابك إنت، وافق عليها. الخطوة دي بتفعل الشغل الساعي التلقائي.
6. دوس **نشر** (Deploy) ← **نشر جديد** (New deployment) ← اختار النوع
   **تطبيق ويب** (Web app)، وخلي:
   - التنفيذ باسم: **أنا** (Me)
   - مين يقدر يوصل: **أي حد** (Anyone)
7. دوس نشر، وانسخ **رابط تطبيق الويب** اللي هيظهر لك.
8. افتح الشات، دوس ➕ ← **☁️ السيرفر السحابي**، والصق الرابط وكلمة السر.
   خلاص، كده مربوط.

> كل ما تعدل الكود بعد كده: نشر ← إدارة عمليات النشر ← تعديل ← إصدار جديد.

## بيشتغل إيه وجهازك مقفول؟

- ✅ شغل مجدول: «جدول أخبار الدهب كل يوم الساعة ٩» — بيبحث ويلخص
  ويحفظ النتيجة ويبعتها لك إيميل في وقتها
- ✅ تذكير بالمهام المفتوحة كل يوم ٩ الصبح على إيميلك
- ✅ تنضيف مجلد Temp: أي ملف مؤقت عدى عليه ٧ أيام يتمسح لوحده
- ✅ ذاكرة ومهام وملفات محفوظة في حسابك، تلاقيها من أي جهاز
- ✅ مستشارين بدلاء: Gemini ثم Groq ثم OpenRouter، مع سجل كوتا في Sheets

## الحدود بصراحة (المجاني له سقف)

- تشغيل مجدول: **٩٠ دقيقة في اليوم** كحد أقصى، وكل تشغيلة **٦ دقائق**
  بالكتير — كفاية جدًا لشغلنا الساعي الخفيف
- Drive المجاني **١٥ جيجا** مشتركة بين Drive وGmail والصور — الفيديوهات
  الكبيرة هتملاها بسرعة، عشان كده المؤقت بيتمسح لوحده
- مفاتيح المستشارين المجانية ليها كوتا يومية وبتتغير من وقت للتاني،
  وعشان كده في بدلاء بيكملوا ورا بعض
- البيانات اللي تبعتها لمستشار مجاني بتخضع لشروطه — ما تبعتش أسرار
  أو بيانات حساسة جدًا في الشات
- كلمة السر (`SHARED_SECRET`) هي اللي بتحمي سيرفرك، ما تشاركهاش مع حد

## ملفاتك هتروح فين؟

في Drive بتاعك، مجلد **«مساعدي الشخصي»** وجواه:
`Temp` (مؤقت، بيتمسح بعد ٧ أيام) — `Permanent` (المهم بس) — `Outputs` (النتائج).
والذاكرة والمهام والجدولة في ملف Sheets اسمه **«مساعدي الشخصي — الذاكرة»**.

## المستشارين الاحتياطي — كل ما تزود مفاتيح، الشغل ما يقفش

السيرفر بيوزع الحمل بالتدوير على كل المستشارين اللي حاطط مفاتيحهم،
ولو واحد كوتته خلصت (429) أو وقع، بيكمل على اللي بعده لوحده.
حط المفاتيح في **Script Properties** بس. كلهم مجانيين من غير بطاقة
إلا اللي مكتوب جنبه غير كده:

| المستشار | تجيب المفتاح منين | اسم الخاصية | ملحوظة |
|---|---|---|---|
| Gemini | [AI Studio](https://aistudio.google.com/apikey) | `GEMINI_API_KEY` | مجاني، الأساسي |
| Groq | [console.groq.com/keys](https://console.groq.com/keys) | `GROQ_API_KEY` | مجاني وسريع |
| Cerebras | [cloud.cerebras.ai](https://cloud.cerebras.ai) | `CEREBRAS_API_KEY` | مجاني |
| OpenRouter | [openrouter.ai/keys](https://openrouter.ai/keys) | `OPENROUTER_API_KEY` | موديلات `:free` مجانية |
| Mistral | [console.mistral.ai](https://console.mistral.ai) | `MISTRAL_API_KEY` | طبقة مجانية تجريبية |
| Cohere | [dashboard.cohere.com/api-keys](https://dashboard.cohere.com/api-keys) | `COHERE_API_KEY` | مفتاح تجريبي مجاني |
| Together | [api.together.ai/settings/api-keys](https://api.together.ai/settings/api-keys) | `TOGETHER_API_KEY` | موديلات Free مجانية |
| SambaNova | [cloud.sambanova.ai](https://cloud.sambanova.ai) | `SAMBANOVA_API_KEY` | مجاني |
| NVIDIA NIM | [build.nvidia.com](https://build.nvidia.com) | `NVIDIA_API_KEY` | رصيد تجريبي مجاني |
| GitHub Models | [github.com/settings/tokens](https://github.com/settings/tokens) | `GITHUB_MODELS_TOKEN` | توكن GitHub، مجاني بحدود |
| Hugging Face | [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) | `HF_TOKEN` | مجاني بحدود شهرية |
| Cloudflare Workers AI | [dash.cloudflare.com](https://dash.cloudflare.com) | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | مجاني يوميًا، محتاج الخاصيتين |
| DeepSeek | [platform.deepseek.com](https://platform.deepseek.com) | `DEEPSEEK_API_KEY` | ⚠️ مدفوع رخيص، مش مجاني دائم |

- تغيير موديل أي مستشار: خاصية زي `GROQ_MODEL` (اختيارية).
- حالة كل مستشار (نجاح/فشل/آخر خطأ) في شيت **Providers**،
  وكل طلب في شيت **Quota**.
- ⚠️ أسماء الموديلات المجانية وحدودها بتتغير من الشركات؛ لو مستشار
  وقف، شوف آخر خطأ في شيت Providers وغيّر الموديل من خاصيته.
- بعد تعديل الكود: نشر ← إدارة عمليات النشر ← تعديل ← إصدار جديد.
