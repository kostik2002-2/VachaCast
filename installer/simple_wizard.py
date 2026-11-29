"""Default first-install flow: server, domain/DNS, admin access, review, install."""
import secrets
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
import webbrowser
import wizard
from setup_helpers import radio_domain, password_help

class FingerprintDialog(simpledialog.Dialog):
    def __init__(self, parent, command, observed):
        self.command = command
        self.observed = observed
        super().__init__(parent, title="Проверка сервера после переустановки")
    def body(self, master):
        ttk.Label(master, text="Откройте веб-консоль сервера в панели хостинга.\n"
                  "Выполните команду и скопируйте из результата значение SHA256:…",
                  wraplength=640).pack(anchor="w", pady=8)
        command = ttk.Entry(master, width=72)
        command.insert(0, self.command)
        command.config(state="readonly")
        wizard.configure_entry_editing(command)
        command.pack(fill="x", pady=4)
        def copy_command():
            master.clipboard_clear()
            master.clipboard_append(self.command)
            master.update_idletasks()
        ttk.Button(master, text="Скопировать команду", command=copy_command).pack(anchor="w", pady=5)
        ttk.Label(master, text="Отпечаток из консоли хостинга:").pack(anchor="w", pady=(12, 3))
        row = ttk.Frame(master); row.pack(fill="x")
        self.entry = ttk.Entry(row, width=64)
        self.entry.pack(side="left", expand=True, fill="x")
        paste = wizard.configure_entry_editing(self.entry)
        ttk.Button(row, text="Вставить", command=paste).pack(side="right")
        ttk.Label(master, text="Полученный по сети ключ: " + self.observed +
                  "\nНе копируйте его в поле: подтверждение берётся из консоли хостинга.",
                  wraplength=640).pack(anchor="w", pady=10)
        return self.entry
    def apply(self):
        self.result = self.entry.get()

