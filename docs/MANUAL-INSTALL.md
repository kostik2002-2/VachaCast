# Установка VachaCast вручную, без Windows-мастера

Инструкция для **нового отдельного VPS с Ubuntu 24.04 LTS x86-64**. Подключайтесь по SSH из терминала Windows/macOS/Linux. Команды ниже выполняются на сервере от root. На компьютере не нужен установщик VachaCast.

Рекомендуем 2 vCPU и от 2 ГБ RAM; перед началом — 1,5 ГиБ доступной памяти и 12 ГиБ свободного места плюс музыка/копии. Для существующего сайта или радио используйте отдельный сервер: эти команды не предназначены для установки поверх работающей станции.

## 1. Сервер и домен

В терминале компьютера выполните `ssh root@IP_ВАШЕГО_СЕРВЕРА`. При первом подключении проверьте сервер средствами вашего хостинга.

У регистратора создайте A-запись домена или поддомена на IPv4 сервера. AAAA добавляйте только при настроенном IPv6 этого же VPS. Уберите старые несовпадающие записи и временно отключите DNS-прокси. Разрешите входящие TCP 22 (SSH), 80 и 443 в панели VPS.

В командах настройки замените `radio.example.org` на свой домен. Адрес сайта будет в корне домена; админка — `/admin/`.

## 2. Установите Docker из официального репозитория

Эти команды закреплены за Ubuntu 24.04 (`noble`). Для другой ОС используйте [официальную инструкцию Docker](https://docs.docker.com/engine/install/ubuntu/).

Сначала проверьте ОС и свободные порты:
```sh
cat /etc/os-release
free -h
df -h /
ss -lntp
```

Если на 80/443 или 18880/18881 уже работают другие службы, остановитесь и выберите отдельный VPS. Не удаляйте их ради этой инструкции.

```sh
apt-get update
apt-get install -y ca-certificates curl gnupg python3 openssl
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
```

Добавьте репозиторий:
```sh
cat > /etc/apt/sources.list.d/docker.sources <<'EOF'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
EOF
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
docker compose version
```

Нужен Docker Compose **2.30 или новее**: секреты передаются через `env_file.format: raw`. Не заменяйте конфигурацию на обычную интерполяцию паролей.

## 3. Скачайте готовый серверный архив

Движок уже собран для Linux x86-64 musl. Rust на VPS не требуется.

```sh
mkdir /root/vachacast-download
cd /root/vachacast-download
curl -fLO https://github.com/kostik2002-2/VachaCast/releases/download/v0.8.24/VachaCast-0.8.24-linux-x86_64.tar.gz
curl -fLO https://github.com/kostik2002-2/VachaCast/releases/download/v0.8.24/INSTALL-SHA256SUMS.txt
sha256sum --check --ignore-missing INSTALL-SHA256SUMS.txt
```

Продолжайте только если для серверного архива показано `OK`. Если каталог загрузки уже существует, используйте новый пустой каталог. Не перезаписывайте старые файлы вслепую.

```sh
mkdir /opt/vachacast
tar -xzf VachaCast-0.8.24-linux-x86_64.tar.gz --no-same-owner -C /opt/vachacast
cd /opt/vachacast
```

Если `/opt/vachacast` уже существует, остановитесь: это может быть другая или незавершённая установка. Сохраните нужные данные и разберите причину отдельно.

## 4. Подготовьте конфигурацию

```sh
docker pull caddy:2
python3 tools/configure_server.py --domain radio.example.org
```

Утилита попросит дважды ввести новый пароль админки: 24–256 байт UTF-8. Используйте менеджер паролей; пароль не передаётся в аргументах команд и не печатается. Это отдельный пароль, не пароль Ubuntu.

Утилита только создаёт конфигурацию: случайные служебные секреты, закрытые файлы, Compose, готовый сайт и директории данных. Пакеты не устанавливает, контейнеры не запускает, существующие данные не перезаписывает. Используется свободная частная подсеть Docker. Digest загруженного официального Caddy фиксируется в Compose.

## 5. Соберите окружение и запустите

```sh
docker compose -p vachacast -f compose.json config --quiet
docker compose -p vachacast -f compose.json build --pull engine
docker compose -p vachacast -f compose.json up -d --wait --wait-timeout 180
docker compose -p vachacast -f compose.json ps
```

Первая сборка скачивает Debian-пакеты FFmpeg и Icecast. Движок Rust повторно не компилируется. Не закрывайте SSH до завершения шага.

Проверьте API:
```sh
curl -fsS http://127.0.0.1:18880/api/status
curl -fsS https://radio.example.org/api/status
```

Выдача HTTPS-сертификата требует правильного DNS, открытых 80/443 и доступного центра сертификации. Контейнер может запуститься раньше готовности HTTPS; повторите последнюю проверку спустя несколько секунд. Если ошибка сохраняется:
```sh
docker compose -p vachacast -f compose.json logs --tail=80 https
```
Не публикуйте полный вывод конфигурации или окружения контейнеров: там есть пароли.

В пустой медиатеке `is_online: false` — ожидаемое состояние. Для пустой установки проверяйте `/api/status`, а не требуйте готового звука от `/healthz`.

## 6. Подключите обновления и сделайте начальную копию БД

После запуска подключите проверку подписанных обновлений:

```sh
python3 updater/install.py --root /opt/vachacast --public-key /opt/vachacast/updater/release-public.pem --current-version 0.8.24 --project vachacast --enable-timer
```

Команда не перезапускает эфир. Новые версии устанавливаются только по кнопке
в админке; см. [UPDATES.md](UPDATES.md). Для работы нужен OpenSSL с Ed25519.

```sh
docker compose -p vachacast -f compose.json exec -T engine vachacast-engine backup /data/install-baseline.sqlite3
```

Файл назначения должен отсутствовать. Команда проверяет целостность SQLite; эта начальная копия не содержит будущую музыку. Настройте регулярные копии по [BACKUP.md](BACKUP.md).

## 7. Загрузите музыку

Откройте `https://ваш-домен/admin/`, войдите созданным паролем, загрузите MP3/FLAC и перенесите треки в **«Основную ротацию»**. Она уже активна, дополнительный плейлист для первой песни не нужен. Название и описание станции задаются в настройках.

Готовый сайт находится в `/opt/vachacast/site/`. Для собственного сайта заменяйте только статические файлы этой папки, сохраняя работу API/потока; не копируйте туда .env, БД, архивы или серверные программы. Сайт конкретного владельца не входит в релиз.

HLS впервые накапливает запас около 10 минут. Подключение слушателя к уже готовому потоку не требует ждать ещё 10 минут. Режим и расписание настраиваются в админке.

## Остановка и незавершённая установка

Остановить только своё радио:
```sh
cd /opt/vachacast
docker compose -p vachacast -f compose.json stop
```

Это прерывает вещание, но сохраняет данные. Не запускайте настройку поверх существующей базы и не используйте массовый `docker system prune`. После ошибки изучите состояние своего проекта и сохраните данные; автоматической очистки нет. Для обновления и отката см. [UPDATE.md](UPDATE.md).

## Что опубликовано и что проверено

В архиве нет музыки, базы, паролей или Docker-образов. В него входят движок, Dockerfile, конфигурационные модули, готовый сайт и лицензии Rust-зависимостей. Версии Debian-пакетов определяются при сборке образа на вашем VPS.

Проверка ручной конфигурации и изолированного запуска описана в [RELEASE-0.8.24.md](RELEASE-0.8.24.md). Публичный ACME, конкретный firewall провайдера и все устройства пользователя этим локальным тестом не воспроизводятся.
