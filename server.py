#!/usr/bin/env python3
"""Сайт записи на IT-уроки. Заявки пишутся в файл, сообщения Рамиль отправляет сам."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
BOOKINGS = DATA / "bookings.jsonl"
CONFIG_PATH = ROOT / "config.json"

FORMATS = {
    "lesson": "Один урок",
    "week": "Неделя уроков",
    "month": "Месяц уроков",
    "task": "Помощь с задачей",
    "consult": "Консультация",
}

NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё \-']{1,79}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+()\-\s]{7,22}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_SLOTS = (
    "09:00–12:00",
    "12:00–15:00",
    "15:00–18:00",
    "18:00–21:00",
)
# Дата редакции на странице /privacy. Меняется вместе с текстом политики.
POLICY_VERSION = "2026-12-15"
RATE_WINDOW_SECONDS = 600

LOCK = threading.Lock()
RATE: dict[str, list[float]] = {}
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
}


def as_int(value, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def load_config() -> dict:
    cfg = {"host": "127.0.0.1", "port": 8787, "site_url": ""}
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"config.json не прочитан: {exc}", flush=True)
            loaded = {}
        if isinstance(loaded, dict):
            if str(loaded.get("host") or "").strip():
                cfg["host"] = str(loaded["host"]).strip()
            if "port" in loaded:
                cfg["port"] = as_int(loaded["port"], cfg["port"])
            if str(loaded.get("site_url") or "").strip():
                cfg["site_url"] = safe_site_url(str(loaded["site_url"]))
    if os.environ.get("HOST", "").strip():
        cfg["host"] = os.environ["HOST"].strip()
    if os.environ.get("PORT"):
        cfg["port"] = as_int(os.environ["PORT"], cfg["port"])
    if os.environ.get("SITE_URL", "").strip():
        cfg["site_url"] = safe_site_url(os.environ["SITE_URL"])
    return cfg


def safe_site_url(url: str) -> str:
    """Публичный адрес сайта без хвоста. Локальный адрес в каноникал не попадает."""
    raw = (url or "").strip().rstrip("/")
    if not raw or len(raw) > 200 or any(ch.isspace() or ch in "<>\"'\\" for ch in raw):
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return ""
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):
        return ""
    shown = f"[{host}]" if ":" in host else host
    if parsed.port and not (
        (parsed.scheme == "https" and parsed.port == 443)
        or (parsed.scheme == "http" and parsed.port == 80)
    ):
        shown += f":{parsed.port}"
    return f"{parsed.scheme}://{shown}"


def public_seo(html: str, site: str, path: str = "/") -> str:
    """Каноникал, Open Graph и абсолютные адреса в разметке — только для публичного сайта."""
    if not site or "</head>" not in html:
        return html
    root = site + "/"
    page = root if path in ("", "/") else site + "/" + path.strip("/")
    person = site + "/#ramil"
    safe_page = esc(page)
    safe_root = esc(root)
    tags = (
        f'  <link rel="canonical" href="{safe_page}">\n'
        f'  <link rel="alternate" hreflang="ru" href="{safe_page}">\n'
        f'  <link rel="alternate" hreflang="x-default" href="{safe_page}">\n'
        f'  <meta property="og:url" content="{safe_page}">\n'
        f'  <meta name="twitter:url" content="{safe_page}">\n'
        f'  <link rel="sitemap" type="application/xml" title="Sitemap" href="{safe_root}sitemap.xml">\n'
    )
    html = html.replace("</head>", tags + "</head>", 1)
    if path not in ("", "/"):
        return html
    page_json = json.dumps(page, ensure_ascii=False)
    person_json = json.dumps(person, ensure_ascii=False)
    html = html.replace(
        '"@type": "WebSite",\n          "name": "Уроки по IT — Рамиль",',
        '"@type": "WebSite",\n          "@id": '
        + page_json
        + ",\n          \"url\": "
        + page_json
        + ',\n          "name": "Уроки по IT — Рамиль",',
        1,
    )
    html = html.replace(
        '"@type": "Person",\n          "@id": "#ramil",',
        '"@type": "Person",\n          "@id": ' + person_json + ",\n          \"url\": " + page_json + ",",
        1,
    )
    html = html.replace(
        '"provider": { "@id": "#ramil" },',
        '"url": ' + page_json + ",\n          \"provider\": { \"@id\": " + person_json + " },",
        1,
    )
    return html


def esc(value: str) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def clean_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\x00", "")).strip()


def allow_rate(ip: str) -> bool:
    now = time.monotonic()
    hits = [stamp for stamp in RATE.get(ip, []) if now - stamp < RATE_WINDOW_SECONDS]
    if len(hits) >= 8:
        RATE[ip] = hits
        return False
    hits.append(now)
    RATE[ip] = hits
    return True


def validate(data: dict) -> dict[str, str]:
    errors: dict[str, str] = {}
    if clean_spaces(data.get("gotcha") or ""):
        errors["form"] = "Заявка не принята"
        return errors

    name = clean_spaces(data.get("name") or "")
    if not NAME_RE.fullmatch(name):
        errors["name"] = "Напишите имя буквами, без цифр"

    phone = clean_spaces(data.get("phone") or "")
    digits = re.sub(r"\D", "", phone)
    if not PHONE_RE.fullmatch(phone) or not 10 <= len(digits) <= 15:
        errors["phone"] = "Проверьте телефон: нужно от 10 до 15 цифр"

    email = clean_spaces(data.get("email") or "")
    if len(email) > 120 or not EMAIL_RE.fullmatch(email):
        errors["email"] = "Проверьте почту"

    if (data.get("format") or "").strip() not in FORMATS:
        errors["format"] = "Выберите формат"

    day = parse_day(data.get("day") or "")
    today = datetime.now().astimezone().date()
    if day is None or day < today or day > today + timedelta(days=60):
        errors["day"] = "Выберите день в ближайшие два месяца"

    if (data.get("time_slot") or "").strip() not in TIME_SLOTS:
        errors["time_slot"] = "Выберите промежуток времени"

    comment = re.sub(r"\n{3,}", "\n\n", (data.get("comment") or "").replace("\x00", "").strip())
    if len(comment) < 2:
        errors["comment"] = "Напишите, чему хотите научиться"
    elif len(comment) > 1000:
        errors["comment"] = "Комментарий длиннее 1000 символов"

    if clean_spaces(data.get("consent") or "") != "yes":
        errors["consent"] = "Нужно согласие на обработку персональных данных"
    return errors


def parse_day(value: str):
    value = (value or "").strip()
    if not DATE_RE.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def normalized(data: dict) -> dict:
    comment = re.sub(r"\n{3,}", "\n\n", (data.get("comment") or "").replace("\x00", "").strip())
    return {
        "name": clean_spaces(data.get("name") or ""),
        "phone": clean_spaces(data.get("phone") or ""),
        "email": clean_spaces(data.get("email") or ""),
        "format": (data.get("format") or "").strip(),
        "day": (data.get("day") or "").strip(),
        "time_slot": (data.get("time_slot") or "").strip(),
        "comment": comment,
        "consent": "yes",
        "policy_version": POLICY_VERSION,
    }


def append_booking(record: dict) -> None:
    DATA.mkdir(exist_ok=True)
    line = json.dumps(record, ensure_ascii=False)
    with LOCK:
        with BOOKINGS.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="robots" content="noindex">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/styles.css">
</head>
<body>
  <header class="nav">
    <div class="wrap nav-row">
      <a class="logo" href="/">Рамиль</a>
      <nav class="nav-links" aria-label="Разделы">
        <a href="/#formats">Форматы</a>
        <a href="/#book">Запись</a>
      </nav>
    </div>
  </header>
  {body}
  <footer class="footer">
    <div class="wrap footer-row">
      <p>Рамиль. Уроки по IT. <a href="tel:+79172817235">+7&nbsp;917&nbsp;281-72-35</a>, Макс</p>
      <p class="footer-links"><a href="/oferta">Оферта</a><a href="/privacy">Персональные данные</a><a href="/#book">Записаться</a></p>
    </div>
  </footer>
</body>
</html>
"""