class SimpleWizard(wizard.Wizard):
    def __init__(self, root):
        self.connection_options = False
        self.require_public_ports = True
        self.domain_checked = None
        self.dns_state = None
        self.saved_password = tk.BooleanVar(master=root)
        self.show_admin = tk.BooleanVar(master=root)
        self.site_choice = tk.StringVar(master=root, value="default")
        super().__init__(root)
        root.title("VachaCast 0.4.1 — простая установка")
        root.minsize(730, 610)
        self.fields["admin"].trace_add("write", lambda *_: self.saved_password.set(False))

    def confirm_host(self, hostname, key):
        # Trust on first use in the simple flow; pins are retained for later visits.
        return True

    def confirm_changed_host(self, hostname, previous, current):
        answer = {}
        done = threading.Event()
        self.events.put(("server_changed", (hostname, answer, done)))
        done.wait()
        return answer.get("accepted", False)

    def ask_changed_server(self, hostname):
        return messagebox.askyesno("Вы переустанавливали сервер?",
            "Сервер по адресу " + hostname + " изменился.\n\n"
            "Если вы переустановили Ubuntu или заменили VPS, нажмите «Да», чтобы продолжить.\n\n"
            "Если вы этого не делали, нажмите «Нет» и уточните ситуацию у хостинга.",
            default="no", parent=self.root)

    def paragraph(self, text):
        style = "Note.TLabel" if self.body is self.plain_body else "TLabel"
        label = ttk.Label(self.body, text=text, wraplength=750, justify="left", style=style)
        label.pack(anchor="w", pady=(5, 10))
        return label

    def requirements(self):
        if getattr(self, "busy", False):
            return
        self.clear("Настроим ваше радио", scrollable=False)
        self.paragraph("У вас есть новый сервер и домен? Мастер подключит сервер, установит радио, "
                       "настроит защищённый сайт и проверит результат.")
        self.paragraph("Подготовьте:\n"
                       "• IP и пароль сервера из панели хостинга;\n"
                       "• доступ к DNS-настройкам купленного домена;\n"
                       "• сервер с Ubuntu 22.04 / 24.04 / 26.04, от 2 ГБ памяти и 12 ГиБ свободного места, плюс музыка.\n"
                       "Рекомендуем Ubuntu 24.04 LTS и 2 ядра. Подходящий Debian 12/13 тоже проверяется.")
        self.paragraph("На сервере не должно быть другого сайта или радио. Установщик проверит это "
                       "и не станет удалять существующие программы. Музыку вы загрузите после установки.")
        self.style.configure("Home.TCheckbutton", background="#f3f6fb")
        ttk.Checkbutton(self.body, text="Новый сервер и доступ к домену подготовлены",
                        variable=self.agreed, style="Home.TCheckbutton").pack(anchor="w", pady=10)
        self.set_back_visible(False)
        self.next.config(text="Начать", command=self.connection_page)

    def connection_page(self):
        if not self.agreed.get():
            messagebox.showinfo("Подготовка", "Подтвердите, что сервер и доступ к домену подготовлены.")
            return
        self.clear("1 из 5. Подключим сервер")
        self.paragraph("Скопируйте IP и пароль из панели, где купили сервер. Это доступ к Ubuntu, "
                       "а пароль для управления радио мы создадим позже.")
        self.field("IP сервера", "host")
        if self.connection_options:
            self.field("Пользователь из панели хостинга", "user")
            self.field("SSH-порт из панели хостинга", "port")
            row = ttk.Frame(self.body); row.pack(fill="x", pady=8)
            for label, method in [("Пароль сервера", "password"), ("SSH-ключ", "key"), ("SSH-agent", "auto")]:
                ttk.Radiobutton(row, text=label, variable=self.auth_method, value=method,
                                command=self.credentials_page).pack(side="left", padx=(0, 14))
        self.credentials = ttk.Frame(self.body); self.credentials.pack(fill="x")
        self.credentials_page()
        ttk.Button(self.body, text="Дополнительные параметры подключения",
                   command=self.toggle_connection_options).pack(anchor="w", pady=8)
        if self.connection_options:
            ttk.Button(self.body, text="Техническая проверка сервера (для специалистов)",
                       command=self.reinstalled_host).pack(anchor="w", pady=4)
        self.paragraph("Обычно пользователь — root, порт — 22. Если провайдер указал другие данные, "
                       "откройте дополнительные параметры выше.")
        ttk.Button(self.body, text="Уже установлено? Открыть управление радио",
                   command=lambda: self.connect(existing=True)).pack(anchor="w", pady=3)
        self.back.config(command=self.requirements)
        self.next.config(text="Подключиться и проверить", command=self.connect)

    def toggle_connection_options(self):
        self.connection_options = not self.connection_options
        if not self.connection_options:
            self.auth_method.set("password")
        self.connection_page()

    def reinstalled_host(self):
        try:
            host = self.fields["host"].get().strip()
            port = wizard.validate_connection(host, self.fields["port"].get(), self.fields["user"].get())
        except (ValueError, TypeError):
            messagebox.showerror("Сервер", "Введите IP и порт сервера"); return
        def found(key):
            kind = {"ssh-ed25519": "ed25519", "ssh-rsa": "rsa"}.get(key.get_name(), "ecdsa")
            expected = FingerprintDialog(self.root,
                "ssh-keygen -lf /etc/ssh/ssh_host_" + kind + "_key.pub",
                wizard.fingerprint(key)).result
            if expected is None:
                return
            try:
                wizard.trust_reinstalled_host(host, port, key, expected)
            except ValueError as error:
                messagebox.showerror("Проверка ключа", str(error)); return
            messagebox.showinfo("Ключ проверен", "Новый ключ совпал и сохранён. Теперь можно подключиться.")
        self.worker(lambda: wizard.probe_host_key(host, port), found)

    def checked(self, report):
        self.fields["password"].set("")
        self.fields["key_passphrase"].set("")
        self.server_report = report
        self.clear("Сервер подходит" if report["ok"] else "Нужно подготовить сервер")
        if report["ok"]:
            self.paragraph("Подключение успешно. Места и памяти достаточно, нужные порты свободны. "
                           "Установщик сам подготовит необходимые программы.")
            self.paragraph(report["os"] + "\nДоступно памяти: " + str(report["available_ram_mib"]) +
                           " МиБ; свободно места: " + str(report["free_disk_gib"]) + " ГиБ.")
        else:
            self.text("\n\n".join(report["errors"]))
        if report["warnings"]:
            self.paragraph("\n".join(report["warnings"]))
        self.back.config(command=self.connection_page)
        self.next.config(text="Настроить домен", command=self.settings_page,
                         state="normal" if report["ok"] else "disabled")

    def settings_page(self):
        self.clear("2 из 5. Подключим домен")
        self.paragraph("Введите адрес будущего радио. Например, example.org или radio.example.org. "
                       "Сайт будет работать по этому адресу.")
        self.field("Домен или адрес поддомена", "domain")
        self.dns_info = ttk.Frame(self.body); self.dns_info.pack(fill="both", expand=True, pady=10)
        self.render_dns()
        self.back.config(command=lambda: self.checked(self.server_report))
        self.next.config(text="Проверить домен", command=self.check_domain)
        self.fields["domain"].trace_add("write", self.domain_changed) if not getattr(self, "_domain_trace", False) else None
        self._domain_trace = True

    def domain_changed(self, *_args):
        self.domain_checked = None
        self.dns_state = None
        if hasattr(self, "dns_info") and self.dns_info.winfo_exists():
            self.render_dns()
            self.next.config(text="Проверить домен", command=self.check_domain)

    def render_dns(self):
        for widget in self.dns_info.winfo_children():
            widget.destroy()
        ip = self.fields["host"].get().strip()
        state = self.dns_state
        if state:
            ttk.Label(self.dns_info, text=state["message"], font=("Segoe UI", 11, "bold"),
                      wraplength=740).pack(anchor="w", pady=(0, 6))
            ttk.Label(self.dns_info, text=state["help"], wraplength=740).pack(anchor="w", pady=(0, 10))
        ttk.Label(self.dns_info, text="В панели управления доменом откройте «DNS» и добавьте запись:",
                  wraplength=740).pack(anchor="w")
        row = ttk.Frame(self.dns_info); row.pack(fill="x", pady=8)
        record_type = "AAAA" if ":" in ip else "A"
        ttk.Label(row, text="Тип: " + record_type + "     Имя: @     Значение: " + ip).pack(side="left")
        ttk.Button(row, text="Скопировать IP", command=lambda: self.copy_text(ip)).pack(side="right")
        ttk.Label(self.dns_info, text="Для самого купленного домена имя — @ или пустое поле. "
                  "Для поддомена radio.example.org в зоне example.org имя — radio. "
                  "TTL оставьте по умолчанию.\n"
                  "Уберите старые A/AAAA для этого адреса. Если есть режим DNS-прокси, временно выключите его. "
                  "Изменения DNS могут появиться не сразу: возвращайтесь сюда и проверяйте повторно.\n"
                   "В панели сервера разрешите входящие TCP-порты 80 и 443: они нужны для сайта и HTTPS.",
                  wraplength=740).pack(anchor="w", pady=(0, 10))
        if state and (state["ipv4"] or state["ipv6"]):
            ttk.Label(self.dns_info, text="Сейчас DNS возвращает: " + ", ".join(state["ipv4"] + state["ipv6"]),
                      wraplength=740).pack(anchor="w")
        if state and state["ok"]:
            ttk.Button(self.dns_info, text="Проверить ещё раз", command=self.check_domain).pack(anchor="w", pady=8)

    def copy_text(self, value):
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update_idletasks()

    def check_domain(self):
        try:
            domain = radio_domain(self.fields["domain"].get())
        except ValueError as error:
            messagebox.showerror("Адрес радио", str(error)); return
        self.note.set("Проверяем адрес с сервера — не более 25 секунд…")
        def done(report):
            self.dns_state = report
            self.domain_checked = domain if report["ok"] else None
            self.render_dns()
            self.next.config(text="Создать доступ к радио" if report["ok"] else "Проверить ещё раз",
                             command=self.access_page if report["ok"] else self.check_domain)
        self.worker(lambda: self.connection.agent("dns", {**self.config, "domain": domain, "site_url": ""}), done)

    def access_page(self):
        try:
            domain = radio_domain(self.fields["domain"].get())
            if domain != self.domain_checked:
                raise ValueError("Сначала проверьте домен")
        except ValueError as error:
            messagebox.showerror("Домен", str(error)); return
        self.config.update(domain=domain, site_url="", site_prefix="")
        self.clear("3 из 5. Доступ к управлению радио")
        self.paragraph("Создадим отдельный пароль админки VachaCast. Пароль Ubuntu больше не понадобится "
                       "для ежедневного управления радио.")
        if not self.fields["admin"].get():
            self.new_admin_password()
        self.field("Пароль админки VachaCast", "admin", secret=True)
        row = ttk.Frame(self.body); row.pack(fill="x", pady=8)
        ttk.Button(row, text="Создать надёжный пароль", command=self.new_admin_password).pack(side="left")
        ttk.Button(row, text="Скопировать пароль", command=lambda: self.copy_text(self.fields["admin"].get())).pack(side="left", padx=8)
        ttk.Checkbutton(row, text="Показать", variable=self.show_admin, command=self.toggle_admin).pack(side="left")
        self.paragraph("Мастер уже создал длинный пароль. Скопируйте его и сохраните в менеджере паролей. "
                       "Можно вписать свой — от 24 латинских букв, цифр и знаков.")
        ttk.Checkbutton(self.body, text="Я сохранил пароль админки", variable=self.saved_password).pack(anchor="w", pady=8)
        self.paragraph("Сайт создаётся автоматически: после загрузки музыки его можно слушать по вашему домену. "
                       "Если у вас есть готовый сайт, его можно импортировать на следующем шаге.")
        self.back.config(command=self.settings_page)
        self.next.config(text="Продолжить", command=self.site_page)
        self.toggle_admin()

    def new_admin_password(self):
        value = secrets.token_urlsafe(24)
        self.fields["admin"].set(value)
        self.fields["repeat"].set(value)
        self.saved_password.set(False)

    def toggle_admin(self):
        for row in self.body.winfo_children():
            for item in row.winfo_children():
                if isinstance(item, ttk.Entry) and item.cget("textvariable") == str(self.fields["admin"]):
                    item.config(show="" if self.show_admin.get() else "•")

    def site_page(self):
        try:
            password_help(self.fields["admin"].get())
            if not self.saved_password.get():
                raise ValueError("Скопируйте и сохраните пароль админки, затем отметьте это флажком")
        except ValueError as error:
            messagebox.showerror("Доступ к радио", str(error)); return
        self.fields["repeat"].set(self.fields["admin"].get())
        self.clear("4 из 5. Сайт радиостанции")
        self.paragraph("По умолчанию мастер создаст готовый сайт с плеером. "
                       "После установки останется загрузить треки и добавить их в основную ротацию.")
        ttk.Radiobutton(self.body, text="Создать готовый сайт с плеером", value="default",
                        variable=self.site_choice, command=self.site_changed).pack(anchor="w", pady=5)
        ttk.Radiobutton(self.body, text="У меня есть сайт в ZIP — импортировать его", value="zip",
                        variable=self.site_choice, command=self.site_changed).pack(anchor="w", pady=5)
        self.site_options = ttk.Frame(self.body); self.site_options.pack(fill="x", pady=8)
        self.site_changed()
        self.back.config(command=self.access_page)
        self.next.config(text="Проверить и установить", command=self.review)

    def site_changed(self):
        for widget in self.site_options.winfo_children():
            widget.destroy()
        if self.site_choice.get() == "zip":
            self.field("ZIP сайта (index.html в корне)", "site", parent=self.site_options)
        else:
            ttk.Label(self.site_options, text="Файлы сайта выбирать не нужно.",
                      wraplength=740).pack(anchor="w")

    def review(self):
        try:
            domain = radio_domain(self.fields["domain"].get())
            if domain != self.domain_checked:
                raise ValueError("Проверьте домен перед установкой")
            self.fields["domain"].set(domain)
            self.domain_checked = domain
            password_help(self.fields["admin"].get())
            if not self.saved_password.get():
                raise ValueError("Сохраните пароль админки и подтвердите это")
            self.fields["repeat"].set(self.fields["admin"].get())
        except ValueError as error:
            messagebox.showerror("Настройки", str(error)); return
        if self.site_choice.get() == "default":
            self.fields["site"].set("")
        elif not self.fields["site"].get().strip():
            messagebox.showerror("Сайт", "Выберите ZIP сайта или готовый сайт с плеером"); return
        self.config["simple_setup"] = True
        super().review()

    def plan(self, report):
        if not report["ok"]:
            self.checked(report); return
        self.server_report = report
        self.public_agreed.set(False)
        self.clear("5 из 5. Всё готово к установке")
        domain = self.config["domain"]
        self.paragraph("Радио и сайт: https://" + domain + "/\nУправление: https://" + domain + "/admin/")
        self.paragraph("Мастер установит необходимые программы, создаст пустую медиатеку и сайт, "
                       "настроит HTTPS и проверит вход в управление. "
                       "Ваш компьютер не должен постоянно работать: радио будет жить на сервере.")
        self.paragraph("Существующие сайты и данные не удаляются. Если сервер перестал подходить, "
                       "установка остановится. При неуспехе сохранятся данные и сведения для восстановления.")
        ttk.Checkbutton(self.body, text="Установить радио на этот сервер",
                        variable=self.public_agreed).pack(anchor="w", pady=12)
        self.back.config(command=self.site_page)
        self.next.config(text="Установить VachaCast", command=self.install)

    def finished(self, result):
        self.installing = False
        if result.get("status") != "ready":
            raise RuntimeError("Установка не завершена. Проверьте результат через подключение к серверу.")
        self.fields["admin"].set(""); self.fields["repeat"].set("")
        self.result = result
        self.clear("Готово! Ваше радио установлено")
        self.paragraph("Управление: " + result["admin_url"] + "\nСайт: " + result.get("site_url", "") + "/")
        self.paragraph("1. Откройте управление и войдите сохранённым паролем.\n"
                       "2. Загрузите MP3 или FLAC.\n"
                       "3. Выберите загруженные треки и перенесите их в «Основную ротацию».\n"
                       "4. Откройте сайт — радио готово к прослушиванию.")
        self.paragraph("Основная ротация включена по умолчанию. Для первого трека не нужны другие плейлисты. "
                       "HLS при первом включении накапливает запас около 10 минут.")
        if result.get("domain"):
            self.paragraph("Управление откроется в браузере. Это окно закроется через 3 секунды.")
            self.open_admin()
            self.auto_close_timer = self.root.after(3000, self.close)
        else:
            self.paragraph("Пока используете SSH-доступ, держите это окно открытым.")
        if result.get("site_url"):
            ttk.Button(self.body, text="Открыть сайт", command=lambda: webbrowser.open(result["site_url"] + "/")).pack(anchor="w", pady=8)
        self.set_back_visible(False)
        self.next.config(text="Открыть управление радио", command=self.open_admin)
