"""VachaCast Windows SSH installation wizard. No telemetry or persisted passwords."""
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import select
import socket
import socketserver
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser
import paramiko
import site_support
import branding

ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
STATE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "VachaCast"
REQUIREMENTS = """Перед установкой подготовьте:
• VPS: Ubuntu 22.04/24.04/26.04 или Debian 12/13, x86-64;
• минимум 1,5 ГиБ ДОСТУПНОЙ RAM и 12 ГиБ свободного диска,
  плюс место для музыки и резервных копий; рекомендуем 2 vCPU и от 2 ГиБ RAM;
• SSH: адрес, порт, root либо пользователь с sudo без запроса пароля;
• выход сервера в интернет: репозитории ОС, Docker и образы контейнеров.

Docker мастер установит сам, если его нет. Существующий Docker не заменяется.
Установка в /opt/vachacast, отдельный проект Compose. Перезапись запрещена.
Движок и Icecast доступны только через loopback и SSH-туннель.
Для публичного HTTPS дополнительно нужны домен с A/AAAA на этот сервер
и свободные входящие TCP 80/443, разрешённые у провайдера.\nЛибо HTTPS-путь на существующем native Caddy, например /radio.\nZIP своего сайта выбирается отдельно; в публичном пакете его нет.

Это первая установка экспериментальной версии. Нагрузочный минимум
ещё не сертифицирован. Работающие станции мастер не обновляет.
"""
def asset(name):
    return ASSETS / name

