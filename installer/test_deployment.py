"""Smoke test of a first install against a dedicated Docker socket only."""
import argparse,hashlib,json,os,secrets,shutil,sqlite3,stat,uuid
from pathlib import Path
import urllib.request,urllib.error
import remote_agent as agent

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--docker-host",required=True)
    p.add_argument("--docker-bin",type=Path,required=True)
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--site-zip",type=Path,help="Optional private static site ZIP, never bundled with the release")
    args=p.parse_args()
    if os.geteuid()!=0 or not args.docker_host.startswith("unix:///var/tmp/vachacast-installer-lab/"):
        p.error("Dedicated installer-lab Docker socket and root required")
    os.environ.update(DOCKER_HOST=args.docker_host,DOCKER_CONFIG=str(args.docker_bin))
    os.environ["PATH"]=str(args.docker_bin)+":"+os.environ["PATH"]
    agent.ROOT=Path("/var/tmp/vachacast-installer-test-"+uuid.uuid4().hex)
    agent.PROJECT="vachacast-test-"+uuid.uuid4().hex[:10]
    result={"passed":False,"public_station_changed":False,"docker_bootstrap_tested":False,"public_https_tested":False}
    config={"confirmed":True,"install_docker":False,"domain":"","archive":str(args.runtime),
            "sha256":hashlib.sha256(args.runtime.read_bytes()).hexdigest()}
    config["admin_password"]=secrets.token_urlsafe(24)+"".join(chr(n) for n in [36,34,39,92,1046])
    assert args.runtime.name=="runtime.tar.gz"
    if args.site_zip:
        assert args.site_zip.name == "site.zip" and args.site_zip.parent == args.runtime.parent
        config.update(site_archive=str(args.site_zip), site_sha256=hashlib.sha256(args.site_zip.read_bytes()).hexdigest())
    try:
        report=agent.preflight(config)
        assert report["ok"],report["errors"]
        ready=agent.install(config)
        assert ready["status"]=="ready" and ready["empty_library"]
        if args.site_zip:
            assert ready["site_imported"]
            with urllib.request.urlopen("http://127.0.0.1:18880/", timeout=5) as response:
                assert response.read() == (agent.ROOT/"site/index.html").read_bytes()
            assert not (agent.ROOT/"site/downloads").exists()
            result.update(real_site_import=True, site_http_matches_disk=True, technical_downloads_excluded=True)
        assert stat.S_IMODE((agent.ROOT/"private/runtime.env").stat().st_mode)==0o600
        assert stat.S_IMODE((agent.ROOT/"private/icecast.xml").stat().st_mode)==0o640
        backup=agent.ROOT/"data/install-baseline.sqlite3"
        with sqlite3.connect(backup) as db:assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        restore=agent.ROOT/"restore-proof";restore.mkdir()
        shutil.copyfile(backup,restore/"vachacast.sqlite3")
        with sqlite3.connect(restore/"vachacast.sqlite3") as db:assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert not agent.preflight(config)["ok"]
        before=(agent.ROOT/"private/runtime.env").read_bytes()
        try:agent.install(config)
        except agent.InstallError:pass
        else:raise AssertionError("repeat installation accepted")
        assert before==(agent.ROOT/"private/runtime.env").read_bytes()
        try:urllib.request.urlopen("http://127.0.0.1:18880/admin/api/library",timeout=5)
        except urllib.error.HTTPError as e:assert e.code==401
        else:raise AssertionError("anonymous library access")
        # A Dockerfile outside the context deliberately tries to copy a synthetic secret.
        probe=agent.ROOT.parent/(agent.PROJECT+"-probe.Dockerfile")
        probe.write_text("FROM scratch\nCOPY private/runtime.env /must-not-copy\n")
        try:
            blocked=__import__("subprocess").run(["docker","build","--no-cache","-f",str(probe),str(agent.ROOT)],
                capture_output=True,text=True,timeout=30)
            diagnostic=(blocked.stdout+blocked.stderr).lower()
            assert blocked.returncode!=0 and ("excluded" in diagnostic or "not found" in diagnostic)
        finally:probe.unlink()
        # Upload and play only a generated tone in this installation.
        import base64,http.cookiejar,subprocess,time
        opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        def request(path,body=None,headers=None):
            req=urllib.request.Request("http://127.0.0.1:18880"+path,body,headers or {})
            with opener.open(req,timeout=20) as response:
                raw=response.read()
                return json.loads(raw) if raw and response.headers.get_content_type()=="application/json" else raw
        login=request("/admin/api/login",json.dumps({"password":config["admin_password"]}).encode(),
                      {"Content-Type":"application/json"})
        csrf=login["csrf"]
        agent.dc("exec","-T","engine","ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=12",
                 "-ar","44100","-ac","2","-c:a","flac","/tmp/setup-test.flac")
        audio=subprocess.check_output(["docker","compose","-p",agent.PROJECT,"-f",str(agent.ROOT/"compose.json"),
                                       "exec","-T","engine","curl","-fsS","file:///tmp/setup-test.flac"],timeout=15)
        job=request("/admin/api/uploads",audio,{"Content-Type":"application/octet-stream","X-VachaCast-CSRF":csrf,
                    "X-VachaCast-Filename":base64.b64encode(b"setup-test.flac").decode()})
        for _ in range(120):
            job=request("/admin/api/uploads/"+job["id"])
            if job["status"]!="processing":break
            time.sleep(.25)
        assert job["status"]=="completed"
        index=request("/admin/api/playlists")
        request("/admin/api/playlists/main/tracks",json.dumps({"revision":index["items"][0]["revision"],
                "ids":[job["track"]["id"]],"action":"move"}).encode(),
                {"Content-Type":"application/json","X-VachaCast-CSRF":csrf})
        for _ in range(40):
            if request("/api/status")["is_online"]:break
            time.sleep(.25)
        else:raise AssertionError("uploaded tone did not start")
        with opener.open("http://127.0.0.1:18880/listen/vachacast/radio.mp3",timeout=15) as stream:
            assert len(stream.read(32768))==32768
        decoded=subprocess.run(["docker","compose","-p",agent.PROJECT,"-f",str(agent.ROOT/"compose.json"),
              "exec","-T","engine","ffmpeg","-v","error","-i","http://127.0.0.1:18880/listen/vachacast/radio.mp3",
              "-t","1","-f","null","-"],capture_output=True,timeout=30)
        assert decoded.returncode==0
        for _ in range(50):
            try:
                manifest=request("/hls/live.m3u8")
                if b"#EXTINF:" in manifest:break
            except urllib.error.HTTPError:pass
            time.sleep(.2)
        else:raise AssertionError("no HLS segments")
        assert (agent.ROOT/"data/library"/(job["track"]["id"]+".mp3")).is_file()
        result.update(synthetic_flac_upload=True,rotation_assignment=True,mp3_decoded=True,
                      hls_segments_generated=True,secrets_excluded_from_build_context=True)
        result.update(passed=True,empty_library_boot=True,owner_login_special_password=True,
                      backup_integrity=True,isolated_restore=True,existing_install_refused=True,
                      permissions_checked=True,anonymous_api_refused=True,compose_raw_password=True,
                      engine_sha256=hashlib.sha256((agent.ROOT/"artifacts/vachacast-engine").read_bytes()).hexdigest())
    finally:
        if (agent.ROOT/"compose.json").exists():
            try:agent.dc("down","--remove-orphans")
            except Exception:result["cleanup_failed"]=True
        result["test_directory"]=str(agent.ROOT)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":main()
