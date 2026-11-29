# Сборка из исходников

Проверенный инструментальный комплект: Rust 1.100.0, Linux x86-64, target x86_64-unknown-linux-musl. Установите FFmpeg, Python 3.11+ и musl-tools в отдельном окружении сборки. На сервере вещания это не требуется.

```sh
rustup toolchain install 1.100.0 --profile minimal --target x86_64-unknown-linux-musl
cargo +1.100.0 fmt --check
cargo +1.100.0 test --locked
cargo +1.100.0 clippy --locked -- -D warnings
cargo +1.100.0 build --release --locked --target x86_64-unknown-linux-musl
cargo +1.100.0 vendor --locked vendor
python3 installer/collect_rust_licenses.py --vendor vendor --output rust-licenses
python3 tools/package_server.py --binary target/x86_64-unknown-linux-musl/release/vachacast-engine --licenses rust-licenses
```

Готовый архив: `artifacts/VachaCast-0.5.1-linux-x86_64.tar.gz`. Установка: [MANUAL-INSTALL.md](MANUAL-INSTALL.md). Пакетировщик не подключается к серверу и не публикует файлы.

Админка, Bootstrap и hls.js встраиваются в Rust-бинарник; отдельная сборка Node/npm и CDN не нужны. Входные версии Rust-зависимостей закреплены Cargo.lock.

Для Windows-мастера передайте Linux-бинарник и каталог rust-licenses на Windows. Нужен Python с Tk:
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r installer/requirements-build.txt
python -m unittest discover -s installer -p "test_*.py" -v
python installer/build.py --binary path/to/vachacast-engine --licenses path/to/rust-licenses
python installer/package_release.py
```

Версия движка и версия GUI независимы: в этом выпуске 0.5.1 и 0.4.2. Готовый EXE не подписан Authenticode; контрольные суммы опубликованы в релизе. Подпись и долгосрочное воспроизведение сборки внешним участником пока не подтверждены.
