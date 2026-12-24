"""تعليق صوتي محلي مفتوح المصدر (Piper) — يشتغل على أي جهاز من غير بيئة Muse."""
import subprocess, sys, os
VOICE = os.path.join(os.path.dirname(__file__), "voices", "ar_JO-kareem-medium.onnx")
def speak(text, out_wav):
    p = subprocess.run([sys.executable, "-m", "piper", "--model", VOICE, "--output_file", out_wav],
                       input=text.encode(), capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode()[-500:])
    return out_wav
if __name__ == "__main__":
    print(speak(sys.argv[1], sys.argv[2]))
