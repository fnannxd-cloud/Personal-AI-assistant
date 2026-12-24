# جهاز الكلود — Hugging Face Spaces (Docker مجاني، من غير بطاقة)
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=7860 \
    HOME=/home/user U2NET_HOME=/home/user/.u2net

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-dejavu-core fonts-noto-core curl xvfb xauth \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && playwright install --with-deps chrome firefox \
    && rm -rf /var/lib/apt/lists/*

COPY app.py jobs.py ./

# تنزيل نماذج قص الخلفية وقت البناء عشان أول طلب ما يستناش (لو فشل، هتتنزل أول استخدام)
USER user
RUN python -c "from rembg import new_session; new_session('isnet-general-use'); new_session('u2net_human_seg')" || true

EXPOSE 7860
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]
