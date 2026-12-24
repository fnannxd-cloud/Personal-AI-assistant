// واجهة جهاز الكلود — Cloudflare Worker مجاني، صاحي دايمًا (serverless).
// بيستقبل الطلب فورًا ويوزّعه على جهاز الكلود الأساسي، ولو نايم أو واقع
// يبدّل للاحتياطي لوحده، فالمستخدم ما يحسش بالنوم أصلًا.
// الإعدادات (Variables/Secrets في Cloudflare):
//   WORKER_URL        رابط جهاز الكلود الأساسي (Hugging Face Space)
//   WORKER_URL_2      رابط الجهاز الاحتياطي (اختياري)
//   WORKER_SECRET     كلمة سر الأجهزة
//   FRONTDOOR_SECRET  كلمة سر الواجهة (اللي الشات بيبعتها)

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
    if (url.pathname !== "/health" && env.FRONTDOOR_SECRET && given !== env.FRONTDOOR_SECRET) {
      return Response.json({ ok: false, error: "توكن غلط يا صاحبي" },
        { status: 401, headers: cors });
    }

    const devices = [env.WORKER_URL, env.WORKER_URL_2].filter(Boolean);
    if (!devices.length) {
      return Response.json({ ok: false, error: "مفيش جهاز كلود مربوط بالواجهة لسه" },
        { status: 503, headers: cors });
    }

    // /health من الواجهة نفسها فورًا + فحص الأجهزة في الخلفية (keep-alive)
    if (url.pathname === "/health") {
      const checks = await Promise.all(devices.map(async (d) => {
        try {
          // Gradio بيرد على /config وFastAPI على /health
          let r = await fetch(d.replace(/\/$/, "") + "/config",
            { signal: AbortSignal.timeout(8000) });
          if (!r.ok) r = await fetch(d.replace(/\/$/, "") + "/health",
            { signal: AbortSignal.timeout(8000) });
          return { device: d, awake: r.ok };
        } catch { return { device: d, awake: false }; }
      }));
      return Response.json({ ok: true, frontdoor: "awake",
        devices: checks, any_awake: checks.some((c) => c.awake) }, { headers: cors });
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
    const devices = [env.WORKER_URL, env.WORKER_URL_2].filter(Boolean);
    ctx.waitUntil(Promise.all(devices.map(async (d) => {
      const base = d.replace(/\/$/, "");
      const r = await fetch(base + "/config").catch(() => null);
      if (!r || !r.ok) await fetch(base + "/health").catch(() => null);
    })));
  },
};