def success_page() -> str:
    body = """
<main class="lesson-card">
  <p class="kicker">Запись</p>
  <h1>Заявка сохранена</h1>
  <p class="note">Я посмотрю её и напишу вам в Макс. Можно написать и самим: <a href="tel:+79172817235">+7 917 281-72-35</a>.</p>
  <p class="note"><a href="/">На главную</a></p>
</main>
"""
    return page("Заявка сохранена", body)


def error_page(errors: dict[str, str]) -> str:
    items = "".join(f"<li>{esc(text)}</li>" for text in errors.values())
    body = f"""
<main class="lesson-card">
  <p class="kicker">Заявка</p>
  <h1>Проверьте поля</h1>
  <ul>{items}</ul>
  <p class="note"><a href="/#book">Вернуться к форме</a></p>
</main>
"""
    return page("Проверьте заявку", body)


def not_found_page() -> str:
    body = """
<main class="lesson-card">
  <p class="kicker">404</p>
  <h1>Такой страницы нет</h1>
  <p class="note"><a href="/">На главную</a></p>
</main>
"""
    return page("Страница не найдена", body)


class Handler(BaseHTTPRequestHandler):
    server_version = "Lessons/1.0"

    def log_message(self, fmt: str, *args) -> None:
        # IP в журнал не пишем: для заявок он не нужен и в политике не числится сохранённым.
        print(fmt % args)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            self.send_error_page(404)
            return
        if path == "/robots.txt":
            self.robots()
            return
        if path == "/sitemap.xml":
            self.sitemap()
            return
        self.static(path)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/bookings":
            self.send_error_page(404)
            return
        self.booking()

    def booking(self) -> None:
        as_json = self.headers.get("Content-Type", "").startswith("application/json")
        ip = self.client_address[0]
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > 20_000:
            self.fail(as_json, {"form": "Слишком большая заявка"}, 400)
            return
        raw = self.rfile.read(length)
        try:
            data = decode_payload(raw, as_json)
        except ValueError:
            self.fail(as_json, {"form": "Не получилось прочитать заявку"}, 400)
            return

        with LOCK:
            allowed = allow_rate(ip)
        if not allowed:
            self.fail(as_json, {"form": "Слишком много заявок подряд. Напишите чуть позже."}, 429)
            return

        errors = validate(data)
        if errors:
            self.fail(as_json, errors, 400)
            return

        fields = normalized(data)
        record = {
            "id": uuid.uuid4().hex,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            **fields,
        }
        append_booking(record)
        print(
            "заявка {id} {fmt} {name} {phone} {day} {slot}".format(
                id=record["id"],
                fmt=fields["format"],
                name=fields["name"],
                phone=fields["phone"],
                day=fields["day"],
                slot=fields["time_slot"],
            ),
            flush=True,
        )
        if as_json:
            self.send_json(200, {"ok": True})
        else:
            self.send_html(200, success_page())

    def fail(self, as_json: bool, errors: dict[str, str], status: int) -> None:
        if as_json:
            self.send_json(status, {"ok": False, "errors": errors})
        else:
            self.send_html(status, error_page(errors))

    def robots(self) -> None:
        site = load_config()["site_url"]
        lines = [
            "User-agent: *",
            "Allow: /",
            "",
            "User-agent: Yandex",
            "Allow: /",
            "",
            "User-agent: Googlebot",
            "Allow: /",
            "",
        ]
        if site:
            lines.append(f"Sitemap: {site}/sitemap.xml")
            lines.append("")
        self.send_bytes(200, "\n".join(lines).encode("utf-8"), "text/plain; charset=utf-8")

    def sitemap(self) -> None:
        site = load_config()["site_url"]
        if not site:
            self.send_error_page(404)
            return
        pages = (
            ("/", "weekly", "1.0"),
            ("/oferta", "monthly", "0.3"),
            ("/privacy", "yearly", "0.2"),
        )
        items = []
        for url_path, freq, priority in pages:
            loc = esc(site + "/" if url_path == "/" else site + url_path)
            items.append(
                "  <url>\n"
                f"    <loc>{loc}</loc>\n"
                f"    <changefreq>{freq}</changefreq>\n"
                f"    <priority>{priority}</priority>\n"
                "  </url>\n"
            )
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(items)
            + "</urlset>\n"
        )
        self.send_bytes(200, xml.encode("utf-8"), "application/xml; charset=utf-8")

    def static(self, path: str) -> None:
        rel = "index.html" if path == "/" else path.lstrip("/").rstrip("/")
        if path != "/" and not Path(rel).suffix:
            rel += ".html"
        target = (STATIC / rel).resolve()
        if not target.is_relative_to(STATIC.resolve()) or target.suffix.lower() not in STATIC_TYPES:
            self.send_error_page(404)
            return
        if not target.is_file():
            self.send_error_page(404)
            return
        if target.suffix.lower() == ".html":
            page_path = "/oferta" if target.name == "oferta.html" else path
            if target.name == "index.html":
                page_path = "/"
            body = public_seo(
                target.read_text(encoding="utf-8"),
                load_config()["site_url"],
                page_path,
            ).encode("utf-8")
        else:
            body = target.read_bytes()
        self.send_response(200)
        self.common_headers()
        self.send_header("Content-Type", STATIC_TYPES[target.suffix.lower()])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.common_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, status: int, html: str) -> None:
        self.send_bytes(status, html.encode("utf-8"), "text/html; charset=utf-8")

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_page(self, status: int) -> None:
        self.send_html(status, not_found_page())

    def common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "style-src 'self'; "
            "font-src 'self'; "
            "script-src 'self'; "
            "img-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'",
        )


def decode_payload(raw: bytes, as_json: bool) -> dict:
    text = raw.decode("utf-8")
    if as_json:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("json")
        return {key: "" if value is None else str(value) for key, value in data.items()}
    parsed = parse_qs(text, keep_blank_values=True)
    return {key: values[0] if values else "" for key, values in parsed.items()}


class Server(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> None:
    cfg = load_config()
    DATA.mkdir(exist_ok=True)
    try:
        server = Server((cfg["host"], cfg["port"]), Handler)
    except OSError as exc:
        raise SystemExit(f"Не удалось занять {cfg['host']}:{cfg['port']}: {exc}") from exc
    shown = "127.0.0.1" if cfg["host"] in {"0.0.0.0", "::"} else cfg["host"]
    print(f"Уроки Рамиля: http://{shown}:{cfg['port']}", flush=True)
    print(f"Заявки: {BOOKINGS}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлен.", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()
