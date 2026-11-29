"""Plain-language setup validation; stdlib only, also sent over SSH."""
import ipaddress
import socket
from urllib.parse import urlsplit
import site_support

def radio_domain(value):
    value = value.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("В адресе есть лишние символы. Введите только домен, например radio.example.org")
    if "://" in value:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.netloc != url.hostname:
            raise ValueError("Введите домен без логина и номера порта")
        if url.path not in ("", "/") or url.query or url.fragment:
            raise ValueError("Для новой установки нужен только домен, без пути после имени")
        value = url.hostname
    if not value:
        raise ValueError("Введите купленный домен или адрес поддомена")
    name = site_support.hostname(value)
    if name.rsplit(".", 1)[-1] in {"local", "localhost", "invalid", "test", "internal"}:
        raise ValueError("Для сайта нужен публичный домен, купленный у регистратора")
    return name

def resolve_addresses(domain, timeout=8):
    # The remote agent runs in the main thread on supported Linux VPS systems.
    import signal
    import threading
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        return socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)
    previous = signal.getsignal(signal.SIGALRM)
    def expired(*_args):raise TimeoutError("DNS response deadline")
    signal.signal(signal.SIGALRM, expired)
    old_timer = signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        return socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if old_timer[0]:signal.setitimer(signal.ITIMER_REAL, *old_timer)

def dns_report(domain, expected_ips):
    domain = radio_domain(domain)
    expected = {str(ipaddress.ip_address(value)) for value in expected_ips}
    if not expected:
        raise ValueError("Сначала подключитесь к серверу")
    try:
        found = sorted({str(ipaddress.ip_address(row[4][0])) for row in
                        resolve_addresses(domain)})
    except TimeoutError:
        return {"ok": False, "state": "timeout", "domain": domain, "expected": sorted(expected),
                "ipv4": [], "ipv6": [], "foreign": [],
                "message": "Сервер не дождался ответа DNS.",
                "help": "Нажмите «Проверить ещё раз». Записи домена пока менять не нужно."}
    except socket.gaierror:
        found = []
    matching = [value for value in found if value in expected]
    foreign = [value for value in found if value not in expected]
    ipv4 = [value for value in found if ipaddress.ip_address(value).version == 4]
    ipv6 = [value for value in found if ipaddress.ip_address(value).version == 6]
    if not found:
        state = "missing"
        message = "Домен пока не направлен на сервер."
        help_text = "Добавьте DNS-запись из подсказки ниже. Если уже добавили, дождитесь обновления DNS и нажмите «Проверить ещё раз»."
    elif foreign:
        state = "wrong_address"
        message = "Домен ведёт на другой адрес."
        help_text = "Исправьте A/AAAA для этого адреса. Удалите старые адреса и временно отключите DNS-прокси, если он включён."
    elif matching:
        state = "ready"
        message = "Домен направлен на ваш сервер."
        help_text = "Можно продолжать. HTTPS установщик настроит автоматически."
    else:
        state = "unavailable"
        message = "Не удалось проверить домен."
        help_text = "Проверьте DNS-записи в панели, где управляется домен."
    return {"ok": state == "ready", "state": state, "domain": domain, "expected": sorted(expected),
            "ipv4": ipv4, "ipv6": ipv6, "foreign": foreign, "message": message, "help": help_text}

def password_help(value):
    size = len(value.encode("utf-8"))
    if not 24 <= size <= 256 or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in value):
        raise ValueError("Нажмите «Создать надёжный пароль» или задайте свой: от 24 латинских букв, цифр и знаков")
    return value
