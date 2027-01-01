import ast
import base64
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request
import webbrowser
import zipfile
import zlib
from pathlib import Path

import webview

PORT = 48231
MOBILE_PORT = 48232
TOKEN_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
MAX_BODY = 30 * 1024 * 1024
RPC_ALLOWED = (
    "get_state", "load_app", "save_app", "new_app", "run_app", "stop_app", "poll", "export_bexe",
    "parse_ai", "apply_ai", "ask_ai", "snapshot_app", "undo_app", "prepare_python",
    "add_file", "delete_file", "bexe_link", "receive_link", "import_incoming", "drop_incoming",
)
BEXE_URL = "https://mekeirish.github.io/BEXE/"
# Longueur maximale du projet transmis dans un lien (les navigateurs acceptent 2 Mo, les téléphones moins)
LINK_MAX_PC = 1500000
LINK_MAX_PHONE = 300000
UNPACK_MAX = 80 * 1024 * 1024
FILE_MAX = 20 * 1024 * 1024
# Écrits en deux morceaux : Bexe ne doit pas les prendre pour un vrai module de licence ou un collage abîmé
LIC_START = "#" + " ===== LICENCE"
LIC_END = "#" + " ===== FIN LICENCE ====="
BROKEN_PIPE = "\\" + "vert{" + "}"
HTML_PAGE = {{HTML_PAGE}}

PY_VERSION = "3.12.8"
PY_URL = "https://www.python.org/ftp/python/" + PY_VERSION + "/python-" + PY_VERSION + "-embed-amd64.zip"
PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
PLACEHOLDER = "{" + "{HTML_PAGE}" + "}"
FENCE = "`" * 3


def strip_block_marks(text):
    """Retire les marqueurs de blocs de Bcode (commentaires BLOC et FIN) d'un projet Python + HTML."""
    text = str(text)
    if "#BLOC:py:" not in text and "#BLOC:bexe:" not in text:
        return text
    kinds = (("/*#BLOC:", "*/"), ("/*#FIN:", "*/"), ("<!--#BLOC:", "-->"), ("<!--#FIN:", "-->"))
    lines = []
    for line in text.split("\n"):
        current = line
        changed = False
        for opener, closer in kinds:
            at = current.find(opener)
            while at >= 0:
                end = current.find(closer, at + len(opener))
                if end < 0:
                    break
                name = current[at + len(opener):end]
                if not name or any(char in name for char in " \t\r*<>"):
                    break
                current = current[:at] + current[end + len(closer):]
                changed = True
                at = current.find(opener)
        if changed and not current.strip():
            continue
        lines.append(current)
    return "\n".join(lines)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

RUNNER_CODE = (
    "import os\n"
    "import runpy\n"
    "import sys\n"
    "sys.path.insert(0, os.getcwd())\n"
    "here = os.path.dirname(os.path.abspath(__file__))\n"
    "with open(os.path.join(here, 'page.html'), encoding='utf-8') as handle:\n"
    "    page = handle.read()\n"
    "runpy.run_path(sys.argv[1], init_globals={'HTML_PAGE': page}, run_name='__main__')\n"
)

PIP_NAMES = {
    "webview": "pywebview", "flask": "flask", "requests": "requests", "serial": "pyserial", "PIL": "pillow",
    "cv2": "opencv-python", "numpy": "numpy", "pandas": "pandas", "openpyxl": "openpyxl", "docx": "python-docx",
    "pptx": "python-pptx", "fitz": "PyMuPDF", "pypdf": "pypdf", "reportlab": "reportlab", "bs4": "beautifulsoup4",
    "yaml": "pyyaml", "psutil": "psutil", "pyautogui": "pyautogui", "pyperclip": "pyperclip",
    "win32api": "pywin32", "win32com": "pywin32", "win32print": "pywin32", "dotenv": "python-dotenv",
    "matplotlib": "matplotlib", "scipy": "scipy", "sklearn": "scikit-learn", "lxml": "lxml", "tqdm": "tqdm",
    "pygame": "pygame", "pynput": "pynput", "keyboard": "keyboard", "mutagen": "mutagen", "send2trash": "send2trash",
    "xlrd": "xlrd", "xlsxwriter": "xlsxwriter", "markdown": "markdown", "jinja2": "jinja2", "cryptography": "cryptography",
    "flask_socketio": "flask-socketio", "simple_websocket": "simple-websocket", "flask_cors": "flask-cors",
    "mss": "mss", "uiautomation": "uiautomation", "qrcode": "qrcode[pil]", "pystray": "pystray",
    "zeroconf": "zeroconf", "comtypes": "comtypes",
}
# Paquets à ajouter avec certaines bibliothèques
PIP_WITH = {"flask_socketio": ["simple-websocket"]}
HISTORY_KEEP = 30
HISTORY_GAP = 120
APP_FILES = ("app.py", "page.html", "requirements.txt", "config.json")

DEFAULT_PY = '''import http.server
import socketserver
import threading

import webview

PORT = 48555
HTML_PAGE = ''' + PLACEHOLDER + '''


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        content = HTML_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    server = Server(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    webview.create_window("Mon application", "http://127.0.0.1:" + str(PORT) + "/", width=900, height=640)
    webview.start(private_mode=False)
    server.shutdown()


if __name__ == "__main__":
    main()
'''

DEFAULT_HTML = '''<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>Mon application</title>
<style>
body { font-family: sans-serif; background: #121212; color: #eee; text-align: center; padding-top: 80px; }
</style>
</head>
<body>
<h1>Application prête</h1>
<p>Modifie le code dans Bexe Studio, enregistre, puis clique sur Lancer.</p>
</body>
</html>
'''

DEFAULT_REQS = "pywebview"


def ok(data=None):
    return {"ok": True, "data": data}


def fail(exc):
    if isinstance(exc, ValueError):
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}


def repair_paste(text):
    """Rétablit les barres verticales abîmées par un copier-coller."""
    return str(text).replace(BROKEN_PIPE, chr(124))


def licence_span(py):
    """Début et fin du module de licence ajouté par Bexe, ou None."""
    start = py.find(LIC_START)
    end = py.find(LIC_END)
    if start < 0 or end < start:
        return None
    return start, end + len(LIC_END)


def clean_filename(name):
    """Même règle que Bexe : sans accents ni espaces."""
    text = unicodedata.normalize("NFD", os.path.basename(str(name).replace("\\", "/")))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^A-Za-z0-9._-]", "_", text)
    if not text.strip("."):
        raise ValueError("Nom de fichier invalide.")
    return text


