// واجهة جهاز الكلود — Cloudflare Worker مجاني، صاحي دايمًا (serverless).
// بيستقبل الطلب فورًا ويوزّعه على جهاز الكلود الأساسي، ولو نايم أو واقع
// يبدّل للاحتياطي لوحده، فالمستخدم ما يحسش بالنوم أصلًا.
// الإعدادات (Variables/Secrets في Cloudflare):
//   WORKER_URL        رابط جهاز الكلود الأساسي (Hugging Face Space)
//   WORKER_URL_2      رابط الجهاز الاحتياطي (اختياري)
//   WORKER_SECRET     كلمة سر الأجهزة
//   FRONTDOOR_SECRET  كلمة سر الواجهة (اللي الشات بيبعتها)
//   N8N_URL           رابط n8n (اختياري، بيتصحى مع الأجهزة)
// منظومة إيقاظ متبادلة: الواجهة دي serverless صاحية دايمًا، كرونها
// يفحص الجهازين وn8n، و/health و/wake يوقظوا عند الطلب. مفيش ضمان
// أبدي على المجاني، بس عاملين بالتبادل + إيقاظ عند أول طلب.

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type,X-Worker-Token,Authorization",
    };
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });

    const given = request.headers.get("X-Worker-Token") ||
      (request.headers.get("Authorization") || "").replace("Bearer ", "");
    if (!["/health","/wake"].includes(url.pathname) && env.FRONTDOOR_SECRET && given !== env.FRONTDOOR_SECRET) {
      return Response.json({ ok: false, error: "توكن غلط يا صاحبي" },
        { status: 401, headers: cors });
    }

    const devices = [env.WORKER_URL, env.WORKER_URL_2].filter(Boolean);
    if (!devices.length) {
      return Response.json({ ok: false, error: "مفيش جهاز كلود مربوط بالواجهة لسه" },
        { status: 503, headers: cors });
    }

    // /health و/wake: فحص + إيقاظ الجهازين وn8n، وحالة صريحة
    if (url.pathname === "/health" || url.pathname === "/wake") {
      const targets = devices.map((d) => ({ name: "worker", url: d }));
      if (env.N8N_URL) targets.push({ name: "n8n", url: env.N8N_URL });
      const checks = await Promise.all(targets.map(async (t) => {
        const base = t.url.replace(/\/$/, "");
        const paths = t.name === "n8n" ? ["/healthz", "/"] : ["/config", "/health"];
        const t0 = Date.now();
        for (const path of paths) {
          try {
            const r = await fetch(base + path, { signal: AbortSignal.timeout(15000) });
            if (r.ok) return { name: t.name, device: t.url, awake: true,
              ms: Date.now() - t0 };
          } catch {}
        }
        return { name: t.name, device: t.url, awake: false, ms: Date.now() - t0 };
      }));
      return Response.json({ ok: true, frontdoor: "awake",
        checked_at: new Date().toISOString(), devices: checks,
        any_awake: checks.some((c) => c.awake),
        note: "عاملين بالتبادل + إيقاظ عند أول طلب؛ مفيش ضمان أبدي على المجاني" },
        { headers: cors });
    }

    const body = request.method === "POST" ? await request.arrayBuffer() : undefined;
    let lastErr = null;
    for (const device of devices) {
      try {
        const headers = new Headers(request.headers);
        headers.set("X-Worker-Token", env.WORKER_SECRET || given);
        const r = await fetch(device.replace(/\/$/, "") + url.pathname, {
          method: request.method, headers, body,
          signal: AbortSignal.timeout(120000),
        });
        if (r.ok || r.status < 500) {
          const out = new Response(r.body, r);
          Object.entries(cors).forEach(([k, v]) => out.headers.set(k, v));
          return out;
        }
        lastErr = new Error("device " + r.status);
      } catch (e) { lastErr = e; } // نايم/واقع؟ جرّب الاحتياطي
    }
    return Response.json({ ok: false,
      error: "أجهزة الكلود كلها نايمة دلوقتي يا صاحبي، جرّب كمان دقيقة: " + lastErr },
      { status: 502, headers: cors });
  },

  // Cron كل ١٠ دقايق (من إعدادات الـ Worker): ping خفيف قبل حد الخمول
  async scheduled(event, env, ctx) {
    const targets = [env.WORKER_URL, env.WORKER_URL_2].filter(Boolean)
      .map((d) => ({ name: "worker", url: d }));
    if (env.N8N_URL) targets.push({ name: "n8n", url: env.N8N_URL });
    ctx.waitUntil(Promise.all(targets.map(async (t) => {
      const base = t.url.replace(/\/$/, "");
      const paths = t.name === "n8n" ? ["/healthz", "/"] : ["/config", "/health"];
      for (const path of paths) {
        const r = await fetch(base + path).catch(() => null);
        if (r && r.ok) break;
      }
    })));
  },
};
