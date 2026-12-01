import os
import re
import shutil
import tempfile
from urllib.parse import urlparse

import yt_dlp
from flask import Flask, jsonify, request, send_file
from flask import after_this_request

app = Flask(__name__)

ALLOWED_HOSTS = ("facebook.com", "fb.watch", "fb.com", "instagram.com", "youtube.com", "youtu.be")
MAX_SECONDS = int(os.environ.get("MAX_SECONDS", 3600))  # أقصى مدة للفيديو


def valid_url(url: str) -> bool:
    try:
        p = urlparse(url.strip())
    except Exception:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def base_opts(tmpdir=None):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    # ملف كوكيز اختياري للفيديوهات الخاصة بالأصدقاء/المجموعات
    cookies = os.environ.get("COOKIES_FILE") or "/etc/secrets/cookies.txt"
    if cookies and os.path.exists(cookies):
        opts["cookiefile"] = cookies
    if tmpdir:
        opts["outtmpl"] = os.path.join(tmpdir, "video.%(ext)s")
        opts["format"] = "best[ext=mp4][height<=720]/bestvideo[ext=mp4][height<=720]+bestaudio[ext=m4a]/best[height<=720]/best"
        opts["merge_output_format"] = "mp4"
    return opts


@app.get("/")
def index():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "index.html"), os.path.join(here, "static", "index.html")):
        if os.path.exists(p):
            return send_file(p)
    return "index.html غير موجود", 404


@app.post("/api/info")
def info():
    url = (request.get_json(silent=True) or {}).get("url", "")
    if not valid_url(url):
        return jsonify(error="الرابط غير مدعوم (فيسبوك أو إنستغرام أو يوتيوب فقط)"), 400
    try:
        with yt_dlp.YoutubeDL(base_opts()) as ydl:
            d = ydl.extract_info(url, download=False)
    except Exception as e:
        return jsonify(error=friendly_error(e)), 422
    if d.get("duration") and d["duration"] > MAX_SECONDS:
        return jsonify(error="الفيديو أطول من الحد المسموح"), 413
    return jsonify(
        title=d.get("title") or "فيديو",
        thumbnail=d.get("thumbnail"),
        duration=d.get("duration"),
        uploader=d.get("uploader"),
    )


@app.get("/api/download")
def download():
    url = request.args.get("url", "")
    if not valid_url(url):
        return jsonify(error="الرابط غير مدعوم (فيسبوك أو إنستغرام أو يوتيوب فقط)"), 400
    tmpdir = tempfile.mkdtemp(prefix="fbdl_")

    @after_this_request
    def cleanup(resp):
        shutil.rmtree(tmpdir, ignore_errors=True)
        return resp

    try:
        with yt_dlp.YoutubeDL(base_opts(tmpdir)) as ydl:
            ydl.extract_info(url, download=True)
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return jsonify(error=friendly_error(e)), 422

    files = [f for f in os.listdir(tmpdir) if f.startswith("video.")]
    if not files:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return jsonify(error="تعذّر إنشاء الملف"), 500
    path = os.path.join(tmpdir, files[0])
    return send_file(path, as_attachment=True, download_name="video.mp4",
                     mimetype="video/mp4")


def friendly_error(e: Exception) -> str:
    msg = str(e).lower()
    if "login" in msg or "private" in msg or "cookies" in msg:
        return "الفيديو خاص أو يتطلب تسجيل الدخول (أو الموقع يطلب التحقق)"
    if "unsupported url" in msg or "no video" in msg:
        return "لا يوجد فيديو في هذا الرابط"
    if "unavailable" in msg or "removed" in msg:
        return "الفيديو غير متاح أو محذوف"
    return "تعذّر جلب الفيديو، تأكد من الرابط وحاول مجدداً"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
