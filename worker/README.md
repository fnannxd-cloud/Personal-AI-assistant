---
title: مساعدي الشخصي — جهاز الكلود
emoji: 🖥️
colorFrom: green
colorTo: gray
sdk: gradio
sdk_version: 5.50.0
app_file: app.py
short_description: أدوات تقيلة للمساعد الشخصي
pinned: false
---

# 🖥️ جهاز الكلود

عامل الأدوات التقيلة لمساعدي الشخصي: قص خلفية ISNet، تحسين صور،
تفريغ Whisper، مونتاج ffmpeg، تحليل فيديو، موظف متصفح، تعليق صوتي Piper.
التعليمات بالعربي في `README-AR.md`.

النسخة دي Gradio عشان Docker Spaces بقت مدفوعة. اختار **Gradio ← Blank**
والهاردوير المجاني المتاح في حسابك (**CPU Basic** لو متاح، أو
**ZeroGPU Free** لو CPU Basic مقفول). كل دالة محتاجة كلمة سر الجهاز
`WORKER_SECRET` كأول مدخل.
