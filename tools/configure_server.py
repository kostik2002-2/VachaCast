"""Generate first-install configuration only; does not install packages or start containers."""
import argparse,getpass,hashlib,ipaddress,json,os,re,secrets,shutil,subprocess,sys
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"installer"))
import remote_agent as agent
from setup_helpers import radio_domain

def prepare(root,domain,password,network,caddy_image):
    root=Path(root).resolve()
    agent.validate_password(password)
    domain=radio_domain(domain) if domain else ""
    network=ipaddress.ip_network(network,strict=True)
    if network.version!=4 or network.prefixlen!=28 or not network.is_private:
        raise ValueError("Нужна отдельная частная IPv4-подсеть /28")
    if domain and not re.fullmatch(r"(?:caddy|docker.io/library/caddy)@sha256:[0-9a-f]{64}",caddy_image):
        raise ValueError("Сначала загрузите официальный caddy:2; нужен его RepoDigest")
    required=["Dockerfile.runtime","artifacts/vachacast-engine","starter-site/index.html","release.json","licenses/inventory.json"]
    if any(not(root/name).is_file() for name in required):
        raise ValueError("Распакуйте полный серверный архив в этот каталог")
    manifest=json.loads((root/"release.json").read_text(encoding="utf-8"))
    if not isinstance(manifest.get("engine_version"),str) or not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)",manifest["engine_version"]):
        raise ValueError("Некорректная версия в серверном архиве")
    if hashlib.sha256((root/"artifacts/vachacast-engine").read_bytes()).hexdigest()!=manifest["engine_sha256"]:
        raise ValueError("Не совпала контрольная сумма движка")
    if any((root/name).exists() or (root/name).is_symlink()
           for name in ["private","data","site","tls-data","tls-config","compose.json","Caddyfile"]):
        raise ValueError("Каталог уже настроен. Существующие данные не перезаписываются")
    # Validate and collect all input before the first filesystem mutation.
    config=agent.compose_config(domain,network,caddy_image or "caddy:2")
    for name in ("engine","icecast"):
        config["services"][name]["image"]="vachacast:"+manifest["engine_version"]
    config["name"]="vachacast"
    secret=secrets.token_hex(32)
    def write(name,text,mode=0o600):
        path=root/name
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,mode)
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as output:output.write(text)
        path.chmod(mode)
    private=root/"private";private.mkdir(mode=0o700)
    os.chown(private,0,10001);private.chmod(0o710)
    for name in ("data","site","tls-data","tls-config"):
        path=root/name;path.mkdir(mode=0o755);os.chown(path,10001,10001)
    write("private/runtime.env","VACHACAST_SOURCE_PASSWORD="+secret+"\nVACHACAST_ADMIN_PASSWORD="+password+
          "\nVACHACAST_ADMIN_SECURE_COOKIE="+str(bool(domain)).lower()+"\nVACHACAST_HLS_SEGMENTS=120\n")
    write("private/icecast.xml",agent.icecast_config(secret),0o640)
    os.chown(root/"private/icecast.xml",0,10001)
    shutil.copytree(root/"starter-site",root/"site",dirs_exist_ok=True)
    for path in (root/"site").rglob("*"):
        if path.is_file():path.chmod(0o644)
    if domain:write("Caddyfile",domain+" {\n encode zstd gzip\n reverse_proxy engine:18880 {\n  flush_interval -1\n }\n}\n",0o644)
    write("compose.json",json.dumps(config,indent=2)+"\n")
    # Build context is an allowlist: private env/database/site are never sent to the builder.
    (root/".dockerignore").write_text("**\n!Dockerfile.runtime\n!LICENSE\n!NOTICE\n!artifacts/\n!artifacts/vachacast-engine\n!admin/\n!admin/vendor/\n!admin/vendor/*.LICENSE\n!licenses/\n!licenses/**\n",encoding="utf-8")
    return {"configured":True,"project":"vachacast","domain":domain,
            "admin_url":"https://"+domain+"/admin/" if domain else "http://127.0.0.1:18880/admin/"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory",type=Path,default=BASE)
    p.add_argument("--domain",required=True,help="Ваш домен, например radio.example.org")
    args=p.parse_args()
    if os.geteuid()!=0:p.error("Запустите от root или через sudo")
    domain=radio_domain(args.domain)
    first=getpass.getpass("Создайте пароль админки (24–256 байт UTF-8): ")
    second=getpass.getpass("Повторите пароль: ")
    if first!=second:p.error("Пароли не совпадают; ничего не создано")
    agent.validate_password(first)
    network=agent.subnet()
    inspect=subprocess.run(["docker","image","inspect","caddy:2","--format","{{json .RepoDigests}}"],
                           capture_output=True,text=True,timeout=15)
    if inspect.returncode:p.error("Сначала выполните docker pull caddy:2")
    image=next((v for v in json.loads(inspect.stdout) if v.startswith(("caddy@sha256:","docker.io/library/caddy@sha256:"))),"")
    result=prepare(args.directory,domain,first,network,image)
    print(json.dumps(result,ensure_ascii=False))
    print("Конфигурация готова. Контейнеры ещё не запущены. Следуйте MANUAL-INSTALL.md.")
if __name__=="__main__":
    try:main()
    except (ValueError,agent.InstallError) as error:raise SystemExit(str(error))