def pack_link(data):
    raw = zlib.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"), 9)
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def unpack_link(text):
    try:
        text = str(text).strip()
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        engine = zlib.decompressobj()
        body = engine.decompress(raw, UNPACK_MAX)
        if engine.unconsumed_tail:
            raise ValueError("trop gros")
        data = json.loads(body.decode("utf-8"))
    except Exception:
        raise ValueError("Projet reçu illisible : recommence depuis Bexe.")
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        raise ValueError("Projet reçu incomplet : recommence depuis Bexe.")
    return data


def marker(key):
    return "=" * 3 + " BEXE:" + key + " " + "=" * 3


PAGE_HEAD = (
    '<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
    '<title>Bexe Studio</title><style>body{font-family:"Segoe UI",system-ui,sans-serif;background:#0d0f13;color:#e6e9f0;'
    'display:grid;place-items:center;min-height:90vh;margin:0;padding:16px;text-align:center;font-size:17px}</style></head><body>'
)
SEND_PAGE = PAGE_HEAD + '<p>Ouverture de Bexe...</p><script>location.replace(__URL__);</script></body></html>'
RECEIVE_PAGE = PAGE_HEAD + '''<p id="text">Envoi vers Bexe Studio...</p><script>
const text = document.getElementById("text");
const data = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
fetch("/recevoir", { method: "POST", body: data })
  .then((res) => res.json())
  .then((res) => {
    text.textContent = res.ok
      ? "Projet " + res.data.name + " reçu. Retourne dans la fenêtre Bexe Studio pour confirmer, puis ferme cet onglet."
      : res.error;
  })
  .catch(() => { text.textContent = "Envoi impossible : recommence depuis Bexe."; });
</script></body></html>'''


class QuietHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _page(self, code, text, ctype="text/html") -> None:
        content = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(content)

    def _local_host(self) -> bool:
        return self.headers.get("Host", "") == "127.0.0.1:" + str(self.server.server_address[1])

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._page(200, HTML_PAGE)
        elif path == "/recevoir" and self._local_host():
            self._page(200, RECEIVE_PAGE)
        elif path.startswith("/envoi/") and self._local_host():
            url = self.server.api._take_outgoing(path[len("/envoi/"):])
            if url:
                self._page(200, SEND_PAGE.replace("__URL__", json.dumps(url)))
            else:
                self._page(404, "Lien déjà utilisé : recommence depuis Bexe Studio.", "text/plain")
        else:
            self._page(404, "Not found", "text/plain")

    def do_POST(self):
        """Projet envoyé par Bexe : accepté seulement depuis notre propre page, puis confirmé dans Studio."""
        try:
            origin = "http://127.0.0.1:" + str(self.server.server_address[1])
            if self.path != "/recevoir" or not self._local_host() or self.headers.get("Origin", "") != origin:
                self._page(403, json.dumps(fail(ValueError("Refusé."))), "application/json")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                raise ValueError("Projet trop gros.")
            result = self.server.api.receive_link(self.rfile.read(length).decode("utf-8"), True)
            self._page(200, json.dumps(result, ensure_ascii=False), "application/json")
        except Exception as exc:
            self._page(500, json.dumps(fail(exc), ensure_ascii=False), "application/json")


class ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    api = None


class MobileServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    api = None


class MobileHandler(http.server.BaseHTTPRequestHandler):
    """Serveur du mode mobile : la même interface, servie au téléphone, et un canal /rpc protégé par un code."""

    def log_message(self, format, *args):
        pass

    def _client_ip(self) -> str:
        return self.client_address[0]

    def _private_client(self) -> bool:
        try:
            address = ipaddress.ip_address(self._client_ip().replace("::ffff:", ""))
        except ValueError:
            return False
        return address.is_private or address.is_loopback or address.is_link_local

    def _send(self, code, body, ctype) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code, payload) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self._private_client():
            self._send(403, b"Reseau refuse", "text/plain; charset=utf-8")
            return
        path = self.path.split("?")[0].split("#")[0]
        if path in ("/", "/index.html"):
            self._send(200, self.server.api._remote_page().encode("utf-8"), "text/html; charset=utf-8")
        else:
            self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        api = self.server.api
        try:
            if not self._private_client():
                self._send_json(403, {"ok": False, "error": "Réseau refusé."})
                return
            if self.path.split("?")[0] != "/rpc":
                self._send_json(404, {"ok": False, "error": "Introuvable."})
                return
            state = api._mobile_auth(self._client_ip(), self.headers.get("X-Bexe-Token", ""))
            if state != "ok":
                message = "Trop d'essais : attends une minute." if state == "locked" else "Code refusé."
                self._send_json(403, {"ok": False, "error": message, "auth": False})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                self._send_json(413, {"ok": False, "error": "Envoi trop gros."})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            result = api._rpc(payload.get("name"), payload.get("args"))
            self._send_json(200, result)
        except Exception as exc:
            self._send_json(500, fail(exc))


