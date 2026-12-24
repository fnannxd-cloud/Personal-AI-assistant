"""File analyzer: read and dissect common file types with stdlib only.

No single tool reads literally every format, so this covers the common ones
deeply (text, code, CSV, JSON, HTML, PDF, DOCX, XLSX, ZIP, images) and falls
back to metadata + printable strings for anything else, so the assistant can
always say something useful and ask the model to go deeper when needed.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import struct
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
import xml.etree.ElementTree as ET

TEXT_EXTS = {
    ".txt", ".md", ".log", ".py", ".js", ".ts", ".java", ".c", ".cpp", ".h",
    ".css", ".xml", ".yaml", ".yml", ".toml", ".ini", ".sh", ".sql", ".php",
    ".rb", ".go", ".rs", ".swift", ".kt",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
MAX_READ = 8 * 1024 * 1024
PREVIEW = 2000


def _preview(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:PREVIEW] + ("…" if len(text) > PREVIEW else "")


def _decode(data: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "windows-1256", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())
            if self._in_title:
                self.title = data.strip()


def _image_size(data: bytes, ext: str) -> tuple[int, int] | None:
    try:
        if ext == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if ext == ".gif":
            return struct.unpack("<HH", data[6:10])
        if ext in (".jpg", ".jpeg"):
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                length = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + length
        if ext == ".bmp":
            w, h = struct.unpack("<ii", data[18:26])
            return abs(w), abs(h)
    except (struct.error, IndexError):
        return None
    return None


def _pdf_text(data: bytes) -> tuple[str, int]:
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = match.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        for text in re.findall(rb"\((?:\\.|[^\\()])*)\)\s*Tj", raw):
            chunks.append(_decode(text.replace(b"\\(", b"(").replace(b"\\)", b")")))
        for array in re.findall(rb"\[(.*?)\]\s*TJ", raw, re.S):
            parts = re.findall(rb"\((?:\\.|[^\\()])*)\)", array)
            if parts:
                chunks.append("".join(_decode(p) for p in parts))
    return "\n".join(chunks), pages


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for para in root.iterfind(".//w:p", ns):
        text = "".join(node.text or "" for node in para.iterfind(".//w:t", ns))
        if text.strip():
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _xlsx_info(path: Path) -> tuple[str, list[str]]:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        sheets = [n for n in names if n.startswith("xl/worksheets/sheet")]
        strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            for item in root.iterfind(".//m:si", ns):
                text = "".join(n.text or "" for n in item.iterfind(".//m:t", ns))
                if text.strip():
                    strings.append(text)
    return "\n".join(strings[:200]), sheets


def _pe_info(data: bytes) -> dict:
    """Static PE (.exe/.dll) analysis. Never executes the file."""
    info: dict = {"is_pe": False}
    if len(data) < 0x40 or data[:2] != b"MZ":
        return info
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off:pe_off+4] != b"PE\0\0":
        return info
    machine, sections, timestamp = struct.unpack_from("<HHI", data, pe_off + 4)
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from("<H", data, opt_off)[0] if opt_off + 2 <= len(data) else 0
    arch = {0x8664: "x64", 0x14C: "x86", 0xAA64: "ARM64"}.get(machine, hex(machine))
    section_names = []
    sec_off = opt_off + opt_size
    for i in range(min(sections, 32)):
        off = sec_off + i * 40
        if off + 40 > len(data):
            break
        name = data[off:off+8].split(b"\0")[0].decode("latin-1", "replace")
        vsize, _, raw_size = struct.unpack_from("<III", data, off + 8)
        section_names.append({"name": name, "virtual_size": vsize, "raw_size": raw_size})
    # Certificate table (Authenticode presence) is data directory #4.
    signed = False
    dd_base = opt_off + (112 if magic == 0x20B else 96)
    cert_entry = dd_base + 4 * 8
    if cert_entry + 8 <= len(data):
        cert_off, cert_size = struct.unpack_from("<II", data, cert_entry)
        signed = cert_size > 0
    strings = re.findall(rb"[\x20-\x7e]{6,}", data[:500_000])
    text = "\n".join(_decode(x) for x in strings)
    installer = None
    for marker, label in [(b"Nullsoft", "NSIS"), (b"Inno Setup", "Inno Setup"),
                          (b"InstallShield", "InstallShield"), (b"WiX", "WiX/MSI")]:
        if marker in data:
            installer = label
            break
    dlls = sorted(set(re.findall(r"[A-Za-z0-9_\-]+\.dll", text, re.I)))[:30]
    urls = sorted(set(re.findall(r"https?://[^\s\"\'<>]+", text)))[:20]
    info.update({
        "is_pe": True, "arch": arch, "sections": section_names,
        "timestamp": timestamp, "signed": signed, "installer": installer,
        "dlls": dlls, "urls": urls,
        "sha256": hashlib.sha256(data).hexdigest(),
        "strings_preview": text[:PREVIEW],
    })
    return info


def analyze_file(path: str | Path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"الملف مش موجود: {path}")
    data = path.read_bytes()[:MAX_READ]
    ext = path.suffix.lower()
    result: dict = {
        "name": path.name,
        "extension": ext,
        "size_bytes": path.stat().st_size,
        "kind": "unknown",
        "summary": "",
        "text_preview": "",
        "metadata": {},
    }

    if ext in TEXT_EXTS or ext == "":
        text = _decode(data)
        result.update(kind="text", text_preview=_preview(text),
                      summary=f"ملف نصي، {len(text.splitlines())} سطر، {len(text.split())} كلمة.")
    elif ext == ".csv":
        text = _decode(data)
        rows = list(csv.reader(io.StringIO(text)))
        headers = rows[0] if rows else []
        result.update(kind="csv", text_preview=_preview(text),
                      metadata={"headers": headers, "rows": max(len(rows) - 1, 0),
                                "columns": len(headers)},
                      summary=f"جدول CSV: {max(len(rows)-1,0)} صف و{len(headers)} عمود: {', '.join(headers)}.")
    elif ext == ".json":
        parsed = json.loads(_decode(data))
        keys = list(parsed.keys()) if isinstance(parsed, dict) else []
        result.update(kind="json", text_preview=_preview(json.dumps(parsed, ensure_ascii=False, indent=2)),
                      metadata={"top_level_keys": keys,
                                "items": len(parsed) if hasattr(parsed, "__len__") else None},
                      summary=f"JSON من نوع {type(parsed).__name__}" + (f" بمفاتيح: {', '.join(keys)}." if keys else "."))
    elif ext in (".html", ".htm"):
        parser = _TextExtractor()
        parser.feed(_decode(data))
        text = "\n".join(parser.parts)
        result.update(kind="html", text_preview=_preview(text),
                      metadata={"title": parser.title},
                      summary=f"صفحة HTML بعنوان: {parser.title or 'بدون عنوان'}.")
    elif ext in IMAGE_EXTS:
        size = _image_size(data, ext)
        result.update(kind="image",
                      metadata={"dimensions": list(size) if size else None},
                      summary="صورة" + (f" أبعادها {size[0]}×{size[1]}." if size else ".")
                      + " التحليل البصري العميق يحتاج نموذج رؤية.")
        if ext == ".svg":
            result["text_preview"] = _preview(_decode(data))
    elif ext in AUDIO_EXTS:
        result.update(kind="audio", summary="ملف صوتي. التفريغ النصي يحتاج نموذج صوت (مثل Whisper المجاني).")
    elif ext in VIDEO_EXTS:
        result.update(kind="video",
                      summary="ملف فيديو. التحليل الكامل يكون باستخراج الصوت واللقطات ثم نموذج وسائط.")
    elif ext == ".pdf":
        text, pages = _pdf_text(data)
        result.update(kind="pdf", text_preview=_preview(text),
                      metadata={"pages_approx": pages},
                      summary=f"PDF بحوالي {pages} صفحة" + (" وتم استخراج نصه." if text else "، ونصه مش قابل للاستخراج المباشر (ممكن يكون صور ممسوحة)."))
    elif ext == ".docx":
        text = _docx_text(path)
        result.update(kind="docx", text_preview=_preview(text),
                      summary=f"مستند Word، {len(text.split())} كلمة.")
    elif ext == ".xlsx":
        text, sheets = _xlsx_info(path)
        result.update(kind="xlsx", text_preview=_preview(text),
                      metadata={"sheets": len(sheets)},
                      summary=f"ملف Excel فيه {len(sheets)} شيت.")
    elif ext == ".zip":
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
        listing = "\n".join(f"{i.filename} ({i.file_size} bytes)" for i in infos[:100])
        result.update(kind="zip", text_preview=_preview(listing),
                      metadata={"entries": len(infos)},
                      summary=f"أرشيف ZIP فيه {len(infos)} عنصر.")
    elif ext in (".exe", ".dll", ".msi", ".sys"):
        pe = _pe_info(data)
        if pe["is_pe"]:
            result.update(
                kind="exe", text_preview=_preview(pe.pop("strings_preview")),
                metadata=pe,
                summary=(
                    f"ملف تثبيت/تنفيذي {pe['arch']}"
                    + (f" من نوع {pe['installer']}" if pe["installer"] else "")
                    + ("، وموقّع رقميًا." if pe["signed"] else "، وغير موقّع رقميًا (خلي بالك).")
                    + f" أقسامه: {', '.join(s['name'] for s in pe['sections'])}."
                    + " التحليل ثابت من غير تشغيل الملف."
                ),
            )
        else:
            result.update(kind="exe",
                          summary="الملف امتداده تنفيذي لكن بنيته مش PE سليمة، وده مؤشر يستحق الحذر.")
    else:
        strings = re.findall(rb"[\x20-\x7e]{6,}", data[:200_000])
        result.update(
            text_preview=_preview("\n".join(_decode(s) for s in strings[:50])),
            metadata={"magic_hex": data[:8].hex()},
            summary="نوع غير معروف أو ثنائي؛ عرضنا بياناته الأساسية ونصوص قابلة للقراءة منه، والنموذج يقدر يكمّل التحليل.",
        )
    return result
