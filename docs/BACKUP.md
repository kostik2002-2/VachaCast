# Backup, restore and migration

## Восстановление на чистой Ubuntu с 0.8.33

В полном архиве формата 2 хранятся исполняемый файл именно запущенного движка, выбранные файлы стандартного окружения Linux x86-64, программы обновления и публичный ключ проверки подписи. Каталог runtime не устанавливается в сайт или данные. При создании архива потребуется дополнительное место на сервере для системных файлов и движка. Доступ к Docker из рабочего контейнера не требуется.

Для нового сервера используйте собственную доверенную копию. В ней есть исполняемый код. Проверка целостности архива не заменяет проверку его происхождения. Архив не зашифрован.

1. Загрузите VachaCast.tar по SFTP в /root нового Ubuntu 24.04 x86-64 с Python 3 и GNU tar. Нужен запас места на распаковку и сборку образа. Каталог /opt/vachacast и проект Docker vachacast должны отсутствовать.
2. Выполните в /root под root следующую команду.

```sh
tar --occurrence=1 -xOf VachaCast.tar restore.py | python3 -I - VachaCast.tar --new
```

3. При отсутствии Docker будут установлены пакеты из репозиториев Ubuntu. Для этого нужен интернет. Если уже установлены Docker, Compose v2 и поддержка сборки, движок и окружение берутся из архива без загрузки базового образа. Процедура не предназначена для произвольных сторонних образов.
4. После запуска подключитесь к серверу с компьютера командой `ssh -L 18880:127.0.0.1:18880 root@АДРЕС_СЕРВЕРА`. Откройте http://127.0.0.1:18880/admin. Если пароль не был задан через админку, новый пароль лежит в /opt/vachacast/private/runtime.env. Проверьте эфир и расписание, настройте домен, обратный прокси, HTTPS и защищённые cookie. Для подписанных обновлений нужны systemd и OpenSSL. Внешние службы и выдача лимитов по-прежнему требуют сети.

## Перенос на установленную пустую станцию с 0.8.31

1. В настройках выберите «Скачать полную копию». Дождитесь окончания загрузки. С версии 0.8.32 в начале архива лежат `ВОССТАНОВЛЕНИЕ.txt` с версией и датой по Москве и `restore.py`. Откройте архив и извлеките только эти два файла. Сохраните сам архив без изменений. Для копии версии 0.8.31 скачайте `restore.py` из раздела «Как перенести станцию» этой версии. На время подготовки не меняйте файлы вручную. Архив содержит музыку, джинглы, обложки, корзину, базу, пакеты расширений, каталог отчётов и публичные файлы сайта. Он содержит данные станции и проверочное значение пароля. Архив не зашифрован. Храните его отдельно от сервера в защищённом месте.
2. Установите на новый Linux-сервер пустую станцию той же версии со штатным Docker Compose. Дождитесь запуска. Сохраните текущие настройки нового сервера. Передайте архив и проверенный скрипт по защищённому соединению в закрытый каталог вне сайта. Не запускайте чужой скрипт и используйте только собственные доверенные архивы. Контрольные суммы выявляют повреждение, но не подтверждают автора.
3. Для проверки без установки выполните `python3 restore.py VachaCast.tar`. Для установки на **новом** сервере выполните от root `python3 restore.py VachaCast.tar --install`. Проверка входит в установку. Требуется свободное место под распакованную копию. По умолчанию используется /opt/vachacast, другой каталог задаётся через --root. Скрипт проверяет контрольные суммы, базу и ссылки на медиа. При обнаружении треков в целевой базе установка отменяется. После проверки скрипт останавливает целевой движок, меняет каталоги data и site, запускает движок и проверяет его состояние. Старые каталоги остаются в before-restore-*. При ошибке запуска скрипт пытается вернуть их на место.
4. Проверьте пароль, расписание, паузу, эфир, сайт и отчёты до переноса домена. При необходимости повторно подключите автозаполнение. Настройки хоста, секреты окружения, ключ доступа, TLS, временные файлы и буфер HLS не переносятся. Адреса, прописанные вручную в собственном сайте, сохраняются без изменений.