class Api:
    def __init__(self):
        self._window = None
        self._lock = threading.Lock()
        self._data = self._init_data_dir()
        self._apps = self._data / "apps"
        self._apps.mkdir(parents=True, exist_ok=True)
        self._pydir = self._data / "python"
        self._settings_file = self._data / "settings.json"
        self._settings = self._load_settings()
        self._log = []
        self._epoch = 0
        self._proc = None
        self._running = False
        self._env_busy = False
        self._version = 0
        self._version_app = ""
        self._mobile = None
        self._fails = {}
        self._clients = {}
        self._outgoing = {}
        self._incoming = {}
        self._incoming_pc = ""

    def set_window(self, window):
        self._window = window

    def _init_data_dir(self) -> Path:
        base = os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Roaming"
        target = root / "BexeStudio"
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _load_settings(self) -> dict:
        try:
            data = json.loads(self._settings_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _save_settings(self) -> None:
        self._settings_file.write_text(
            json.dumps(self._settings, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _python_exe(self) -> Path:
        return self._pydir / "python.exe"

    def _env_ready(self) -> bool:
        site = self._pydir / "Lib" / "site-packages"
        return self._python_exe().exists() and (site / "pip").exists() and (site / "webview").exists()

    def _app_dir(self, name) -> Path:
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("Nom invalide : lettres, chiffres, - ou _ (sans espaces).")
        return self._apps / name

    def _clean_config(self, cfg) -> dict:
        cfg = cfg if isinstance(cfg, dict) else {}
        return {
            "hidden": str(cfg.get("hidden", "")).strip(),
            "extra": str(cfg.get("extra", "")).strip(),
            "onefile": bool(cfg.get("onefile", True)),
            "windowed": bool(cfg.get("windowed", True)),
        }

    def _write_text(self, path: Path, text) -> None:
        path.write_text(str(text), encoding="utf-8", newline="\n")

    def _write_app(self, name, py, html, reqs, cfg) -> None:
        app = self._app_dir(name)
        app.mkdir(parents=True, exist_ok=True)
        cfg_text = json.dumps(self._clean_config(cfg), indent=2, ensure_ascii=False)
        new_texts = {"app.py": str(py), "page.html": str(html), "requirements.txt": str(reqs), "config.json": cfg_text}
        existed = (app / "app.py").exists()
        changed = (not existed) or any(self._read_text(app / key) != value for key, value in new_texts.items())
        if existed and changed:
            self._snapshot(name)
        self._write_text(app / "app.py", py)
        self._write_text(app / "page.html", html)
        self._write_text(app / "requirements.txt", reqs)
        self._write_text(app / "config.json", cfg_text)
        if changed:
            self._bump(name)

    def _bump(self, name) -> int:
        """Numéro de version partagé : l'interface du PC et celle du téléphone savent ainsi qu'un projet a changé."""
        with self._lock:
            self._version += 1
            self._version_app = str(name)
            return self._version

    def _snapshot(self, name, force=False) -> None:
        app = self._app_dir(name)
        if not (app / "app.py").exists():
            return
        hist = app / ".history"
        hist.mkdir(exist_ok=True)
        snaps = sorted([entry for entry in hist.iterdir() if entry.is_dir()], key=lambda entry: entry.name)
        if snaps:
            latest = snaps[-1]
            if all(self._read_text(latest / key) == self._read_text(app / key) for key in APP_FILES):
                return
            if not force and time.time() - latest.stat().st_mtime < HISTORY_GAP:
                return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = hist / stamp
        counter = 1
        while target.exists():
            counter += 1
            target = hist / (stamp + "-" + str(counter))
        target.mkdir()
        for key in APP_FILES:
            if (app / key).exists():
                shutil.copy2(app / key, target / key)
        snaps = sorted([entry for entry in hist.iterdir() if entry.is_dir()], key=lambda entry: entry.name)
        for old in snaps[:-HISTORY_KEEP]:
            shutil.rmtree(old, ignore_errors=True)

    def snapshot_app(self, name):
        try:
            self._snapshot(name, force=True)
            return ok(True)
        except Exception as exc:
            return fail(exc)

    def undo_app(self, name):
        try:
            app = self._app_dir(name)
            hist = app / ".history"
            snaps = []
            if hist.is_dir():
                snaps = sorted([entry for entry in hist.iterdir() if entry.is_dir()], key=lambda entry: entry.name)
            target = None
            for snap in reversed(snaps):
                if any(self._read_text(snap / key) != self._read_text(app / key) for key in APP_FILES):
                    target = snap
                    break
            if target is None:
                raise ValueError("Aucune version précédente.")
            self._snapshot(name, force=True)
            for key in APP_FILES:
                if (target / key).exists():
                    shutil.copy2(target / key, app / key)
            self._bump(name)
            return ok(self._read_app(name))
        except Exception as exc:
            return fail(exc)

    def _read_text(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except Exception:
            return ""

    def _read_app(self, name) -> dict:
        app = self._app_dir(name)
        if not app.is_dir():
            raise ValueError("Application introuvable : " + str(name))
        try:
            cfg = json.loads(self._read_text(app / "config.json"))
        except Exception:
            cfg = {}
        return {
            "py": self._read_text(app / "app.py"),
            "html": self._read_text(app / "page.html"),
            "reqs": self._read_text(app / "requirements.txt"),
            "config": self._clean_config(cfg),
            "version": self._version,
            "files": self._file_list(name),
        }

    def _app_names(self) -> list:
        names = []
        for entry in self._apps.iterdir():
            if entry.is_dir() and NAME_RE.match(entry.name):
                names.append(entry.name)
        return sorted(names, key=lambda n: n.lower())

    def _insert_after_imports(self, py, line) -> str:
        try:
            tree = ast.parse(py)
        except SyntaxError:
            return line + "\n" + py
        last = 0
        for index, node in enumerate(tree.body):
            is_doc = (
                index == 0
                and isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            )
            if is_doc or isinstance(node, (ast.Import, ast.ImportFrom)):
                last = node.end_lineno
            else:
                break
        lines = py.split("\n")
        lines.insert(last, "")
        lines.insert(last + 1, line)
        return "\n".join(lines)

    def _normalize(self, py, html):
        notes = []
        repaired = repair_paste(py)
        if repaired != py:
            py = repaired
            notes.append("barres verticales rétablies (collage abîmé)")
        cleaned = strip_block_marks(py)
        if cleaned != py:
            py = cleaned
            notes.append("marqueurs de blocs retirés du Python")
        for quote in ('"""', "'''", '"', "'"):
            wrapped = quote + PLACEHOLDER + quote
            if wrapped in py:
                py = py.replace(wrapped, PLACEHOLDER)
                notes.append("guillemets retirés autour de HTML_PAGE")
        if html.strip() and PLACEHOLDER not in py and re.search(r"^\s*HTML_PAGE\s*=", py, re.M) is None:
            py = self._insert_after_imports(py, "HTML_PAGE = " + PLACEHOLDER)
            notes.append("ligne HTML_PAGE = " + PLACEHOLDER + " ajoutée au Python")
        if PLACEHOLDER in py and not html.strip():
            notes.append("le Python attend du HTML mais la section HTML est vide")
        py = self._thread_servers(py, notes)
        return py, notes

    def _thread_servers(self, py, notes) -> str:
        """Un serveur local mono-thread se bloque sur les connexions
        préouvertes de WebView2 : la fenêtre reste grise. On passe en
        multi-thread."""
        if "ThreadingMixIn" in py or "ThreadingTCPServer" in py or "ThreadingHTTPServer" in py:
            return py
        tcp = re.compile(r"\b(?<!Threading)TCPServer\b")
        http_server = re.compile(r"\b(?<!Threading)HTTPServer\b")
        if tcp.search(py):
            py = tcp.sub("ThreadingTCPServer", py)
            notes.append("serveur local TCPServer remplacé par ThreadingTCPServer (évite la fenêtre grise)")
            has_import = re.search(r"^import socketserver\b", py, re.M) is not None
            if has_import and "daemon_threads" not in py:
                py = self._insert_after_imports(
                    py,
                    "socketserver.ThreadingTCPServer.daemon_threads = True\n"
                    "socketserver.ThreadingTCPServer.block_on_close = False",
                )
        if http_server.search(py):
            py = http_server.sub("ThreadingHTTPServer", py)
            notes.append("serveur local HTTPServer remplacé par ThreadingHTTPServer (évite la fenêtre grise)")
        return py

    def _detect_libs(self, code, reqs, app):
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return reqs, [], []
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules.add(node.module.split(".")[0])
        def base(text):
            return re.split(r"[<>=!~\[; ]", text.strip())[0].lower()

        present = set()
        for line in reqs.split("\n"):
            if base(line):
                present.add(base(line))
        added = []
        unknown = []
        for module in sorted(modules):
            if module in sys.stdlib_module_names:
                continue
            if (app / (module + ".py")).exists() or (app / module).is_dir():
                continue
            pip = PIP_NAMES.get(module)
            if pip:
                for package in [pip] + PIP_WITH.get(module, []):
                    if base(package) not in present:
                        present.add(base(package))
                        added.append(package)
            elif module.lower() not in present:
                unknown.append(module)
        new_reqs = reqs
        if added:
            new_reqs = (reqs.strip() + "\n" + "\n".join(added)).strip() + "\n"
        return new_reqs, added, unknown

    def _log_line(self, text) -> None:
        with self._lock:
            self._log.append(str(text))

    def _clear_log(self) -> None:
        with self._lock:
            self._log = []
            self._epoch += 1

    def _clean_env(self) -> dict:
        env = {}
        for key, value in os.environ.items():
            upper = key.upper()
            if upper in ("PYTHONHOME", "PYTHONPATH") or upper.startswith("_PYI") or upper.startswith("_MEI"):
                continue
            env[key] = value
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        return env

    def _spawn(self, cmd, cwd=None):
        return subprocess.Popen(
            [str(part) for part in cmd],
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=self._clean_env(),
            creationflags=NO_WINDOW,
        )

    def _pump(self, proc) -> None:
        for line in proc.stdout:
            self._log_line(line.rstrip("\r\n"))

    def _run_cmd(self, cmd, cwd=None) -> int:
        proc = self._spawn(cmd, cwd)
        self._pump(proc)
        return proc.wait()

    def _download(self, url, dest: Path) -> None:
        self._log_line("Téléchargement : " + url)
        req = urllib.request.Request(url, headers={"User-Agent": "BexeStudio"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            last = -1
            with open(dest, "wb") as out:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total:
                        step = (done * 100 // total) // 25
                        if step != last:
                            last = step
                            self._log_line("  " + str(done * 100 // total) + " %")

    def get_state(self):
        try:
            names = self._app_names()
            if not names:
                self._write_app("MonApp", DEFAULT_PY, DEFAULT_HTML, DEFAULT_REQS, {})
                names = self._app_names()
            last = self._settings.get("last_app", "")
            if last not in names:
                last = names[0]
            return ok({
                "apps": names,
                "last": last,
                "data_dir": str(self._data),
                "python_version": PY_VERSION,
            })
        except Exception as exc:
            return fail(exc)

    def load_app(self, name):
        try:
            data = self._read_app(name)
            self._settings["last_app"] = name
            self._save_settings()
            return ok(data)
        except Exception as exc:
            return fail(exc)

    def save_app(self, name, data):
        try:
            if not isinstance(data, dict):
                raise ValueError("Données invalides.")
            self._write_app(name, data.get("py", ""), data.get("html", ""), data.get("reqs", ""), data.get("config", {}))
            return ok({"version": self._version})
        except Exception as exc:
            return fail(exc)

    def new_app(self, name):
        try:
            app = self._app_dir(name)
            if app.exists():
                raise ValueError("Cette application existe déjà.")
            self._write_app(name, DEFAULT_PY, DEFAULT_HTML, DEFAULT_REQS, {})
            return ok(name)
        except Exception as exc:
            return fail(exc)

    def open_folder(self, name):
        try:
            app = self._app_dir(name)
            os.startfile(str(app))
            return ok(True)
        except Exception as exc:
            return fail(exc)

    def prepare_python(self):
        try:
            with self._lock:
                if self._env_busy:
                    raise ValueError("Une préparation est déjà en cours.")
                self._env_busy = True
            self._clear_log()
            threading.Thread(target=self._prepare_worker, daemon=True).start()
            return ok(True)
        except Exception as exc:
            return fail(exc)

    def _prepare_worker(self):
        try:
            py = self._python_exe()
            if not py.exists():
                tmp = self._data / "tmp"
                tmp.mkdir(parents=True, exist_ok=True)
                zpath = tmp / "python-embed.zip"
                self._download(PY_URL, zpath)
                if self._pydir.exists():
                    shutil.rmtree(self._pydir, ignore_errors=True)
                self._pydir.mkdir(parents=True, exist_ok=True)
                self._log_line("Extraction de Python...")
                with zipfile.ZipFile(zpath) as zf:
                    zf.extractall(self._pydir)
                zpath.unlink()
                for pth in self._pydir.glob("python*._pth"):
                    text = pth.read_text(encoding="utf-8")
                    pth.write_text(text.replace("#import site", "import site"), encoding="utf-8")
            site = self._pydir / "Lib" / "site-packages"
            if not (site / "pip").exists():
                getpip = self._data / "tmp" / "get-pip.py"
                getpip.parent.mkdir(parents=True, exist_ok=True)
                self._download(PIP_URL, getpip)
                self._log_line("Installation de pip...")
                code = self._run_cmd([py, str(getpip), "--no-warn-script-location"])
                if code != 0:
                    raise RuntimeError("Installation de pip impossible.")
            if not (site / "webview").exists():
                self._log_line("Installation de pywebview...")
                code = self._run_cmd([
                    py, "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-warn-script-location", "pywebview",
                ])
                if code != 0:
                    raise RuntimeError("Installation de pywebview impossible.")
            self._log_line("Python portable prêt.")
        except Exception as exc:
            self._log_line("Échec de la préparation : " + type(exc).__name__ + ": " + str(exc))
        finally:
            with self._lock:
                self._env_busy = False

    def run_app(self, name, data=None):
        try:
            app = self._app_dir(name)
            if isinstance(data, dict):
                self._write_app(name, data.get("py", ""), data.get("html", ""), data.get("reqs", ""), data.get("config", {}))
            if not app.is_dir():
                raise ValueError("Application introuvable : " + str(name))
            with self._lock:
                if self._running:
                    raise ValueError("Une application est déjà en cours : arrête-la d'abord.")
                self._running = True
            self._clear_log()
            code = self._read_text(app / "app.py")
            reqs = self._read_text(app / "requirements.txt")
            new_reqs, added, unknown = self._detect_libs(code, reqs, app)
            if added:
                self._write_text(app / "requirements.txt", new_reqs)
                self._bump(name)
                self._log_line("Bibliothèques ajoutées automatiquement : " + ", ".join(added))
            for module in unknown:
                self._log_line("Attention : le module " + module + " n'est pas standard. Ajoute son paquet pip dans Bibliothèques.")
            threading.Thread(target=self._run_worker, args=(name,), daemon=True).start()
            return ok({"reqs": new_reqs, "added": added, "version": self._version})
        except Exception as exc:
            return fail(exc)

    def _run_worker(self, name):
        try:
            app = self._app_dir(name)
            if not self._env_ready():
                self._log_line("Python portable absent : clique sur Préparer Python.")
                return
            py = self._python_exe()
            code = self._read_text(app / "app.py")
            html = repair_paste(self._read_text(app / "page.html"))
            reqs = self._read_text(app / "requirements.txt")
            run_dir = app / ".run"
            run_dir.mkdir(exist_ok=True)

            code, notes = self._normalize(code, html)
            for note in notes:
                self._log_line("Correction automatique : " + note + ".")
            span = licence_span(code)
            if span:
                # Même nombre de lignes, pour que les numéros d'erreur restent justes
                stub = "def licence_ensure(*args, **kwargs):\n    return True\n"
                missing = code[span[0]:span[1]].count("\n") - stub.count("\n")
                code = code[:span[0]] + stub + "\n" * max(0, missing) + code[span[1]:]
                self._log_line("Licence ignorée pour le test (elle reste dans le projet et dans l'EXE).")
            code = code.replace(PLACEHOLDER, repr(html))
            self._sync_files(app, run_dir)
            try:
                compile(code, "app.py", "exec")
            except SyntaxError as error:
                self._log_line("Erreur de syntaxe Python, ligne " + str(error.lineno) + " : " + str(error.msg))
                return

            stamp = run_dir / "installed.txt"
            if reqs.strip() != self._read_text(stamp).strip():
                if reqs.strip():
                    self._log_line("Installation des bibliothèques...")
                    code_pip = self._run_cmd([
                        py, "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-warn-script-location", "-r", str(app / "requirements.txt"),
                    ], cwd=app)
                    if code_pip != 0:
                        self._log_line("Installation des bibliothèques impossible.")
                        return
                self._write_text(stamp, reqs)

            self._write_text(run_dir / "app_to_run.py", code)
            self._write_text(run_dir / "run.py", RUNNER_CODE)
            self._write_text(run_dir / "page.html", html)

            proc = self._spawn([py, "-u", str(run_dir / "run.py"), str(run_dir / "app_to_run.py")], cwd=app)
            self._proc = proc
            self._log_line("--- " + name + " lancé ---")
            self._pump(proc)
            self._log_line("--- terminé (code " + str(proc.wait()) + ") ---")
        except Exception as exc:
            self._log_line("Erreur : " + type(exc).__name__ + ": " + str(exc))
        finally:
            self._proc = None
            with self._lock:
                self._running = False

    def stop_app(self):
        try:
            proc = self._proc
            if proc is not None and proc.poll() is None:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        capture_output=True,
                        creationflags=NO_WINDOW,
                    )
                except Exception:
                    proc.terminate()
            return ok(True)
        except Exception as exc:
            return fail(exc)

    def poll(self, since, epoch):
        try:
            with self._lock:
                if epoch != self._epoch:
                    since = 0
                since = max(0, int(since))
                lines = self._log[since:]
                return ok({
                    "epoch": self._epoch,
                    "lines": lines,
                    "next": len(self._log),
                    "running": self._running,
                    "env_busy": self._env_busy,
                    "env_ready": self._env_ready(),
                    "version": self._version,
                    "version_app": self._version_app,
                    "mobile_on": self._mobile is not None,
                    "mobile_clients": self._client_count(),
                    "incoming": self._incoming_pc,
                })
        except Exception as exc:
            return fail(exc)

    # ---- Mode mobile : la même interface, pilotée depuis le téléphone ----

    def _mobile_token(self, renew=False) -> str:
        token = str(self._settings.get("mobile_token", ""))
        if renew or len(token) < 8:
            token = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(10))
            self._settings["mobile_token"] = token
            self._save_settings()
        return token

    def _lan_ips(self) -> list:
        ips = []
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.connect(("10.255.255.255", 1))
            ips.append(probe.getsockname()[0])
            probe.close()
        except Exception:
            pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in ips and not ip.startswith("127.") and not ip.startswith("169.254."):
                    ips.append(ip)
        except Exception:
            pass
        return [ip for ip in ips if not ip.startswith("0.")]

    def _client_count(self) -> int:
        now = time.time()
        return len([seen for seen in list(self._clients.values()) if now - seen < 12])

    def _mobile_state(self) -> dict:
        token = self._mobile_token()
        return {
            "on": self._mobile is not None,
            "port": MOBILE_PORT,
            "token": token,
            "ips": self._lan_ips(),
            "clients": self._client_count(),
        }

    def mobile_info(self):
        try:
            return ok(self._mobile_state())
        except Exception as exc:
            return fail(exc)

    def mobile_start(self):
        try:
            if self._mobile is None:
                try:
                    server = MobileServer(("0.0.0.0", MOBILE_PORT), MobileHandler)
                except OSError:
                    raise ValueError("Le port " + str(MOBILE_PORT) + " est déjà utilisé : ferme l'autre copie de Bexe Studio.")
                server.api = self
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self._mobile = server
            return ok(self._mobile_state())
        except Exception as exc:
            return fail(exc)

    def mobile_stop(self):
        try:
            self._stop_mobile()
            return ok(self._mobile_state())
        except Exception as exc:
            return fail(exc)

    def _stop_mobile(self) -> None:
        server = self._mobile
        self._mobile = None
        self._clients = {}
        if server is not None:
            server.shutdown()
            server.server_close()

    def mobile_regen(self):
        try:
            self._mobile_token(renew=True)
            self._clients = {}
            return ok(self._mobile_state())
        except Exception as exc:
            return fail(exc)

    def _mobile_auth(self, ip, token) -> str:
        """Vérifie le code d'accès. Après trop d'essais ratés, l'adresse est bloquée une minute."""
        now = time.time()
        count, until = self._fails.get(ip, (0, 0))
        if until > now:
            return "locked"
        expected = self._mobile_token()
        if hmac.compare_digest(str(token).encode("utf-8"), expected.encode("utf-8")):
            self._fails.pop(ip, None)
            self._clients[ip] = now
            return "ok"
        count += 1
        if count >= 8:
            self._fails[ip] = (0, now + 60)
        else:
            self._fails[ip] = (count, 0)
        return "bad"

    def _remote_page(self) -> str:
        return HTML_PAGE.replace("<head>", "<head><script>window.BEXE_REMOTE = true;</script>", 1)

    def _rpc(self, name, args):
        if name not in RPC_ALLOWED:
            return {"ok": False, "error": "Action non autorisée depuis le téléphone."}
        if not isinstance(args, list):
            args = []
        return getattr(self, name)(*args)

    def export_bexe(self, name):
        try:
            data = self._read_app(name)
            cfg = data["config"]
            html_text = repair_paste(data["html"])
            py_text, notes = self._normalize(data["py"], html_text)
            reqs_text = self._detect_libs(py_text, data["reqs"], self._app_dir(name))[0]
            if PLACEHOLDER in py_text and not html_text.strip():
                html_text = '<!DOCTYPE html><html><head><meta charset="UTF-8"></head><body></body></html>'
            parts = [
                marker("NOM"), name,
                marker("PYTHON"), py_text.rstrip("\n"),
                marker("HTML"), html_text.rstrip("\n"),
                marker("BIBLIOTHEQUES"), reqs_text.strip(),
                marker("ONEFILE"), "oui" if cfg["onefile"] else "non",
                marker("WINDOWED"), "oui" if cfg["windowed"] else "non",
                marker("HIDDEN"), cfg["hidden"],
                marker("ARGUMENTS"), cfg["extra"],
                marker("FIN"),
            ]
            return ok("\n".join(parts) + "\n")
        except Exception as exc:
            return fail(exc)

    def _clean_section(self, lines) -> str:
        def junk(line):
            text = line.strip()
            return text == "" or text.startswith(FENCE) or text.startswith("~" * 3)

        start = 0
        end = len(lines)
        while start < end and junk(lines[start]):
            start += 1
        while end > start and junk(lines[end - 1]):
            end -= 1
        return "\n".join(lines[start:end])

    def parse_ai(self, text, current=""):
        """Lit une réponse IA. Une réponse partielle est acceptée si l'application visée existe déjà."""
        try:
            text = repair_paste(strip_block_marks(text))
            pattern = re.compile(r"^\s*={3,}\s*BEXE\s*:\s*([A-Za-zÉÈéè_]+)\s*={3,}\s*$")
            raw = {}
            key = None
            finished = False
            for line in str(text).replace("\r", "").split("\n"):
                found = pattern.match(line)
                if found:
                    key = found.group(1).upper().replace("É", "E").replace("È", "E")
                    if key == "FIN":
                        finished = True
                        break
                    if key in raw:
                        raise ValueError("Section en double : " + key + ". Colle une seule réponse.")
                    raw[key] = []
                elif key is not None:
                    raw[key].append(line)
            if not raw:
                raise ValueError("Aucune section BEXE trouvée.")
            if not finished:
                raise ValueError("Réponse incomplète (BEXE:FIN absent).")
            result = {name: self._clean_section(lines) for name, lines in raw.items()}
            target = result.get("NOM", "").strip()
            if not NAME_RE.match(target) or ("PYTHON" not in result and target not in self._app_names()):
                target = str(current)
            exists = target in self._app_names()
            if not result.get("PYTHON") and ("PYTHON" in result or not exists):
                raise ValueError("Le code Python est absent.")
            result["NOM"] = target
            notes = []
            if "PYTHON" in result:
                html = result.get("HTML", self._read_app(target)["html"] if exists else "")
                result["PYTHON"], notes = self._normalize(result["PYTHON"], html)
            result["_notes"] = notes
            return ok(result)
        except Exception as exc:
            return fail(exc)

    def apply_ai(self, name, result):
        """Applique une réponse : une section absente reste inchangée."""
        try:
            if not isinstance(result, dict):
                raise ValueError("Données invalides.")
            app = self._app_dir(name)
            exists = app.is_dir()
            old = self._read_app(name) if exists else {"py": "", "html": "", "reqs": "", "config": self._clean_config({})}
            py = str(result.get("PYTHON", old["py"]))
            span = licence_span(old["py"])
            if span and licence_span(py) is None:
                py = self._insert_after_imports(py, old["py"][span[0]:span[1]])
            cfg = dict(old["config"])
            for key, field in (("HIDDEN", "hidden"), ("ARGUMENTS", "extra")):
                if key in result:
                    cfg[field] = str(result[key])
            for key, field in (("ONEFILE", "onefile"), ("WINDOWED", "windowed")):
                if str(result.get(key, "")).strip():
                    cfg[field] = "oui" in str(result[key]).lower()
            if exists:
                self._snapshot(name, force=True)
            self._write_app(name, py, result.get("HTML", old["html"]), result.get("BIBLIOTHEQUES", old["reqs"]), cfg)
            return ok(name)
        except Exception as exc:
            return fail(exc)

    # ---- Fichiers joints (images, sons, données) : dossier « fichiers » de l'application ----

    def _file_list(self, name) -> list:
        folder = self._app_dir(name) / "fichiers"
        if not folder.is_dir():
            return []
        found = [{"name": entry.name, "size": entry.stat().st_size} for entry in folder.iterdir() if entry.is_file()]
        return sorted(found, key=lambda item: item["name"].lower())

    def _save_file(self, name, filename, content) -> str:
        filename = clean_filename(filename)
        body = base64.b64decode(str(content))
        if len(body) > FILE_MAX:
            raise ValueError("Fichier trop lourd (20 Mo maximum) : " + filename)
        folder = self._app_dir(name) / "fichiers"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / filename).write_bytes(body)
        return filename

    def add_file(self, name, filename, content):
        try:
            if not self._app_dir(name).is_dir():
                raise ValueError("Application introuvable : " + str(name))
            self._save_file(name, filename, content)
            return ok({"files": self._file_list(name), "version": self._bump(name)})
        except Exception as exc:
            return fail(exc)

    def delete_file(self, name, filename):
        try:
            target = self._app_dir(name) / "fichiers" / clean_filename(filename)
            if target.is_file():
                target.unlink()
            return ok({"files": self._file_list(name), "version": self._bump(name)})
        except Exception as exc:
            return fail(exc)

    def _sync_files(self, app, run_dir) -> None:
        """Le programme cherche « fichiers » à côté de lui, comme dans l'EXE."""
        source = app / "fichiers"
        target = run_dir / "fichiers"
        wanted = {entry.name: entry for entry in source.iterdir() if entry.is_file()} if source.is_dir() else {}
        if wanted:
            target.mkdir(exist_ok=True)
        if target.is_dir():
            for entry in target.iterdir():
                if entry.is_file() and entry.name not in wanted:
                    entry.unlink()
        for filename, entry in wanted.items():
            copy = target / filename
            info = entry.stat()
            if not copy.exists() or copy.stat().st_size != info.st_size or copy.stat().st_mtime < info.st_mtime:
                shutil.copy2(entry, copy)

    # ---- Liaison directe avec Bexe ----

    def _build_link(self, name, origin, limit) -> str:
        exported = self.export_bexe(name)
        if not exported["ok"]:
            raise ValueError(exported["error"])
        names = [item["name"] for item in self._file_list(name)]
        data = {"v": 1, "text": exported["data"], "files": [], "missing": names, "studio": str(origin)}
        folder = self._app_dir(name) / "fichiers"
        if names and sum(item["size"] for item in self._file_list(name)) < limit:
            full = dict(data, missing=[], files=[
                {"name": item, "data": base64.b64encode((folder / item).read_bytes()).decode("ascii")} for item in names
            ])
            packed = pack_link(full)
            if len(packed) <= limit:
                return BEXE_URL + "#studio=" + packed
        packed = pack_link(data)
        if len(packed) > limit:
            raise ValueError("Projet trop gros pour un lien : utilise « Copier pour Bexe » dans Réglages.")
        return BEXE_URL + "#studio=" + packed

    def bexe_link(self, name, origin=""):
        """Lien vers Bexe contenant le projet (téléphone)."""
        try:
            return ok(self._build_link(name, origin, LINK_MAX_PHONE))
        except Exception as exc:
            return fail(exc)

    def send_to_bexe(self, name):
        """Ouvre Bexe dans le navigateur du PC. Windows limite la longueur des adresses : on passe par une page locale."""
        try:
            url = self._build_link(name, "", LINK_MAX_PC)
            key = secrets.token_urlsafe(16)
            self._outgoing = {key: url}
            if not webbrowser.open("http://127.0.0.1:" + str(PORT) + "/envoi/" + key):
                raise ValueError("Navigateur introuvable : utilise « Copier pour Bexe » dans Réglages.")
            return ok(True)
        except Exception as exc:
            return fail(exc)

    def _take_outgoing(self, key) -> str:
        return self._outgoing.pop(key, "")

    def receive_link(self, payload, from_page=False):
        """Projet reçu de Bexe : gardé en attente, rien n'est écrit avant la confirmation."""
        try:
            data = unpack_link(payload)
            parsed = self.parse_ai(data["text"])
            if not parsed["ok"]:
                raise ValueError(parsed["error"])
            name = parsed["data"]["NOM"]
            self._app_dir(name)
            files = [item for item in data.get("files", []) if isinstance(item, dict) and item.get("name")]
            missing = [str(item) for item in data.get("missing", [])]
            key = secrets.token_hex(8)
            self._incoming = {key: {"name": name, "result": parsed["data"], "files": files}}
            if from_page is True:
                self._incoming_pc = key
                threading.Thread(target=self._show_window, daemon=True).start()
            return ok(self._incoming_info(key, missing))
        except Exception as exc:
            return fail(exc)

    def _incoming_info(self, key, missing=None) -> dict:
        entry = self._incoming[key]
        if missing is not None:
            entry["missing"] = missing
        return {
            "key": key,
            "name": entry["name"],
            "files": len(entry["files"]),
            "missing": entry["missing"],
            "exists": entry["name"] in self._app_names(),
        }

    def _show_window(self) -> None:
        try:
            self._window.restore()
            self._window.on_top = True
            time.sleep(0.3)
            self._window.on_top = False
        except Exception:
            pass

    def take_incoming(self):
        key = self._incoming_pc
        self._incoming_pc = ""
        if key not in self._incoming:
            return fail(ValueError("Aucun projet en attente."))
        return ok(self._incoming_info(key))

    def drop_incoming(self, key):
        self._incoming.pop(str(key), None)
        return ok(True)

    def import_incoming(self, key):
        try:
            entry = self._incoming.pop(str(key), None)
            if entry is None:
                raise ValueError("Ce projet n'est plus en attente : renvoie-le depuis Bexe.")
            done = self.apply_ai(entry["name"], entry["result"])
            if not done["ok"]:
                return done
            for item in entry["files"]:
                self._save_file(entry["name"], item["name"], item.get("data", ""))
            return ok({"name": entry["name"], "missing": entry["missing"]})
        except Exception as exc:
            return fail(exc)

    def _current_code(self, data) -> str:
        cfg = data["config"]
        lines = [
            "Code actuel de l'application :",
            "=== CODE ACTUEL : PYTHON ===",
            self._without_licence(data["py"]).rstrip("\n"),
            "=== CODE ACTUEL : HTML ===",
            data["html"].rstrip("\n"),
            "=== CODE ACTUEL : BIBLIOTHEQUES ===",
            data["reqs"].strip(),
            "=== CODE ACTUEL : OPTIONS ===",
            "ONEFILE " + ("oui" if cfg["onefile"] else "non")
            + ", WINDOWED " + ("oui" if cfg["windowed"] else "non")
            + ', HIDDEN "' + cfg["hidden"] + '", ARGUMENTS "' + cfg["extra"] + '"',
            "=== FIN DU CODE ACTUEL ===",
        ]
        return "\n".join(lines)

    def _without_licence(self, py) -> str:
        span = licence_span(py)
        return py[:span[0]] + py[span[1]:] if span else py

    def _files_prompt(self, name) -> list:
        files = self._file_list(name)
        if not files:
            return []
        return [
            "",
            "Fichiers joints à l'application (utilise exactement ces noms) :",
        ] + ["- " + item["name"] for item in files] + [
            '- Chemin en Python : os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "fichiers", nom)',
            "- Si l'interface les affiche ou les joue, le serveur http doit servir /fichiers/<nom> (uniquement ces noms, avec le bon Content-Type), et le HTML utilise cette adresse.",
            "- Ces fichiers sont en lecture seule. S'il faut en modifier un, copie-le d'abord dans %APPDATA%/" + name + " au premier lancement, sans écraser une copie existante.",
        ]

    def _ai_prompt(self, name) -> str:
        lines = [
            "Je vais lancer notre application avec mon outil Bexe Studio (Windows), puis éventuellement la compiler en .exe avec Bexe (PyInstaller).",
            "Redonne-moi le projet tel que nous l'avons défini, au format ci-dessous.",
            "",
            "Règles :",
            "- Réponds avec UN SEUL bloc de code markdown, ouvert et fermé par quatre accents graves.",
            '- Garde les lignes "' + "=" * 3 + " BEXE:... " + "=" * 3 + '" exactement, chacune seule sur sa ligne.',
            '- Donne les fichiers COMPLETS : jamais de "...", de résumé ni de "reste inchangé".',
            "- PYTHON : un seul fichier. S'il y a une interface HTML, écris la ligne HTML_PAGE = " + PLACEHOLDER
            + " (sans guillemets autour) et mets le HTML dans la section HTML, pas dans le Python.",
            "- HTML : un seul fichier, CSS et JS inclus. Laisse vide s'il n'y a pas d'interface HTML.",
            "- BIBLIOTHEQUES : les paquets pip nécessaires, un par ligne (pas les modules standard, pas pyinstaller).",
            "- HIDDEN : imports cachés séparés par des virgules, sinon vide.",
            "- ARGUMENTS : arguments PyInstaller en plus, sinon vide. N'y mets pas --name, --onefile, --windowed, --icon.",
            "",
            "Format :",
            marker("NOM"),
            "(nom sans espaces)",
            marker("PYTHON"),
            "(code Python)",
            marker("HTML"),
            "(code HTML)",
            marker("BIBLIOTHEQUES"),
            "(paquets)",
            marker("ONEFILE"),
            "oui ou non",
            marker("WINDOWED"),
            "oui ou non (oui = sans console)",
            marker("HIDDEN"),
            "",
            marker("ARGUMENTS"),
            "",
            marker("FIN"),
            "",
            "Informations à utiliser telles quelles :",
            "- Section NOM : " + name,
            "- Cible : Windows 10/11, Python 3.12 portable avec pip (les paquets de la section BIBLIOTHEQUES sont installés automatiquement). Le PC final n'a pas Python.",
            "",
            "Architecture :",
            "- Utilise Python pour tout ce que le web ne peut pas faire (fichiers, dossiers, USB, impression, programmes, automatisation).",
            "- S'il y a une interface : tout va dans la section HTML, le Python la sert avec " + PLACEHOLDER
            + " via http.server sur 127.0.0.1, avec un port fixe propre à l'application, et une méthode log_message vide.",
            "- L'interface appelle Python avec le js_api de pywebview : classe Api passée à create_window(js_api=...). En JS, attends l'événement pywebviewready, puis utilise await window.pywebview.api.nom_fonction().",
            "- Dans Api, les attributs internes (fenêtre, chemins) commencent par _.",
            "- Utilise webview.start(private_mode=False).",
            "- Sélection de fichiers ou dossiers : boîtes de dialogue pywebview, jamais de chemin écrit en dur.",
            "",
            "Robustesse :",
            '- Chaque fonction de Api attrape ses erreurs et renvoie {"ok": true, "data": ...} ou {"ok": false, "error": "..."}. L\'interface affiche l\'erreur avec un bouton pour la copier.',
            "- Données et réglages dans %APPDATA%/" + name + ", jamais à côté du script ni dans le dossier temporaire.",
            "- Avant de supprimer, déplacer ou écraser : montre ce qui sera touché et demande confirmation.",
            "- Tâches longues : ne bloque pas l'interface et montre la progression.",
            "- Les print() s'affichent dans la console de Bexe Studio : utilise-les pour le diagnostic. Pas d'input().",
            "- Importe les bibliothèques en haut du fichier.",
            "",
            "Compilation :",
            "- ONEFILE : oui, sauf demande contraire. Remplis toi-même toutes les options.",
            "- Ne mets jamais de token, de clé ni de mot de passe dans le code : le dépôt peut être public.",
            "- N'ouvre une adresse en ligne que si je te l'ai demandé. Ne laisse aucun texte à remplacer à la main.",
        ]
        return "\n".join(lines)

    def ask_ai(self, name, change=""):
        try:
            data = self._read_app(name)
            change = str(change if change else "").strip()
            head = []
            if data["py"].strip() in ("", DEFAULT_PY.strip()):
                head.append("Nous créons une nouvelle application.")
                if change:
                    head.append("Ce que je veux : " + change)
            else:
                head.append("Nous faisons évoluer une application existante.")
                if change:
                    head.append("Ce que je veux changer (ne change rien d'autre) : " + change)
                else:
                    head.append("Reprends-la telle quelle, sans rien changer.")
                head.append("")
                head.append("Réponse partielle autorisée : ne donne QUE les sections BEXE qui changent, chacune COMPLÈTE. Une section absente reste inchangée chez moi. Si tu modifies le Python et qu'il faut une nouvelle bibliothèque, donne aussi BIBLIOTHEQUES (liste complète). Termine toujours par " + marker("FIN") + ".")
                if licence_span(data["py"]):
                    head.append("La licence de cette application est gérée par mon outil : n'écris rien pour la licence.")
                head.append("")
                head.append(self._current_code(data))
            return ok("\n".join(head) + "\n\n" + self._ai_prompt(name) + "\n".join(self._files_prompt(name)))
        except Exception as exc:
            return fail(exc)


def start_server(api):
    server = ReusableTCPServer(("127.0.0.1", PORT), QuietHandler)
    server.api = api
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    api = Api()
    server = start_server(api)
    try:
        window = webview.create_window(
            title="Bexe Studio",
            url="http://127.0.0.1:" + str(PORT) + "/",
            width=1180,
            height=800,
            min_size=(900, 600),
            js_api=api,
        )
        api.set_window(window)
        webview.start(private_mode=False)
    finally:
        try:
            api._stop_mobile()
        except Exception:
            pass
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()