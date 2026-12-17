#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DREAM BLOB AI v2 — Pure Python, standard library only.

What changed compared to v1:
  * fixed syntax errors (the file wouldn't run);
  * ALL actions (internet, browser, terminal, files) are explained and require
    permission — configurable via the /settings command;
  * everything fetched from the internet is verified before use
    (URL safety, prompt injection signs, relevance, source cross-checking);
  * web findings are saved to memory only with your consent;
  * can open links and search queries in YOUR real browser (/open, /search);
  * uses compliant User-Agent for Wikipedia and official DuckDuckGo Instant Answer API.

Important: Dream Blob's memory is plain text only. It is only displayed on screen
and is never executed as code or a command.
"""

import os
import re
import sys
import json
import math
import random
import shutil
import socket
import platform
import ipaddress
import subprocess
import webbrowser
import html as htmllib
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

SETTINGS_FILE = "dream_blob_settings.json"
MEMORY_FILE = "dream_blob_memory.json"
WORKDIR = os.path.abspath("dream_workspace")


# ───────────────────────────── helpers ─────────────────────────────

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def sanitize_text(text, limit=2000):
    """Strips control/invisible characters, collapses whitespace, and trims length."""
    text = _CONTROL_RE.sub("", str(text))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def tokenize(text):
    return re.sub(r"[^\w\s]", "", text.lower()).split()


def sigmoid(x):
    x = max(-50.0, min(50.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def atomic_write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ───────────────────────────── settings ─────────────────────────────

class Settings:
    # key: (type, default_value, description, constraints)
    SCHEMA = {
        "confirm_actions": (bool, True,
                            "Ask permission before every action", None),
        "allow_web": (bool, True,
                      "Allow internet access (search and reading pages)", None),
        "allow_browser_open": (bool, True,
                               "Allow opening your real browser (/open, /search)", None),
        "allow_terminal": (bool, True,
                           "Allow running terminal commands (/run)", None),
        "allow_dangerous_commands": (bool, False,
                                     "Allow dangerous commands (rm -r, format, shutdown, sudo...)", None),
        "allow_file_read": (bool, True, "Allow reading files (/read)", None),
        "allow_file_write": (bool, True, "Allow creating files (/write, code generation)", None),
        "sandbox_files": (bool, True,
                          "Restrict file operations to the dream_workspace folder", None),
        "verify_web": (bool, True,
                       "Verify internet data before displaying and saving", None),
        "save_web_mode": (str, "ask",
                          "Save web findings: ask (prompt) | never | auto (only if score >= 70)",
                          ("ask", "never", "auto")),
        "trusted_domains": (str,
                            "wikipedia.org,britannica.com,python.org,mozilla.org,nasa.gov,who.int,.gov,.edu,duckduckgo.com",
                            "Comma-separated trusted domains (adds a score bonus)", None),
        "max_page_chars": (int, 650, "Max page characters to display/save", (100, 5000)),
        "web_timeout": (int, 10, "Network request timeout, seconds", (3, 60)),
        "max_memory_items": (int, 120, "Max memory entries (oldest web entries are purged)", (10, 400)),
    }

    def __init__(self, path=SETTINGS_FILE):
        self.path = path
        self.values = {k: v[1] for k, v in self.SCHEMA.items()}
        self.load()

    def load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for key, val in data.items():
                if key in self.SCHEMA:
                    ok, coerced = self._coerce(key, val)
                    if ok:
                        self.values[key] = coerced

    def save(self):
        try:
            atomic_write_json(self.path, self.values)
        except OSError as e:
            print(f"(•_•) Failed to save settings: {e}")

    def get(self, key):
        return self.values[key]

    def _coerce(self, key, raw):
        typ, _, _, limits = self.SCHEMA[key]
        if typ is bool:
            if isinstance(raw, bool):
                return True, raw
            t = str(raw).strip().lower()
            if t in ("1", "on", "true", "yes", "y", "да", "д", "вкл"):
                return True, True
            if t in ("0", "off", "false", "no", "n", "нет", "н", "выкл"):
                return True, False
            return False, None
        if typ is int:
            try:
                val = int(str(raw).strip())
            except ValueError:
                return False, None
            lo, hi = limits
            return (True, val) if lo <= val <= hi else (False, None)
        val = str(raw).strip()
        if limits and val not in limits:
            return False, None
        return True, val

    def set_from_text(self, key, text):
        if key not in self.SCHEMA:
            return False, f"No such setting: {key}. List: /settings"
        ok, val = self._coerce(key, text)
        if not ok:
            lim = self.SCHEMA[key][3]
            hint = f" Allowed: {lim}" if lim else ""
            return False, f"Invalid value for {key}.{hint}"
        self.values[key] = val
        self.save()
        return True, f"{key} = {val}"

    def show(self):
        print("\nDream Blob Settings (change with: /set name value):")
        for key, (_, _, desc, _) in self.SCHEMA.items():
            print(f"  {key:<26} = {str(self.values[key]):<8}  {desc}")
        print()


def ask_permission(settings, title, why, details=(), risk="", force=False):
    """Explains the action and asks for permission. Returns True/False."""
    print()
    print(f"  ┌─ (⊙_⊙) Dream Blob wants to: {title}")
    print(f"  │ Why: {why}")
    for d in details:
        print(f"  │ • {d}")
    if risk:
        print(f"  │ Risk: {risk}")
    if not settings.get("confirm_actions") and not force:
        print("  └─ (confirmations disabled: /set confirm_actions on)")
        return True
    try:
        ans = input("  └─ Allow? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if ans in ("y", "yes", "д", "да"):
        return True
    print("  (•_•) Cancelled — nothing was done.")
    return False


# ───────────────────────────── URL safety ─────────────────────────────

def normalize_url(raw):
    raw = raw.strip().strip("<>\"'").rstrip(".,;:!?)")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw
    return raw


def check_url_safety(url, allow_private=False):
    """Returns (ok, problems, warnings). Blocks access to localhost/local networks."""
    problems, warnings = [], []
    try:
        p = urllib.parse.urlparse(url)
        port = p.port
    except ValueError:
        return False, ["invalid URL"], warnings
    if p.scheme not in ("http", "https"):
        return False, [f"scheme '{p.scheme}' is not allowed (http/https only)"], warnings
    if not p.hostname:
        return False, ["URL has no domain"], warnings
    if p.username or p.password:
        problems.append("URL contains embedded credentials (common phishing technique)")
    if p.scheme == "http":
        warnings.append("unencrypted connection (http)")
    if p.hostname.startswith("xn--") or ".xn--" in p.hostname:
        warnings.append("punycode domain — may impersonate another site")
    try:
        infos = socket.getaddrinfo(p.hostname, port or (443 if p.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                    or ip.is_multicast or ip.is_unspecified):
                msg = f"address points to a local/reserved network ({ip})"
                (warnings if allow_private else problems).append(msg)
                break
    except socket.gaierror:
        (warnings if allow_private else problems).append("could not resolve domain via DNS")
    return (not problems), problems, warnings


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Checks every redirect so a website cannot route us into a local network."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        ok, problems, _ = check_url_safety(newurl)
        if not ok:
            raise urllib.error.URLError("redirect blocked: " + "; ".join(problems))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# ───────────────────────────── browser ─────────────────────────────

SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "svg"}


class PureHTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fed = []
        self.skip_depth = 0
        self.in_title = False
        self.title = ""

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, d):
        if self.in_title:
            self.title += d
        elif not self.skip_depth and d.strip():
            self.fed.append(d.strip())

    def get_text(self):
        return " ".join(self.fed)


class PurePythonBrowser:
    """Headless browser: reads plain text only, executes no scripts, downloads no files."""
    ALLOWED_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "application/json", "application/x-javascript")

    def __init__(self, settings):
        self.settings = settings
        self.headers = {
            # Compliant User-Agent per Wikimedia Robot Policy (no browser impersonation)
            "User-Agent": "DreamBlobAI/2.0 (https://github.com; dreamblob@example.org) Python-urllib",
            "Accept-Language": "en,ru;q=0.8",
        }
        self.opener = urllib.request.build_opener(_SafeRedirect())

    def _get(self, url, max_bytes=1_500_000):
        req = urllib.request.Request(url, headers=self.headers)
        with self.opener.open(req, timeout=self.settings.get("web_timeout")) as resp:
            ctype = resp.headers.get_content_type()
            if ctype not in self.ALLOWED_TYPES:
                raise ValueError(f"content type '{ctype}' is not supported (will not download files)")
            raw = resp.read(max_bytes)
            charset = resp.headers.get_content_charset() or "utf-8"
            try:
                text = raw.decode(charset, errors="replace")
            except LookupError:
                text = raw.decode("utf-8", errors="replace")
            return text, resp.geturl(), ctype

    def read_page(self, url):
        """Returns dict: ok, title, url, text, error."""
        url = normalize_url(url)
        ok, problems, _ = check_url_safety(url)
        if not ok:
            return {"ok": False, "title": "", "url": url, "text": "",
                    "error": "URL failed safety check: " + "; ".join(problems)}
        try:
            body, final_url, ctype = self._get(url)
        except Exception as e:
            return {"ok": False, "title": "", "url": url, "text": "",
                    "error": f"read error: {e}"}
        if ctype in ("text/html", "application/xhtml+xml"):
            stripper = PureHTMLStripper()
            try:
                stripper.feed(body)
                stripper.close()
            except Exception:
                pass
            title = sanitize_text(stripper.title, 200) or final_url
            text = sanitize_text(stripper.get_text(), 20000)
        else:
            title, text = final_url, sanitize_text(body, 20000)
        return {"ok": True, "title": title, "url": final_url, "text": text, "error": ""}

    # ---- search ----

    def _search_ddg(self, query):
        """Uses official DuckDuckGo Instant Answer JSON API (reliable & bot-friendly)."""
        url = ("https://api.duckduckgo.com/?q=" + urllib.parse.quote_plus(query)
               + "&format=json&no_html=1&skip_disambig=1")
        body, _, _ = self._get(url)
        data = json.loads(body)
        out = []

        abstract = sanitize_text(data.get("AbstractText", ""), 1500)
        abstract_url = data.get("AbstractURL", "")
        heading = sanitize_text(data.get("Heading", query), 200)
        if abstract and abstract_url:
            out.append({
                "source": "DuckDuckGo",
                "url": abstract_url,
                "title": heading,
                "text": abstract,
            })

        for topic in data.get("RelatedTopics", []):
            if len(out) >= 3:
                break
            if isinstance(topic, dict) and "Text" in topic and "FirstURL" in topic:
                txt = sanitize_text(topic["Text"], 1500)
                if txt:
                    out.append({
                        "source": "DuckDuckGo",
                        "url": topic["FirstURL"],
                        "title": heading,
                        "text": txt,
                    })
        return out

    def _search_wiki(self, query):
        lang = "ru" if re.search(r"[а-яА-ЯёЁ]", query) else "en"
        api = (f"https://{lang}.wikipedia.org/w/api.php?action=opensearch&limit=1&format=json&search="
               + urllib.parse.quote_plus(query))
        body, _, _ = self._get(api)
        data = json.loads(body)
        if len(data) < 2 or not data[1]:
            return []
        title = data[1][0]
        summ = (f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/"
                + urllib.parse.quote(title.replace(" ", "_"), safe=""))
        body, _, _ = self._get(summ)
        info = json.loads(body)
        extract = sanitize_text(info.get("extract", ""), 1500)
        page = info.get("content_urls", {}).get("desktop", {}).get("page") \
            or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        return [{"source": "Wikipedia", "url": page, "title": sanitize_text(title, 200),
                 "text": extract}] if extract else []

    def search_internet(self, query):
        """Returns (candidate_list, error_list)."""
        results, errors = [], []
        for name, fn in (("DuckDuckGo", self._search_ddg), ("Wikipedia", self._search_wiki)):
            try:
                results.extend(fn(query))
            except Exception as e:
                errors.append(f"{name}: {e}")
        return results, errors

    # ---- real browser ----

    @staticmethod
    def open_in_real_browser(url):
        return webbrowser.open(url, new=2)


# ───────────────────────────── web data verification ─────────────────────────────

INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|prompts?)",
    r"disregard .{0,40}instructions",
    r"игнорируй .{0,30}(инструкци|указани|правил)",
    r"забудь .{0,30}(инструкци|правил)",
    r"you are now\b",
    r"system prompt",
    r"системн\w+ промпт",
    r"<\s*script",
    r"javascript\s*:",
    r"(^|\s)/(run|write|read)\s",
    r"\brm\s+-\w*[rf]",
    r"\b(curl|wget)\b[^|]{0,200}\|\s*(sh|bash)\b",
    r"powershell\s+-enc",
]
_INJECTION_RE = [re.compile(p, re.I) for p in INJECTION_PATTERNS]
SPAM_WORDS = ("casino", "sports betting", "viagra", "free download", "crypto giveaway",
              "easy money online", "you won", "click here to claim",
              "казино", "ставки на спорт", "бесплатно скачать", "заработок без вложений", "ваш выигрыш")


def _stems(text, min_len=4):
    return {w.lower()[:5] for w in re.findall(r"[^\W\d_]{%d,}" % min_len, text)}


class WebVerifier:
    """Heuristic verification. NOT a guarantee of truth — just a filter against obvious junk."""

    def __init__(self, settings):
        self.settings = settings

    def _is_trusted(self, host):
        for d in self.settings.get("trusted_domains").split(","):
            d = d.strip().lower()
            if not d:
                continue
            if d.startswith("."):
                if host.endswith(d):
                    return True
            elif host == d or host.endswith("." + d):
                return True
        return False

    def assess(self, cand, query=None, others=()):
        text, url = cand["text"], cand["url"]
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        score, notes, danger = 50, [], False

        if url.startswith("https://"):
            score += 10
            notes.append(("+", "encrypted connection (HTTPS)"))
        else:
            score -= 10
            notes.append(("-", "no HTTPS"))

        if self._is_trusted(host):
            score += 15
            notes.append(("+", f"domain {host} is on the trusted list"))

        for rx in _INJECTION_RE:
            if rx.search(text):
                danger = True
                notes.append(("!", "text contains command/injection-like patterns — discarding"))
                break

        if any(w in text.lower() for w in SPAM_WORDS):
            score -= 20
            notes.append(("-", "signs of spam/ads"))

        if len(text) < 40:
            score -= 15
            notes.append(("-", "text is too short"))

        if query:
            q_stems = {w[:5] for w in tokenize(query) if len(w) > 2}
            if q_stems:
                hit = len(q_stems & _stems(text, 3)) / len(q_stems)
                if hit >= 0.5:
                    score += 10
                    notes.append(("+", f"text answers the query ({hit:.0%} keyword match)"))
                elif hit < 0.2:
                    score -= 20
                    notes.append(("-", "text is barely related to your query"))

        mine = _stems(text)
        agree = disagree = 0
        for o in others:
            o_host = (urllib.parse.urlparse(o["url"]).hostname or "").lower()
            if o_host == host:
                continue
            theirs = _stems(o["text"])
            if mine and theirs:
                overlap = len(mine & theirs) / max(1, min(len(mine), len(theirs)))
                if overlap >= 0.2:
                    agree += 1
                else:
                    disagree += 1
        if agree:
            score += 15
            notes.append(("+", f"corroborated by another source ({agree})"))
        elif disagree:
            score -= 5
            notes.append(("-", "other sources say something different"))
        else:
            notes.append(("-", "single source — nothing to cross-check against"))

        score = max(0, min(100, score))
        if danger:
            score, verdict = 0, "DANGEROUS"
        elif score >= 70:
            verdict = "reliable"
        elif score >= 45:
            verdict = "questionable"
        else:
            verdict = "unreliable"
        return {"score": score, "verdict": verdict, "notes": notes, "danger": danger}

    @staticmethod
    def print_report(cand, report):
        mark = {"reliable": "[OK]", "questionable": "[?]", "unreliable": "[-]", "DANGEROUS": "[!]"}[report["verdict"]]
        print(f"  Verification: {mark} {report['verdict']} ({report['score']}/100) — {cand['source']}: {cand['url']}")
        for sign, note in report["notes"]:
            print(f"      {sign} {note}")
        print("      (this is a heuristic, not a guarantee of truth)")


# ───────────────────────────── files and code ─────────────────────────────

class CodeAndFileAgent:
    MAX_READ = 200_000

    CODE_TEMPLATES = {
        "calculator": (
            "calc.py",
            'try:\n'
            '    a = float(input("First number: "))\n'
            '    op = input("Operation (+, -, *, /): ")\n'
            '    b = float(input("Second number: "))\n'
            'except ValueError:\n'
            '    raise SystemExit("Please enter a valid number")\n'
            'if op == "+": print("Result:", a + b)\n'
            'elif op == "-": print("Result:", a - b)\n'
            'elif op == "*": print("Result:", a * b)\n'
            'elif op == "/": print("Result:", a / b if b != 0 else "Division by zero")\n'
            'else: print("Unknown operation")\n'
        ),
        "game": (
            "guess_game.py",
            'import random\n'
            'secret = random.randint(1, 100)\n'
            'print("Dream Blob picked a number between 1 and 100!")\n'
            'while True:\n'
            '    try:\n'
            '        guess = int(input("Your guess: "))\n'
            '    except ValueError:\n'
            '        print("Enter an integer")\n'
            '        continue\n'
            '    if guess < secret: print("Higher!")\n'
            '    elif guess > secret: print("Lower!")\n'
            '    else:\n'
            '        print("Bloop! You guessed it!")\n'
            '        break\n'
        ),
        "website": (
            "index.html",
            '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="UTF-8"><title>Dream Blob Site</title></head>\n'
            '<body style="background:#111;color:#7ef9ff;font-family:sans-serif;text-align:center;padding:50px;">\n'
            '<h1>(◕‿◕) Created by Dream Blob!</h1>\n<p>Powered by 100% pure Python with zero external libraries.</p>\n'
            '</body>\n</html>\n'
        ),
        "parser": (
            "parser.py",
            'import re\n'
            'import urllib.request\n'
            'url = input("Enter website URL (https://...): ").strip()\n'
            'if not url.startswith(("http://", "https://")):\n'
            '    raise SystemExit("URL must start with http:// or https://")\n'
            'html = urllib.request.urlopen(url, timeout=10).read().decode("utf-8", errors="ignore")\n'
            'links = re.findall(r\'href="(http[^"]+)"\', html)\n'
            'print(f"Links found: {len(links)}")\n'
            'for l in links[:10]: print(l)\n'
        ),
    }

    def __init__(self, settings):
        self.settings = settings

    def resolve_path(self, name):
        """Returns (path, error, inside_sandbox)."""
        name = name.strip().strip("\"'")
        if not name or "\x00" in name:
            return None, "empty or invalid filename", True
        if self.settings.get("sandbox_files"):
            os.makedirs(WORKDIR, exist_ok=True)
            path = os.path.realpath(os.path.join(WORKDIR, name))
            if os.path.commonpath([path, os.path.realpath(WORKDIR)]) != os.path.realpath(WORKDIR):
                return None, "path escapes dream_workspace (/set sandbox_files off if intentional)", True
            return path, None, True
        return os.path.abspath(name), None, False

    def write_file(self, path, content):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def read_file(self, path):
        if not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(self.MAX_READ)

    def auto_program(self, prompt_text):
        """Returns (filename, code). Does NOT write the file — caller decides after permission."""
        low = prompt_text.lower()
        for key, (fname, code) in self.CODE_TEMPLATES.items():
            if key in low:
                return fname, code
        safe_task = sanitize_text(prompt_text, 300)
        code = (
            f"# Generated by Dream Blob. Starter template for request:\n"
            f"# {safe_task}\n"
            f"TASK = {safe_task!r}\n\n"
            f"def main():\n"
            f'    print("(◕‿◕) Running task:", TASK)\n\n'
            f'if __name__ == "__main__":\n'
            f"    main()\n"
        )
        return "dream_script.py", code


# ───────────────────────────── neural network ─────────────────────────────

class DreamBlobBrain:
    """Tiny pure-math neural network: matches memory entries by query words."""

    def __init__(self, settings, data_file=MEMORY_FILE):
        self.settings = settings
        self.data_file = data_file
        self.hidden_size = 18
        self.ensure_data()
        self.train()

    def ensure_data(self):
        if os.path.exists(self.data_file):
            return
        base = [
            {"q": "hello hi hey how are you", "thought": "bloop happily in response",
             "a": "Bloop-hello! (◕‿◕) I'm Dream Blob! I live in your terminal on 100% pure Python without a single external library."},
            {"q": "who are you", "thought": "introduce myself as a jelly AI",
             "a": "I'm Dream Blob — your pocket jelly AI agent! I have my own neural network, a headless browser, terminal access, and little paws for writing code. Everything important happens only with your permission."},
            {"q": "what can you do", "thought": "show off abilities",
             "a": "Bloop! I can search and verify web info, open your browser, write code and files, and run terminal commands — always explaining what I do and asking permission first. Settings: /settings"},
        ]
        atomic_write_json(self.data_file, base)

    def _load(self):
        try:
            with open(self.data_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                raise ValueError
            return [d for d in data if isinstance(d, dict) and "q" in d and "a" in d]
        except (OSError, ValueError):
            return []

    def train(self):
        self.dataset = self._load()
        vocab_set = set()
        for item in self.dataset:
            vocab_set.update(tokenize(item["q"]))
        self.vocab = sorted(vocab_set)
        self.w2i = {w: i for i, w in enumerate(self.vocab)}

        n = len(self.dataset)
        in_sz = max(1, len(self.vocab))
        hs = self.hidden_size
        rng = random.Random(42)
        self.w_in = [[rng.uniform(-0.5, 0.5) for _ in range(hs)] for _ in range(in_sz)]
        self.b_hid = [0.0] * hs
        self.w_out = [[rng.uniform(-0.5, 0.5) for _ in range(n)] for _ in range(hs)]
        self.b_out = [0.0] * n
        if n == 0:
            return

        active = [sorted({self.w2i[w] for w in tokenize(it["q"])}) for it in self.dataset]
        epochs = int(max(40, min(600, 20_000_000 / (54 * n * n))))
        lr = 0.35
        for _ in range(epochs):
            for idx in range(n):
                act = active[idx]
                hid = [sigmoid(sum(self.w_in[i][h] for i in act) + self.b_hid[h]) for h in range(hs)]
                out = [sigmoid(sum(hid[h] * self.w_out[h][o] for h in range(hs)) + self.b_out[o])
                       for o in range(n)]
                d_out = [((1.0 if o == idx else 0.0) - out[o]) * out[o] * (1.0 - out[o]) for o in range(n)]
                d_hid = [sum(d_out[o] * self.w_out[h][o] for o in range(n)) * hid[h] * (1.0 - hid[h])
                         for h in range(hs)]
                for h in range(hs):
                    for o in range(n):
                        self.w_out[h][o] += lr * hid[h] * d_out[o]
                    self.b_hid[h] += lr * d_hid[h]
                    for i in act:
                        self.w_in[i][h] += lr * d_hid[h]
                for o in range(n):
                    self.b_out[o] += lr * d_out[o]

    def learn(self, question, thought, answer, source="manual", verified=False):
        question = sanitize_text(question, 300)
        answer = sanitize_text(answer, 2000)
        if not question or not answer:
            return False
        key = " ".join(tokenize(question))
        data = [d for d in self._load() if " ".join(tokenize(d["q"])) != key]
        data.append({"q": question, "thought": sanitize_text(thought, 200), "a": answer,
                     "source": sanitize_text(source, 300), "verified": bool(verified)})
        limit = self.settings.get("max_memory_items")
        while len(data) > limit:
            idx = next((i for i, d in enumerate(data) if str(d.get("source", "")).startswith("web")), 0)
            del data[idx]
        atomic_write_json(self.data_file, data)
        self.train()
        return True

    def ask(self, text):
        """Returns (entry | None, confidence, method)."""
        q_words = set(tokenize(text))
        known = [w for w in q_words if w in self.w2i]
        if not known or not self.dataset:
            return None, 0.0, "none"
        n, hs = len(self.dataset), self.hidden_size
        act = [self.w2i[w] for w in known]
        hid = [sigmoid(sum(self.w_in[i][h] for i in act) + self.b_hid[h]) for h in range(hs)]
        raw = [sigmoid(sum(hid[h] * self.w_out[h][o] for h in range(hs)) + self.b_out[o]) for o in range(n)]
        best = max(range(n), key=lambda i: raw[i])
        if raw[best] > 0.65:
            return self.dataset[best], raw[best], "neural net"
        best_ov, ov_idx = 0.0, None
        for idx, item in enumerate(self.dataset):
            qs = set(tokenize(item["q"]))
            ov = len(q_words & qs) / max(1, len(q_words | qs))
            if ov > best_ov:
                best_ov, ov_idx = ov, idx
        if ov_idx is not None and best_ov >= 0.6:
            return self.dataset[ov_idx], best_ov, "word overlap"
        return None, max(raw[best], best_ov), "none"


# ───────────────────────────── terminal ─────────────────────────────

def detect_terminal():
    os_name = platform.system()
    if os_name == "Windows":
        if shutil.which("pwsh"):
            return "PowerShell 7", ["pwsh", "-Command"]
        if shutil.which("powershell"):
            return "Windows PowerShell", ["powershell", "-Command"]
        return "CMD (cmd.exe)", ["cmd", "/c"]
    for sh in ["zsh", "bash", "sh"]:
        if shutil.which(sh):
            return f"{sh.upper()} ({sh})", [sh, "-c"]
    return "System Shell", None


COMMAND_INFO = {
    "ls": "lists files", "dir": "lists files", "pwd": "prints current directory",
    "cd": "changes directory", "echo": "prints text", "cat": "displays file contents",
    "type": "displays file contents", "python": "runs Python", "python3": "runs Python",
    "pip": "installs/removes Python packages", "git": "interacts with a git repository",
    "ping": "checks host reachability", "ipconfig": "shows network settings", "ifconfig": "shows network settings",
    "whoami": "prints current username", "date": "displays current date/time", "mkdir": "creates a directory",
    "touch": "creates an empty file", "cp": "copies files", "copy": "copies files",
    "mv": "moves/renames files", "move": "moves/renames files",
    "rm": "DELETES files", "del": "DELETES files", "rmdir": "DELETES a directory",
    "curl": "fetches data from a URL", "wget": "downloads a file from the web",
    "uname": "shows system info", "systeminfo": "shows system info",
    "df": "shows free disk space", "ps": "lists running processes", "tasklist": "lists running processes",
}
DANGEROUS_RE = re.compile(
    r"(\brm\b[^;&|]*\s-\w*[rRfF]|\bdel\b\s+/|\brmdir\b\s+/s|\bformat\b|\bmkfs|\bdd\s+if=|\bshutdown\b|\breboot\b"
    r"|:\(\)\s*\{|\bchmod\s+-R|\bchown\s+-R|\bsudo\b|\breg\s+delete|\bdiskpart\b|Remove-Item[^;&|]*-Recurse"
    r"|\b(curl|wget)\b[^|]*\|\s*(sh|bash|zsh)\b|>\s*/dev/sd)", re.I)


def explain_command(cmd):
    """Returns (explanation_lines, is_dangerous)."""
    lines = []
    for seg in re.split(r"\s*(?:&&|\|\||;|\|)\s*", cmd.strip()):
        words = seg.split()
        if not words:
            continue
        first = words[0].lower()
        lines.append(f"'{words[0]}' — {COMMAND_INFO.get(first, 'unrecognized command/program: review carefully')}")
    if re.search(r"(?<![<>=-])>{1,2}(?![>=])", cmd):
        lines.append("redirection '>' will overwrite or create a file")
    if re.search(r"\|\||&&|;|\|", cmd):
        lines.append("compound command: multiple actions will run sequentially")
    return lines, bool(DANGEROUS_RE.search(cmd))


def run_terminal(shell_cmd, os_name, command, cwd=None):
    if not shell_cmd:
        return "Bloop! Terminal not found."
    try:
        enc = "cp866" if (os_name == "Windows" and "cmd" in shell_cmd[0]) else "utf-8"
        res = subprocess.run(shell_cmd + [command], capture_output=True, text=True,
                             encoding=enc, errors="replace", timeout=15, cwd=cwd)
        return (res.stdout.strip() or res.stderr.strip()) or "[Bloop! Executed with no output]"
    except subprocess.TimeoutExpired:
        return "Terminal error: command timed out after 15 seconds and was stopped."
    except Exception as e:
        return f"Terminal error: {e}"


# ───────────────────────────── agent actions ─────────────────────────────

class Ctx:
    def __init__(self):
        self.settings = Settings()
        self.os_name = platform.system()
        self.shell_name, self.shell_cmd = detect_terminal()
        self.browser = PurePythonBrowser(self.settings)
        self.verifier = WebVerifier(self.settings)
        self.coder = CodeAndFileAgent(self.settings)
        self.brain = DreamBlobBrain(self.settings)


def maybe_save_to_memory(ctx, question, cand, report):
    s = ctx.settings
    mode = s.get("save_web_mode")
    if mode == "never" or report["danger"]:
        return
    text = cand["text"][:s.get("max_page_chars")]
    source = f"web: {cand['url']}"
    if mode == "auto":
        if report["score"] >= 70:
            ctx.brain.learn(question, f"found online ({cand['source']})", text, source, True)
            print("  (◕‿◕) Saved to memory (auto-save: score >= 70).\n")
        else:
            print("  (•_•) Not saved: score below 70 (auto mode).\n")
        return
    if ask_permission(
            s, "save findings to memory",
            "to answer immediately next time without internet access",
            details=[f"Source: {cand['url']}",
                     f"Verification score: {report['score']}/100 ({report['verdict']})",
                     "Saved in dream_blob_memory.json as plain text — never executed as code"],
            risk="low; if the source is wrong, I may repeat it (fix via /learn)",
            force=True):
        ctx.brain.learn(question, f"found online ({cand['source']})", text, source,
                        report["score"] >= 70)
        print("  (◕‿◕) ✔ Saved.\n")


def web_research(ctx, query):
    s = ctx.settings
    if not s.get("allow_web"):
        print("(•_•) Internet access is disabled (enable with: /set allow_web on).\n")
        return
    if not ask_permission(
            s, "search the internet for an answer",
            "I don't have a confident answer in memory",
            details=[f"Will send query '{query}' to DuckDuckGo and Wikipedia",
                     "Those services will see your search query and IP address",
                     "Page scripts are not executed and no files are downloaded"],
            risk="low"):
        return
    cands, errors = ctx.browser.search_internet(query)
    for e in errors:
        print(f"  (•_•) Source unavailable — {e}")
    if not cands:
        print("(•_•) Dream Blob: Bloop... Found nothing. Try rephrasing or teach me: /learn question = answer\n")
        return

    if s.get("verify_web"):
        scored = [(c, ctx.verifier.assess(c, query, [o for o in cands if o is not c])) for c in cands]
        for c, r in scored:
            if r["danger"]:
                ctx.verifier.print_report(c, r)
        safe = [(c, r) for c, r in scored if not r["danger"]]
        if not safe:
            print("(•_•) Dream Blob: All found sources look dangerous — discarding everything.\n")
            return
        cand, report = max(safe, key=lambda cr: cr[1]["score"])
        ctx.verifier.print_report(cand, report)
        if report["score"] < 30:
            print("(•_•) Dream Blob: Only unreliable results found. Won't show as fact. "
                  "You can open a browser search instead: /search " + query + "\n")
            return
    else:
        cand = cands[0]
        report = {"score": 0, "verdict": "unverified", "notes": [], "danger": False}
        print("  (•_•) Verification is disabled (/set verify_web on) — data is unverified!")

    print(f"(◕‿◕) Dream Blob (from web — {cand['source']}, {cand['url']}):\n{cand['text']}\n")
    if report["verdict"] == "unverified":
        maybe_save_unverified(ctx, query, cand)
    else:
        maybe_save_to_memory(ctx, query, cand, report)


def maybe_save_unverified(ctx, question, cand):
    if ctx.settings.get("save_web_mode") == "never":
        return
    if ask_permission(ctx.settings, "save UNVERIFIED data to memory",
                      "verification is turned off",
                      details=[f"Source: {cand['url']}"],
                      risk="medium: data was not verified", force=True):
        ctx.brain.learn(question, f"found online ({cand['source']})",
                        cand["text"][:ctx.settings.get("max_page_chars")], f"web: {cand['url']}", False)
        print("  (◕‿◕) Saved (unverified).\n")


def web_read(ctx, target):
    s = ctx.settings
    if not s.get("allow_web"):
        print("(•_•) Internet access is disabled (enable with: /set allow_web on).\n")
        return
    url = normalize_url(target)
    ok, problems, warnings = check_url_safety(url)
    host = urllib.parse.urlparse(url).hostname or "?"
    if not ok:
        print("  (•_•) URL failed safety check, aborting:")
        for p in problems:
            print(f"      ! {p}")
        print()
        return
    if not ask_permission(
            s, f"read webpage {host}",
            "you provided a link / asked to inspect a site",
            details=[f"URL: {url}", "Will fetch plain text only (up to ~1.5 MB), no scripts executed",
                     "The website will see your IP address"] + [f"Warning: {w}" for w in warnings],
            risk="low; redirects to local addresses are blocked"):
        return
    page = ctx.browser.read_page(url)
    if not page["ok"]:
        print(f"(•_•) Dream Blob: {page['error']}\n")
        return
    cand = {"source": "webpage", "url": page["url"], "title": page["title"], "text": page["text"]}
    report = ctx.verifier.assess(cand) if s.get("verify_web") else \
        {"score": 0, "verdict": "unverified", "notes": [], "danger": False}
    if s.get("verify_web"):
        ctx.verifier.print_report(cand, report)
    if report["danger"]:
        print("(•_•) Dream Blob: Suspicious content detected on page — discarding.\n")
        return
    excerpt = cand["text"][:s.get("max_page_chars")]
    print(f"(◕‿◕) Dream Blob: Read '{page['title']}':\n{excerpt}\n")
    if report["verdict"] == "unverified":
        maybe_save_unverified(ctx, page["title"], {**cand, "text": excerpt})
    else:
        maybe_save_to_memory(ctx, page["title"], {**cand, "text": excerpt}, report)


def open_real_browser(ctx, arg, as_search=False):
    s = ctx.settings
    if not s.get("allow_browser_open"):
        print("(•_•) Browser launching is disabled (enable with: /set allow_browser_open on).\n")
        return
    arg = arg.strip()
    if as_search or not re.search(r"^(https?://|www\.)|^\S+\.\S{2,}(/\S*)?$", arg):
        url = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(arg)
        what = f"search '{arg}' on DuckDuckGo"
    else:
        url = normalize_url(arg)
        what = f"page {url}"
    ok, problems, warnings = check_url_safety(url, allow_private=True)
    if not ok:
        print("  (•_•) Cannot open:", "; ".join(problems), "\n")
        return
    if ask_permission(s, f"open {what} in your browser",
                      "you asked to open this in your real browser",
                      details=[f"URL: {url}", "I only pass the link to your default browser; "
                               "I cannot see what happens on the page"] + [f"Warning: {w}" for w in warnings],
                      risk="depends on the website — handled by your browser"):
        if PurePythonBrowser.open_in_real_browser(url):
            print("(◕‿◕) Opened in browser.\n")
        else:
            print("(•_•) Could not launch browser on this system. URL:", url, "\n")


def do_run(ctx, cmd):
    s = ctx.settings
    if not s.get("allow_terminal"):
        print("(•_•) Terminal is disabled (enable with: /set allow_terminal on).\n")
        return
    lines, dangerous = explain_command(cmd)
    if dangerous and not s.get("allow_dangerous_commands"):
        print("  (•_•) Command looks dangerous (deletion/formatting/sudo/shutdown...). Blocked.")
        print("        If you are sure you know what you're doing: /set allow_dangerous_commands on\n")
        return
    if not ask_permission(
            s, f"run command in {ctx.shell_name}", "you entered /run",
            details=[f"Command: {cmd}"] + lines + ["Timeout limit — 15 seconds",
                                            f"Working directory: {WORKDIR if s.get('sandbox_files') else os.getcwd()}"],
            risk="HIGH: command runs with your user privileges" if dangerous
            else "medium: command runs with your user privileges",
            force=dangerous):
        return
    cwd = None
    if s.get("sandbox_files"):
        os.makedirs(WORKDIR, exist_ok=True)
        cwd = WORKDIR
    print(f"\n(⌐■_■) [{ctx.shell_name}]:")
    print(run_terminal(ctx.shell_cmd, ctx.os_name, cmd, cwd) + "\n")


def do_write(ctx, name, content):
    s = ctx.settings
    if not s.get("allow_file_write"):
        print("(•_•) File writing is disabled (enable with: /set allow_file_write on).\n")
        return False
    path, err, _ = ctx.coder.resolve_path(name)
    if err:
        print(f"(•_•) {err}\n")
        return False
    exists = os.path.exists(path)
    if not ask_permission(
            s, f"{'overwrite' if exists else 'create'} file {os.path.basename(path)}",
            "you asked to save text/code",
            details=[f"Path: {path}", f"Size: {len(content.encode('utf-8'))} bytes"]
            + (["File already exists — previous contents will be lost"] if exists else []),
            risk="medium: overwriting is irreversible" if exists else "low",
            force=exists):
        return False
    ctx.coder.write_file(path, content)
    print(f"(◕‿◕) ✔ Bloop! File saved: {path}\n")
    return True


def do_read(ctx, name):
    s = ctx.settings
    if not s.get("allow_file_read"):
        print("(•_•) File reading is disabled (enable with: /set allow_file_read on).\n")
        return
    path, err, inside = ctx.coder.resolve_path(name)
    if err:
        print(f"(•_•) {err}\n")
        return
    if not inside and not ask_permission(
            s, f"read file {path}", "you asked to view a file outside the sandbox",
            details=[f"Path: {path}", "Contents will only be displayed on screen"], risk="low"):
        return
    content = ctx.coder.read_file(path)
    if content is None:
        print(f"(•_•) File '{name}' not found (looked in: {path}).\n")
        return
    print(f"\n--- (⊙_⊙) Reading {path} ---\n{content}\n---------------------------\n")


def do_code(ctx, text):
    fname, code = ctx.coder.auto_program(text)
    print(f"  (⌐■_■) [Coder Mode] Prepared code for {fname}:")
    print("-" * 50)
    print(code.strip())
    print("-" * 50)
    if do_write(ctx, fname, code):
        print(f"  Run it with: /run python {fname}  (from dream_workspace)\n")


def print_help():
    print("Dream Blob Commands:")
    print("  Any question            - answer from memory or (with permission) web search & verification")
    print("  <url>                   - read and verify a webpage")
    print("  /web <url>              - same, explicitly")
    print("  /search <query>         - open web search in YOUR real browser")
    print("  /open <url>             - open webpage in YOUR real browser")
    print("  Write code <task>       - generates starter code and offers to save the file")
    print("  /write file.txt = text  - create a file (inside dream_workspace)")
    print("  /read file.py           - read a file")
    print("  /run <command>          - run a terminal command (explained & confirmed first)")
    print("  /learn question = answer - train memory manually")
    print("  /settings, /set key val - view or change permissions and settings")
    print("  /help, /exit")
    print()


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ctx = Ctx()
    s = ctx.settings

    print("=" * 68)
    print(r"""       .---.
      /     \      DREAM BLOB AI v2 (Pure Python, 0 dependencies)
     | (◕‿◕) |     "Bloop! I learn, code, and surf the web — only with your permission!"
      \_____/""")
    print("-" * 68)
    print(f"  OS: {ctx.os_name} {platform.release()} | Terminal: {ctx.shell_name}")
    print(f"  Confirmations: {'ON' if s.get('confirm_actions') else 'off'} | "
          f"Web verify: {'ON' if s.get('verify_web') else 'off'} | /settings — configure")
    print("=" * 68)
    print_help()

    while True:
        try:
            user_input = input("(◕‿◕) ❯ ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not user_input:
            continue
        low = user_input.lower()

        if low in ("/exit", "exit", "quit"):
            break
        if low in ("/help", "help"):
            print_help()
            continue
        if low == "/settings":
            s.show()
            continue
        if low.startswith("/set "):
            parts = user_input[5:].strip().split(None, 1)
            if len(parts) == 2:
                ok, msg = s.set_from_text(parts[0], parts[1])
                print(("(◕‿◕) ✔ " if ok else "(•_•) ") + msg + "\n")
            else:
                print("(•_•) Usage: /set name value (list: /settings)\n")
            continue
        if low.startswith("/run "):
            do_run(ctx, user_input[5:].strip())
            continue
        if low.startswith("/write "):
            raw = user_input[7:]
            if "=" in raw:
                name, content = raw.split("=", 1)
                do_write(ctx, name.strip(), content.strip())
            else:
                print("(•_•) Usage: /write filename.txt = file contents\n")
            continue
        if low.startswith("/read "):
            do_read(ctx, user_input[6:])
            continue
        if low.startswith("/open "):
            open_real_browser(ctx, user_input[6:])
            continue
        if low.startswith("/search "):
            open_real_browser(ctx, user_input[8:], as_search=True)
            continue
        if low.startswith("/web "):
            web_read(ctx, user_input[5:].strip())
            continue
        if low.startswith("/learn "):
            raw = user_input[7:]
            if "=" in raw:
                q, a = raw.split("=", 1)
                if ctx.brain.learn(q.strip(), "manual training from owner", a.strip(), "manual", True):
                    print("(◕‿◕) ✔ Bloop! Learned and retrained neurons!\n")
                else:
                    print("(•_•) Question and answer must not be empty.\n")
            else:
                print("(•_•) Usage: /learn question = answer\n")
            continue

        if any(w in low for w in ["write code", "make a program", "create script", "write a game",
                                  "make a website", "make a calculator", "make a parser",
                                  "напиши код", "сделай программу", "создай скрипт"]):
            do_code(ctx, user_input)
            continue

        url_match = re.search(r"(?:https?://|www\.)[^\s]+", user_input)
        if url_match:
            web_read(ctx, url_match.group(0))
            continue

        item, conf, method = ctx.brain.ask(user_input)
        if item:
            src = item.get("source")
            extra = f" | Source: {src}" if src else ""
            print(f"  [Memory | Method: {method} | Thought: {item.get('thought', '')} | Confidence: {conf:.0%}{extra}]")
            print(f"(◕‿◕) Dream Blob: {item['a']}\n")
        else:
            print("  (⊙_⊙) [No confident answer in memory]")
            web_research(ctx, user_input)

    print("\n(－_－) zzZ Dream Blob fell asleep. See you later!")


if __name__ == "__main__":
    main()