def fingerprint(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")

def validate_connection(host, port, user):
    if not host or len(host) > 253 or any(c.isspace() or ord(c) < 32 for c in host) or host.startswith("-"):
        raise ValueError("Введите IP или имя сервера без протокола и пути")
    if any(c in host for c in "/\\@"):
        raise ValueError("Некорректный адрес сервера")
    port = int(port)
    if not 1 <= port <= 65535 or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ValueError("Проверьте SSH-порт и имя пользователя")
    return port


def configure_entry_editing(entry):
    """Mouse paste and Windows physical Ctrl shortcuts, including Cyrillic layouts."""
    def action(name):
        if name == "SelectAll":
            entry.selection_range(0, "end")
            entry.icursor("end")
        else:
            entry.event_generate("<<" + name + ">>")
        entry.focus_set()
        return "break"
    menu = tk.Menu(entry, tearoff=False)
    for label, name in [("Вырезать", "Cut"), ("Копировать", "Copy"),
                        ("Вставить", "Paste"), ("Выделить всё", "SelectAll")]:
        menu.add_command(label=label, command=lambda value=name: action(value))
    def popup(event):
        entry.focus_set()
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"
    def shortcut(event):
        if sys.platform != "win32" or event.state & 0x0008:
            return None
        name = {65: "SelectAll", 67: "Copy", 86: "Paste", 88: "Cut"}.get(event.keycode)
        return action(name) if name else None
    entry.bind("<Button-3>", popup)
    entry.bind("<Control-KeyPress>", shortcut)
    entry.bind("<Shift-Insert>", lambda event: action("Paste"))
    return lambda: action("Paste")

def authentication_options(password="", key="", passphrase="", method=None):
    if method is None:
        method = "key" if key else "password" if password else "auto"
        if key and not passphrase:
            passphrase = password
    options = {"allow_agent": False, "look_for_keys": False}
    if method == "password":
        if not password:
            raise ValueError("Введите пароль сервера или выберите вход по SSH-ключу")
        return {**options, "password": password}
    if method == "key":
        path = Path(key).expanduser() if key else None
        if path is None or not path.is_file():
            raise ValueError("Выберите существующий закрытый SSH-ключ")
        if path.name.lower().endswith(".pub"):
            raise ValueError("Файл .pub — открытый ключ. Выберите закрытый ключ без .pub")
        return {**options, "key_filename": str(path), "passphrase": passphrase or None}
    if method == "auto":
        return {"allow_agent": True, "look_for_keys": True}
    raise ValueError("Выберите способ входа на сервер")

def connection_error_message(error):
    if isinstance(error, paramiko.BadHostKeyException):
        return "Сервер по этому адресу изменился. Подключение остановлено."
    if isinstance(error, paramiko.BadAuthenticationType):
        if "publickey" in error.allowed_types and "password" not in error.allowed_types:
            return "Сервер не разрешает парольный вход. Выберите способ «SSH-ключ»."
        return "Сервер не поддерживает выбранный способ входа. Проверьте настройки доступа у провайдера."
    if isinstance(error, paramiko.PasswordRequiredException):
        return "Закрытый SSH-ключ защищён паролем. Введите его в поле «Пароль ключа»."
    if isinstance(error, paramiko.AuthenticationException):
        return ("SSH отклонил вход. Пароль сервера берётся из панели VPS; это не пароль админки VachaCast. "
                "Если сервер настроен на ключ, выберите «SSH-ключ» и соответствующий закрытый файл.")
    if isinstance(error, (paramiko.SSHException, OSError)):
        return ("Не удалось установить SSH-соединение. Проверьте адрес, порт и доступность сервера. "
                "Ошибка соединения ещё не означает, что пароль неверный.")
    if isinstance(error, (RuntimeError, ValueError)):
        return str(error)
    return "Операция прервана: " + type(error).__name__ + ". Проверьте соединение и результат установки."

def probe_host_key(host, port):
    """Read the server key without sending a username or login data."""
    with socket.create_connection((host, port), timeout=15) as sock:
        transport = paramiko.Transport(sock)
        try:
            transport.start_client(timeout=15)
            return transport.get_remote_server_key()
        finally:
            transport.close()

def trust_reinstalled_host(host, port, key, expected_fingerprint):
    """Explicit recovery after reinstall; a provider-verified fingerprint is required."""
    import hmac
    if not hmac.compare_digest(fingerprint(key).encode(), expected_fingerprint.strip().encode()):
        raise ValueError("Отпечатки не совпадают. Сохранённый ключ не изменён.")
    name = host if port == 22 else "[" + host + "]:" + str(port)
    known = STATE / "known_hosts"
    keys = paramiko.HostKeys()
    if known.exists():
        keys.load(str(known))
    if name in keys:
        del keys[name]
    keys.add(name, key.get_name(), key)
    STATE.mkdir(parents=True, exist_ok=True)
    temporary = STATE / "known_hosts.pending"
    keys.save(str(temporary))
    temporary.replace(known)

class ConfirmHost(paramiko.MissingHostKeyPolicy):
    def __init__(self, confirm):
        self.confirm = confirm
    def missing_host_key(self, client, hostname, key):
        if not self.confirm(hostname, key):
            raise paramiko.SSHException("Ключ хоста не подтверждён")
        # A changed known key never reaches this policy: Paramiko rejects it.
        client.get_host_keys().add(hostname, key.get_name(), key)
        client.save_host_keys(str(STATE / "known_hosts"))

def bounded_operation(work, seconds, cancel):
    """Absolute deadline including channel-open and exec acknowledgement waits."""
    reply = queue.Queue(maxsize=1)
    def task():
        try:reply.put((True, work()))
        except Exception as error:reply.put((False, error))
    threading.Thread(target=task, daemon=True).start()
    try:
        ok, result = reply.get(timeout=seconds)
    except queue.Empty:
        cancel()
        raise RuntimeError("Сервер не ответил вовремя. Подключитесь заново и повторите проверку.") from None
    if not ok:raise result
    return result

class Connection:
    def __init__(self, confirm, confirm_changed=None):
        self.confirm = confirm
        self.confirm_changed = confirm_changed
        self.client = paramiko.SSHClient()
        STATE.mkdir(parents=True, exist_ok=True)
        known = STATE / "known_hosts"
        if known.exists():
            self.client.load_host_keys(str(known))
        self.client.set_missing_host_key_policy(ConfirmHost(confirm))
        self.prefix = ""
        self.host = self.user = ""
        self.port = 22
    def connect(self, host, port, user, password="", key="", *, passphrase="", method=None):
        options = authentication_options(password, key, passphrase, method)
        try:
            self.client.connect(hostname=host, port=port, username=user, **options,
                                timeout=15, auth_timeout=20, banner_timeout=15, channel_timeout=15)
        except paramiko.BadHostKeyException as changed:
            # Paramiko checks the server identity BEFORE sending login data.
            self.client.close()
            if self.confirm_changed is None or not self.confirm_changed(host, changed.expected_key, changed.key):
                raise
            name = host if port == 22 else "[" + host + "]:" + str(port)
            known = STATE / "known_hosts"
            keys = paramiko.HostKeys(str(known))
            previous = keys.lookup(name)
            current = previous.get(changed.expected_key.get_name()) if previous else None
            if current is None or current.asbytes() != changed.expected_key.asbytes():
                raise RuntimeError("Сохранённое подключение изменилось. Повторите проверку сервера.")
            trust_reinstalled_host(host, port, changed.key, fingerprint(changed.key))
            self.client = paramiko.SSHClient()
            self.client.load_host_keys(str(known))
            self.client.set_missing_host_key_policy(ConfirmHost(self.confirm))
            # A second unexpected change is refused rather than silently retried.
            self.client.connect(hostname=host, port=port, username=user, **options,
                                timeout=15, auth_timeout=20, banner_timeout=15, channel_timeout=15)
        self.client.get_transport().set_keepalive(15)
        self.host, self.user, self.port = host, user, port
        stdin, stdout, stderr = self.client.exec_command("id -u", timeout=15)
        uid = stdout.read().decode().strip()
        if stdout.channel.recv_exit_status() or not uid.isdigit():
            raise RuntimeError("Не удалось проверить права")
        if uid != "0":
            stdin, stdout, stderr = self.client.exec_command("sudo -n true", timeout=15)
            if stdout.channel.recv_exit_status():
                raise RuntimeError("Нужен root или sudo без запроса пароля")
            self.prefix = "sudo -n "
        # No privilege-changing command or upload occurs during this connection check.
    def agent(self, action, config, event=lambda item: None):
        deadlines = {"dns": 25, "check": 60, "status": 25}
        if action in deadlines:
            return bounded_operation(lambda: self._agent(action, config, event), deadlines[action], self.close)
        return self._agent(action, config, event)

    def _agent(self, action, config, event):
        code = base64.b64encode(asset("remote_agent.py").read_bytes()).decode()
        helpers = {name: base64.b64encode(asset(name + ".py").read_bytes()).decode()
                   for name in ("site_support", "setup_helpers")}
        bootstrap = "import base64,types,sys;"
        for name, source in helpers.items():
            bootstrap += ("m=types.ModuleType(" + repr(name) + ");sys.modules[" + repr(name) + "]=m;"
                          "exec(base64.b64decode(" + repr(source) + "),m.__dict__);")
        bootstrap += "exec(base64.b64decode(" + repr(code) + "))"
        import shlex
        command = self.prefix + "python3 -c " + shlex.quote(bootstrap) + " " + shlex.quote(action)
        stdin, stdout, stderr = self.client.exec_command(command, timeout=25 if action == "dns" else 60 if action in ("check", "status") else 2400)
        stdin.write(json.dumps(config, ensure_ascii=False))
        stdin.flush()
        stdin.channel.shutdown_write()
        result, error = None, None
        for line in stdout:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("type") == "result":
                result = item["result"]
            elif item.get("type") == "error":
                error = item.get("message", "Ошибка проверки")
            else:
                event(item)
        exit_code = stdout.channel.recv_exit_status()
        if exit_code or error or result is None:
            raise RuntimeError(error or "Серверная проверка не выполнена. Нужен Python 3.10+ и доступ по SSH.")
        return result
    def upload(self, site=None):
        # Use mktemp through the SSH account, not a predictable shared directory.
        stdin, stdout, stderr = self.client.exec_command("umask 077; mktemp -d /tmp/vachacast-upload.XXXXXXXXXX", timeout=15)
        folder = stdout.read().decode().strip()
        if stdout.channel.recv_exit_status() or not re.fullmatch(r"/tmp/vachacast-upload\.[a-zA-Z0-9]+", folder):
            raise RuntimeError("Не удалось создать закрытый временный каталог")
        try:
            with self.client.open_sftp() as sftp:
                sftp.put(str(asset("runtime.tar.gz")), folder + "/runtime.tar.gz")
                sftp.chmod(folder + "/runtime.tar.gz", 0o600)
                if site:
                    sftp.put(str(site), folder + "/site.zip")
                    sftp.chmod(folder + "/site.zip", 0o600)
        except Exception:
            self.remove_upload(folder)
            raise
        return folder
    def remove_upload(self, folder):
        try:
            with self.client.open_sftp() as sftp:
                for name in ["site.zip", "runtime.tar.gz"]:
                    try:
                        sftp.remove(folder + "/" + name)
                    except OSError:
                        pass
                sftp.rmdir(folder)
        except OSError:
            pass
    def close(self):
        self.client.close()

class Tunnel(socketserver.ThreadingTCPServer):
    allow_reuse_address = False
    daemon_threads = True

def start_tunnel(transport):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            channel = None
            try:
                channel = transport.open_channel("direct-tcpip", ("127.0.0.1", 18880), self.client_address)
                if channel is None:
                    return
                while True:
                    ready, _, _ = select.select([self.request, channel], [], [], 30)
                    if self.request in ready:
                        data = self.request.recv(65536)
                        if not data: break
                        channel.sendall(data)
                    if channel in ready:
                        data = channel.recv(65536)
                        if not data: break
                        self.request.sendall(data)
            except (OSError, EOFError, paramiko.SSHException):
                pass
            finally:
                if channel: channel.close()
    server = Tunnel(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

class Wizard:
    def __init__(self, root):
        self.root = root
        self.style = branding.apply(root)
        root.title("VachaCast 0.4.1 — расширенная установка")
        root.geometry(str(min(960, root.winfo_screenwidth()-80)) + "x" + str(min(850, root.winfo_screenheight()-100)) + "+40+30")
        root.minsize(730, 610)
        self.events = queue.Queue()
        self.connection = None
        self.tunnel = None
        self.busy = False
        self.installing = False
        self.result = None
        self.config = {}
        self.server_report = None
        self.fields = {name: tk.StringVar(value=value) for name, value in
                       [("host", ""), ("port", "22"), ("user", "root"), ("password", ""),
                        ("key", ""), ("key_passphrase", ""), ("domain", ""), ("site", ""), ("admin", ""), ("repeat", "")]}
        self.auth_method = tk.StringVar(value="password")
        self.show_ssh_password = tk.BooleanVar()
        self.agreed = tk.BooleanVar()
        self.docker_agreed = tk.BooleanVar(value=True)
        self.public_agreed = tk.BooleanVar()
        self.frame = ttk.Frame(root, padding=24, style="Shell.TFrame")
        self.frame.pack(fill="both", expand=True)
        self.header = ttk.Frame(self.frame, padding=(16, 2))
        self.header.pack(fill="x", pady=(0, 18))
        ttk.Label(self.header, image=root.brand_logo).pack(side="left")
        ttk.Label(self.header, text="ВАШЕ РАДИО НАЧИНАЕТСЯ ЗДЕСЬ", style="Hint.TLabel").pack(side="right")
        self.title = ttk.Label(self.frame, style="Title.TLabel")
        self.title.pack(anchor="w", pady=(0, 14))
        self.content = ttk.Frame(self.frame)
        self.canvas = tk.Canvas(self.content, background="#ffffff", highlightthickness=1, highlightbackground="#dce4f0")
        self.scrollbar = ttk.Scrollbar(self.content, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scroll_body = ttk.Frame(self.canvas, padding=18)
        self.body = self.scroll_body
        self.plain_body = ttk.Frame(self.frame, padding=(2, 0), style="Shell.TFrame")
        self.plain_body.bind("<Configure>", lambda event: self.wrap_labels(self.plain_body, event.width - 4))
        self.body_window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self.resize_body)
        root.bind("<MouseWheel>", lambda event: self.canvas.yview_scroll(int(-event.delta / 120), "units"))
        self.footer = ttk.Frame(self.frame, style="Shell.TFrame")
        self.footer.pack(side="bottom", fill="x", pady=(15, 0))
        self.back = ttk.Button(self.footer, text="Назад", command=self.requirements, style="secondary.Outline.TButton")
        self.back.pack(side="left")
        self.next = ttk.Button(self.footer, text="Далее", style="primary.TButton")
        self.next.pack(side="right")
        self.note = tk.StringVar()
        ttk.Label(self.frame, textvariable=self.note, wraplength=850, style="Note.TLabel").pack(side="bottom", anchor="w", pady=(10, 0))
        self.content.pack(fill="both", expand=True)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)
        self.requirements()

    def resize_body(self, event):
        self.canvas.itemconfigure(self.body_window, width=event.width)
        self.wrap_labels(self.scroll_body, event.width - 42)

    def wrap_labels(self, parent, width):
        def wrap(parent):
            for child in parent.winfo_children():
                if isinstance(child, ttk.Label) and not child.cget("image"):
                    child.configure(wraplength=max(200, width))
                wrap(child)
        wrap(parent)

    def set_back_visible(self, visible):
        if visible:
            self.back.pack(side="left")
        else:
            self.back.pack_forget()

    def clear(self, title, scrollable=True):
        self.title.config(text=title)
        self.canvas.yview_moveto(0)
        for parent in (self.scroll_body, self.plain_body):
            for widget in parent.winfo_children(): widget.destroy()
        self.content.pack_forget()
        self.plain_body.pack_forget()
        self.body = self.scroll_body if scrollable else self.plain_body
        (self.content if scrollable else self.plain_body).pack(fill="both", expand=True)
        self.note.set("")
        self.next.config(state="normal")
        self.back.config(state="normal")
        self.set_back_visible(True)

    def text(self, content):
        box = tk.Text(self.body, wrap="word", height=12, font=("Segoe UI", 10), borderwidth=0)
        box.insert("1.0", content)
        box.config(state="disabled")
        box.pack(fill="both", expand=True)

    def field(self, label, name, secret=False, parent=None):
        parent = parent or self.body
        ttk.Label(parent, text=label).pack(anchor="w", pady=(7, 2))
        row = ttk.Frame(parent)
        row.pack(fill="x")
        entry = ttk.Entry(row, textvariable=self.fields[name], show="•" if secret else "")
        entry.pack(side="left", fill="x", expand=True)
        paste = configure_entry_editing(entry)
        ttk.Button(row, text="Вставить", width=9, command=paste).pack(side="right")
        if name in ("key", "site"):
            ttk.Button(row, text="Выбрать", command=lambda: self.fields[name].set(
                filedialog.askopenfilename(title="ZIP статического сайта" if name == "site" else "Закрытый SSH-ключ",
                    initialdir=str(Path.home()/".ssh") if name == "key" and (Path.home()/".ssh").is_dir() else None,
                    filetypes=[("ZIP", "*.zip")] if name == "site" else [("Все файлы", "*")]) or self.fields[name].get())).pack(side="right")
        return entry

    def requirements(self):
        if self.busy: return
        self.clear("1. Что понадобится")
        self.text(REQUIREMENTS)
        ttk.Checkbutton(self.body, text="Я подготовил сервер и понимаю, что будет установлено",
                        variable=self.agreed).pack(anchor="w", pady=10)
        self.set_back_visible(False)
        self.next.config(text="Далее", command=self.connection_page)

    def connection_page(self):
        if not self.agreed.get():
            messagebox.showinfo("Подготовка", "Подтвердите, что требования выполнены.")
            return
        self.clear("2. Доступ к серверу")
        for label, name in [("IP-адрес или имя сервера", "host"), ("SSH-порт", "port"), ("Пользователь", "user")]:
            self.field(label, name)
        ttk.Label(self.body, text="Способ входа").pack(anchor="w", pady=(8, 2))
        choices = [("Пароль сервера", "password"), ("SSH-ключ", "key"), ("SSH-agent / стандартные ключи", "auto")]
        row = ttk.Frame(self.body); row.pack(fill="x")
        for label, method in choices:
            ttk.Radiobutton(row, text=label, variable=self.auth_method, value=method,
                            command=self.credentials_page).pack(side="left", padx=(0, 14))
        self.credentials = ttk.Frame(self.body); self.credentials.pack(fill="x")
        self.credentials_page()
        ttk.Label(self.body, text="Пароль сервера — из панели VPS, не пароль админки VachaCast.\n"
                  "Пароли не сохраняются. Вставка: кнопка «Вставить», правая кнопка мыши или Ctrl+V.",
                  wraplength=740).pack(anchor="w", pady=8)
        ttk.Button(self.body, text="Открыть уже установленную админку",
                   command=lambda: self.connect(existing=True)).pack(anchor="w")
        self.next.config(text="Проверить сервер", command=self.connect)

    def credentials_page(self):
        for widget in self.credentials.winfo_children():
            widget.destroy()
        self.login_entries = []
        method = self.auth_method.get()
        if method == "password":
            entry = self.field("Пароль сервера", "password", secret=True, parent=self.credentials)
            self.login_entries.append(entry)
        elif method == "key":
            self.field("Закрытый SSH-ключ (без .pub)", "key", parent=self.credentials)
            entry = self.field("Пароль ключа, если он задан", "key_passphrase", secret=True, parent=self.credentials)
            self.login_entries.append(entry)
        else:
            ttk.Label(self.credentials, text="Используются SSH-agent и стандартные ключи.",
                      wraplength=740).pack(anchor="w", pady=8)
        if self.login_entries:
            ttk.Checkbutton(self.credentials, text="Показать пароль", variable=self.show_ssh_password,
                            command=self.toggle_ssh_password).pack(anchor="w", pady=(5, 0))
            self.toggle_ssh_password()

    def toggle_ssh_password(self):
        for entry in self.login_entries:
            entry.config(show="" if self.show_ssh_password.get() else "•")

    def confirm_host(self, hostname, key):
        answer = {}
        done = threading.Event()
        self.events.put(("question", (hostname, fingerprint(key), answer, done)))
        done.wait()
        return answer.get("accepted", False)

    def worker(self, work, success):
        if self.busy: return
        self.busy = True
        self.back_before_work = bool(self.back.winfo_manager())
        self.busy_widgets = []
        def freeze(parent):
            for widget in parent.winfo_children():
                if isinstance(widget, (ttk.Entry, ttk.Button, ttk.Checkbutton, ttk.Radiobutton)) and not widget.instate(["disabled"]):
                    self.busy_widgets.append(widget)
                    widget.state(["disabled"])
                freeze(widget)
        freeze(self.body)
        self.next.config(state="disabled")
        self.set_back_visible(False)
        def task():
            try: self.events.put(("success", (success, work())))
            except Exception as error:
                self.events.put(("error", connection_error_message(error)))
        threading.Thread(target=task, daemon=True).start()

    def thaw_fields(self):
        for widget in getattr(self, "busy_widgets", []):
            if widget.winfo_exists():
                widget.state(["!disabled"])
        self.busy_widgets = []

    def connect(self, existing=False):
        try:
            host, user = self.fields["host"].get().strip(), self.fields["user"].get().strip()
            port = validate_connection(host, self.fields["port"].get(), user)
            password, key = self.fields["password"].get(), self.fields["key"].get()
            passphrase, method = self.fields["key_passphrase"].get(), self.auth_method.get()
        except (ValueError, TypeError):
            messagebox.showerror("Доступ", "Проверьте адрес, SSH-порт и имя пользователя.")
            return
        try:
            authentication_options(password, key, passphrase, method)
        except ValueError as error:
            messagebox.showerror("Способ входа", str(error))
            return
        self.note.set("Подключение и проверка сервера…")
        def work():
            if self.connection: self.connection.close()
            self.connection = Connection(self.confirm_host, getattr(self, "confirm_changed_host", None))
            self.connection.connect(host, port, user, password, key, passphrase=passphrase, method=method)
            self.config = {"server_ips": sorted({a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}),
                           "require_public_ports": getattr(self, "require_public_ports", False)}
            return self.connection.agent("status" if existing else "check", self.config)
        self.worker(work, self.finished if existing else self.checked)

    def checked(self, report):
        self.fields["password"].set("")
        self.fields["key_passphrase"].set("")
        self.server_report = report
        self.clear("3. Результат проверки")
        lines = [report["os"], "CPU: " + str(report["cpus"]) + "; доступно RAM: " +
                 str(report["available_ram_mib"]) + " МиБ; диск: " + str(report["free_disk_gib"]) + " ГиБ",
                 "", *["• " + x for x in report["warnings"]], "", *["ОШИБКА: " + x for x in report["errors"]]]
        self.text("\n".join(lines))
        self.back.config(command=self.connection_page)
        self.next.config(text="Далее", command=self.settings_page, state="normal" if report["ok"] else "disabled")

    def settings_page(self):
        self.clear("4. Настройки новой установки")
        self.field("Домен или HTTPS-путь существующего Caddy (можно оставить пустым)", "domain")
        self.field("Создайте пароль админки: 24–256 байт UTF-8", "admin", True)
        self.field("Повторите пароль", "repeat", True)
        ttk.Button(self.body, text="Сгенерировать пароль", command=self.generate).pack(anchor="w", pady=8)
        ttk.Checkbutton(self.body, text="Показать пароль", command=self.toggle_password).pack(anchor="w")
        ttk.Label(self.body, text="Название станции и режим вещания настраиваются в админке.\n"
                  "На следующем шаге можно выбрать ZIP своего сайта. Музыки в установщике нет.",
                  wraplength=740).pack(anchor="w", pady=15)
        self.back.config(command=lambda: self.checked(self.server_report))
        self.next.config(text="Выбрать сайт", command=self.site_page)

    def site_page(self):
        self.clear("5. Сайт радиостанции")
        self.field("ZIP сайта: index.html в корне (необязательно)", "site")
        self.text("Выберите ZIP сохранённого статического сайта. Исходный ZIP не изменяется.\n\n"
                  "Для адреса вида https://radio.example/radio поддерживается автоматическая адаптация "
                  "нашего сайта VachaCast: API, MP3, HLS и обложки останутся внутри /radio.\n"
                  "Неизвестная версия плеера блокирует адаптацию.\n\n"
                  "Старые технические архивы из downloads не публикуются. "
                  "Без ZIP будет создана стартовая страница. Админка при общем домене доступна через SSH.")
        self.back.config(command=self.settings_page)
        self.next.config(text="Проверить настройки", command=self.review)

    def generate(self):
        import secrets
        value = secrets.token_urlsafe(24)
        self.fields["admin"].set(value)
        self.fields["repeat"].set(value)
        messagebox.showinfo("Пароль", "Пароль создан. Покажите его и сохраните в своём менеджере паролей.")

    def toggle_password(self):
        for row in self.body.winfo_children():
            for item in row.winfo_children():
                if isinstance(item, ttk.Entry) and item.cget("textvariable") in (
                    str(self.fields["admin"]), str(self.fields["repeat"])):
                    item.config(show="" if item.cget("show") else "•")

    def review(self):
        # The same validation is repeated on the server before any mutation.
        from remote_agent import validate_password
        try:
            password = validate_password(self.fields["admin"].get())
            if password != self.fields["repeat"].get():
                raise ValueError("Пароли не совпадают")
            self.config.update(site_support.address(self.fields["domain"].get()))
            self.config.pop("caddyfile_sha256", None)
            self.config.pop("site_sha256", None)
            site = self.fields["site"].get().strip()
            if site:
                site_support.site_members(Path(site))
                self.config["site_sha256"] = hashlib.sha256(Path(site).read_bytes()).hexdigest()
        except Exception as error:
            messagebox.showerror("Настройки", str(error))
            return
        self.note.set("Повторная проверка портов и DNS…")
        self.worker(lambda: self.connection.agent("check", self.config), self.plan)

    def plan(self, report):
        if not report["ok"]:
            self.checked(report)
            return
        self.server_report = report
        if report.get("caddyfile_sha256"):
            self.config["caddyfile_sha256"] = report["caddyfile_sha256"]
        self.public_agreed.set(False)
        self.clear("6. Подтверждение установки")
        domain = self.config.get("domain")
        site_url = self.config.get("site_url")
        publication = ("Сайт: " + site_url + "/. В /etc/caddy/Caddyfile будет добавлен только этот путь.\n"
                       "Перед изменением — закрытая копия; validate и reload без restart.\n"
                       "Прочие маршруты проверяются на неизменность. Админка — через SSH.\n") if site_url else (
                       "Будет опубликован HTTPS на https://" + domain + ", порты 80/443.\n" if domain else
                       "Внешние HTTP-порты не открываются. Админка доступна через SSH-туннель.\n")
        self.text("Будет создано /opt/vachacast и отдельный проект Docker Compose.\n\n"
                  + ("Docker уже установлен, переустановка не выполняется." if report["docker_present"]
                     else "Будут добавлены официальный репозиторий Docker, Docker Engine и Compose.")
                  + "\n\nДвижок и Icecast работают без root и с ограничениями ресурсов.\n"
                  + publication
                  + ("\nБудет импортирован выбранный ZIP сайта.\n" if self.config.get("site_sha256") else "\nБудет создана стартовая страница.\n")
                  + "Создаются пустая медиатека и проверенная копия БД.\n"
                  "После установки загрузите треки и добавьте их в ротацию.\n"
                  "До загрузки музыки отсутствие звука — штатное состояние.\n\n"
                  "При ошибке останавливаются только новые контейнеры. Данные сохраняются.\n"
                  "Загруженные системные пакеты и образы автоматически не удаляются.")
        ttk.Checkbutton(self.body, text="Подтверждаю установку по этому плану",
                        variable=self.public_agreed).pack(anchor="w", pady=8)
        self.back.config(command=self.site_page)
        self.next.config(text="Установить", command=self.install)

    def install(self):
        if not self.public_agreed.get():
            messagebox.showinfo("Подтверждение", "Подтвердите показанный план установки.")
            return
        self.config.update(admin_password=self.fields["admin"].get(), confirmed=True, install_docker=True)
        self.installing = True
        self.clear("7. Установка")
        self.progress = ttk.Progressbar(self.body, mode="indeterminate")
        self.progress.pack(fill="x", pady=20)
        self.progress.start()
        self.log = tk.Text(self.body, height=18, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True)
        self.note.set("Не закрывайте окно. Сборка окружения может занять несколько минут.")
        def work():
            manifest = json.loads(asset("release.json").read_text())
            data = asset("runtime.tar.gz").read_bytes()
            if hashlib.sha256(data).hexdigest() != manifest["runtime_sha256"]:
                raise RuntimeError("Повреждён пакет установщика")
            site = self.fields["site"].get().strip()
            if site and hashlib.sha256(Path(site).read_bytes()).hexdigest() != self.config.get("site_sha256"):
                raise RuntimeError("ZIP сайта изменился после проверки; выполните проверку заново")
            folder = self.connection.upload(site or None)
            try:
                config = {**self.config, "archive": folder + "/runtime.tar.gz", "sha256": manifest["runtime_sha256"]}
                if site:
                    config["site_archive"] = folder + "/site.zip"
                return self.connection.agent("install", config, lambda item: self.events.put(("stage", item)))
            finally:
                self.connection.remove_upload(folder)
                self.config.pop("admin_password", None)
        self.worker(work, self.finished)

    def finished(self, result):
        self.installing = False
        self.fields["admin"].set("")
        self.fields["repeat"].set("")
        if result.get("status") != "ready":
            raise RuntimeError("Установка не завершена. Повторная установка поверх данных запрещена.")
        self.result = result
        self.clear("Готово — VachaCast установлен")
        self.text("Админка готова. Медиатека новой установки пуста.\n\n"
                  "1. Загрузите MP3/FLAC и добавьте музыку в основную ротацию.\n"
                  "2. Настройте название станции и расписание.\n"
                  + ("3. Выбранный сайт импортирован.\n\n" if result.get("site_imported") else
                     "3. Собственный сайт можно разместить в /opt/vachacast/site.\n\n")
                  +
                  "Стартовая резервная копия БД проверена; она не заменяет регулярные копии музыки.\n"
                  "При включении HLS первоначальный запас накапливается около 10 минут.\n\n"
                  + ("Адрес: " + result["admin_url"] if result.get("domain") else
                     "Откройте админку кнопкой ниже. Пока окно открыто, работает SSH-туннель.\n"
                     "В следующий раз запустите установщик → «Открыть уже установленную админку»."))
        if result.get("site_url"):
            ttk.Button(self.body, text="Открыть сайт", command=lambda: webbrowser.open(result["site_url"] + "/")).pack(anchor="w", pady=8)
        self.set_back_visible(False)
        self.next.config(text="Открыть админку", command=self.open_admin)

    def open_admin(self):
        if self.result.get("domain"):
            webbrowser.open(self.result["admin_url"])
        else:
            if self.tunnel is None:
                self.tunnel = start_tunnel(self.connection.client.get_transport())
            webbrowser.open("http://127.0.0.1:" + str(self.tunnel.server_address[1]) + "/admin/")

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "question":
                    host, fp, answer, done = value
                    answer["accepted"] = messagebox.askyesno("Ключ SSH-сервера",
                        host + "\n\n" + fp + "\n\nЭто проверка, что мастер подключился именно к вашему серверу. "
                        "Сверьте этот отпечаток с SSH-ключом в панели хостинга или его веб-консоли. "
                        "Если отпечаток совпадает, нажмите «Да». Если проверить не удалось — «Нет».")
                    done.set()
                elif kind == "server_changed":
                    host, answer, done = value
                    try:
                        answer["accepted"] = self.ask_changed_server(host)
                    finally:
                        done.set()
                elif kind == "success":
                    self.busy = False
                    self.thaw_fields()
                    self.note.set("")
                    self.next.config(state="normal")
                    self.back.config(state="normal")
                    self.set_back_visible(self.back_before_work)
                    callback, result = value
                    try:
                        callback(result)
                    except Exception:
                        self.events.put(("error", "Не удалось подтвердить готовность установки."))
                elif kind == "error":
                    self.busy = False
                    self.thaw_fields()
                    self.note.set("")
                    self.next.config(state="normal")
                    self.back.config(state="normal")
                    if hasattr(self, "progress"): self.progress.stop()
                    messagebox.showerror("Операция не завершена", value +
                        ("\nПереподключитесь и выберите «Открыть уже установленную админку», чтобы проверить результат."
                         if self.installing else ""))
                    self.installing = False
                    self.fields["admin"].set("")
                    self.fields["repeat"].set("")
                    self.config.pop("admin_password", None)
                    self.next.config(state="normal", text="К подключению", command=self.connection_page)
                    self.set_back_visible(False)
                elif kind == "stage" and hasattr(self, "log"):
                    self.log.config(state="normal")
                    self.log.insert("end", value.get("message", "") + "\n")
                    self.log.see("end")
                    self.log.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def close(self):
        if self.busy and self.installing:
            messagebox.showinfo("Идёт операция", "Дождитесь окончания текущего шага. При обрыве связи можно проверить результат повторным подключением.")
            return
        if self.tunnel:
            self.tunnel.shutdown()
            self.tunnel.server_close()
        if self.connection: self.connection.close()
        self.root.destroy()

def configure_dpi():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass

def main():
    configure_dpi()
    if "--version" in sys.argv:
        print("VachaCast Setup 0.4.1")
        return
    root = tk.Tk()
    if "--advanced" in sys.argv:
        Wizard(root)
    else:
        from simple_wizard import SimpleWizard
        SimpleWizard(root)
    root.mainloop()

if __name__ == "__main__":
    main()