Потоковый архив USTAR использует жёсткие ссылки внутри тома данных. Для снимка нужны место под базу и сайт, поддержка жёстких ссылок и единая файловая система данных. Размер одного файла меньше 8 ГиБ, имя до 100 байт, префикс пути до 155 байт. Ограничения на суммарный размер в 128 МиБ нет. Ссылки на другие файлы и устройства не поддерживаются. Для сайта действуют те же исключения, что при публикации. При обрыве скачайте файл заново. Точное продолжение прерванного трека не предусмотрено.

## Database-only copy

SQLite runs in WAL mode. New installations use `vachacast.sqlite3`. Do not rename an existing database or separate it from its WAL files. See [NAMING.md](NAMING.md). Never copy a live `vachacast.sqlite3` alone and ignore its
WAL. Use the implemented Online Backup API:

```sh
docker compose -p vachacast -f /opt/vachacast/compose.json exec -T engine vachacast-engine backup /data/backup-YYYYMMDD.sqlite3
```

The destination must not exist. The CLI checks the resulting database with
`PRAGMA integrity_check`; errors are failures, not a valid backup. Copy the
verified backup out of the data directory to a separate protected location.
Do not commit it to Git. The prototype does not schedule backups automatically.

Back up the independent `library/`, `covers/`, `trash/` (when present), private
configuration and the exact image/version manifest too. For a consistent
whole-station snapshot, pause new imports and administrative edits/deletions.
Authenticated HTTP mutations are now available. A cross-process maintenance lock
for an atomic full-station snapshot remains future work. A database backup alone is not
a backup of the audio or artwork.

Restore only into a new isolated directory and a new Compose project:

1. Keep the source station running and unchanged.
2. Verify backup hashes and `integrity_check` in an isolated SQLite connection.
3. Copy the audio, artwork, configuration and verified database into the new
   data root. Do not copy HLS fragments; they are temporary runtime state.
4. Set UID/GID 10001 ownership for writable data and restrict secret permissions.
5. Configure unused ports, run `vachacast-engine check`, start the test station,
   inspect current track/queue and test real MP3/HLS playback.
6. Test rollback and only then plan any separately authorized public switch.

Track file paths in the database are relative to the data root; no source code
IP/domain/path edit is needed for migration. Port and source credentials are
configuration. Interrupted playback is marked interrupted on startup; exact
position resume and minimal-downtime parallel promotion are not implemented.

Source of SQLite backup semantics: https://sqlite.org/backup.html

Schema4 scheduler settings, shuffle cycles, completed-main counter and consumed
one-shot state live in SQLite and are included by Online Backup. Restoring an
older database can restore pending events that have since played: review dates
and enabled flags in an isolated copy before starting the restored broadcaster.

Schema5 broadcast_control is part of the SQLite backup, including owner pause
intent and revision. Restoring a backup restores that intent. Keep the restored
installation isolated until state and pending schedules have been checked.

Schema6 station identity and the saved PBKDF2 password verifier are also included. An owner-only download is available in Settings and uses Online Backup/integrity_check; it is a metadata/settings database copy, without audio, artwork, private env or the station website. Protect it and review restored access, schedule and pause state before starting a restored instance. See SETTINGS.md.

## Optional trash inventory and offline archival

Run `python3 tools/archive_trash.py /path/to/data --days 30` from the source checkout to count eligible folders and bytes. The age is an example. Nothing is moved by default. Only recognized inactive audio and unreferenced cover records in trash qualify. Files left in library or covers by older versions are outside this operation.

For a reversible move, back up first, stop the engine and add `--offline-archive /path/to/new-archive` on the same filesystem outside data. Preserve ownership. If interrupted, completed folders stay in the archive. Restore by moving those folders back to trash while offline. Moving on one disk does not free space on that disk. The script never purges the archive.
