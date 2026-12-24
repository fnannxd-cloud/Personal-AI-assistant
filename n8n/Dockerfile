# n8n — ذراع أتمتة المساعد الشخصي على Hugging Face Spaces (Docker)
# الصورة الرسمية، والمنفذ 7860 هو اللي Hugging Face بيفتحه للعامة.
# قاعدة البيانات والأسرار بتتظبط من Settings ← Variables and secrets
# في الـ Space نفسه، مش هنا في الكود أبدًا (شوف README-AR.md).
FROM n8nio/n8n:latest

ENV N8N_PORT=7860 \
    N8N_LISTEN_ADDRESS=0.0.0.0 \
    N8N_PROTOCOL=https \
    GENERIC_TIMEZONE=Africa/Cairo \
    TZ=Africa/Cairo \
    N8N_DIAGNOSTICS_ENABLED=false \
    N8N_PERSONALIZATION_ENABLED=false

EXPOSE 7860
CMD ["start"]
