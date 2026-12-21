"""Loopback regression for existing configuration, API, sessions and SQLite filenames."""
import argparse,http.cookiejar,json,os,secrets,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--binary",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    args=p.parse_args();binary=str(args.binary.resolve())
    result=dict(passed=False,public_server_accessed=False,cases=[])
    with tempfile.TemporaryDirectory(prefix="vachacast-names-") as directory:
        for existing in (False,True):
            case=Path(directory)/("existing" if existing else "fresh");case.mkdir()
            data=case/"data";data.mkdir();site=case/"site";site.mkdir();(site/"index.html").write_text("isolated test")
            if existing:
                with sqlite3.connect(data/"vachacast.sqlite3") as db:db.execute("PRAGMA user_version=0")
            with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            login_value=secrets.token_urlsafe(32)
            env={k:v for k,v in os.environ.items() if not k.startswith("VACHACAST_")}
            prefix="VACHACAST_"
            values={"DATA":str(data),"SITE":str(site),"BIND":f"127.0.0.1:{port}","ICECAST":"127.0.0.1:1",
                "ADMIN_PASSWORD":login_value,"ADMIN_SECURE_COOKIE":"false","SOURCE_PASSWORD":secrets.token_hex(32),"HLS_SEGMENTS":"120"}
            env.update({prefix+k:v for k,v in values.items()})

            log=(case/"engine.log").open("wb");proc=subprocess.Popen([binary,"serve"],env=env,stdout=log,stderr=log)
            jar=http.cookiejar.CookieJar();opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
            def request(path,body=None,headers=None,status=200):
                req=urllib.request.Request(f"http://127.0.0.1:{port}"+path,None if body is None else json.dumps(body).encode(),{"Content-Type":"application/json",**(headers or {})})
                try:r=opener.open(req,timeout=5)
                except urllib.error.HTTPError as e:r=e
                with r:
                    raw=r.read();assert r.status==status,(path,r.status,status)
                    return json.loads(raw) if raw and r.headers.get_content_type()=="application/json" else raw
            try:
                for _ in range(100):
                    assert proc.poll() is None,"Engine exited before API"
                    try:request("/api/status");break
                    except OSError:time.sleep(.05)
                else:raise AssertionError("No API")
                for path in ["/api/nowplaying","/api/nowplaying/vachacast","/api/nowplaying/demo"]:
                    value=request(path);assert value["station"]["name"]=="Моя радиостанция";assert value["stream"]["mp3"]=="/listen/vachacast/radio.mp3"
                assert request("/api/playback")["mp3"]=="/listen/vachacast/radio.mp3"
                for path in ["/listen/vachacast/radio.mp3","/listen/demo/radio.mp3"]:request(path,status=503)
                leaf="a"*64+".webp";(data/"covers").mkdir(exist_ok=True);(data/"covers"/leaf).write_bytes(b"art-fixture")
                for path in ["/covers/","/api/station/vachacast/art/","/api/station/demo/art/","/api/station/1/art/"]:assert request(path+leaf)==b"art-fixture"
                session=request("/admin/api/login",dict(password=login_value));csrf=session["csrf"]
                assert {c.name for c in jar}=={"vachacast_admin"}
                state=request("/admin/api/settings")["settings"];state["name"]="Existing station kept" if existing else "Fresh VachaCast"
                request("/admin/api/settings",state,{"X-VachaCast-CSRF":""},403)
                saved=request("/admin/api/settings",state,{"X-VachaCast-CSRF":csrf})
                assert saved["settings"]["name"]==state["name"]
                assert request("/admin/api/storage")["database_bytes"]>0

                assert request("/admin/api/session")["csrf"]==csrf
                state=saved["settings"];saved=request("/admin/api/settings",state,{"X-VachaCast-CSRF":csrf})
                assert saved["settings"]["name"]==state["name"]
                request("/admin/api/logout",{},{"X-VachaCast-CSRF":csrf},204);request("/admin/api/session",status=401)
            finally:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
                log.close()
            filename="vachacast.sqlite3"
            assert (data/filename).is_file()
            backup=case/"backup.sqlite3";subprocess.run([binary,"backup",str(backup)],env=env,check=True,capture_output=True)
            with sqlite3.connect(backup) as db:
                assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok";assert db.execute("SELECT name FROM radio_settings").fetchone()[0]==state["name"]
            result["cases"].append(dict(existing=existing,api_aliases=True,stream_aliases=True,art_aliases=True,session_cookie=True,csrf=True,database_name_preserved=True,backup_integrity=True))
        result["passed"]=True
    args.output.write_text(json.dumps(result,indent=2)+"\n");print(json.dumps(result))
if __name__=="__main__":main()
