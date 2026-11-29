"""First-track regression and starter player against a dedicated local HTTPS lab only."""
import argparse,json,time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--session-file",type=Path,required=True)
    parser.add_argument("--audio",type=Path,required=True);parser.add_argument("--chrome",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True);parser.add_argument("--hls",action="store_true")
    args=parser.parse_args();session=json.loads(args.session_file.read_text());base=session["base"]
    host=urlsplit(base)
    assert host.hostname=="vachacast-lab.example.org" and host.port==18443, "Local lab required"
    result={"passed":False,"checks":[]}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=str(args.chrome),headless=True,
                args=["--host-resolver-rules=MAP vachacast-lab.example.org 127.0.0.1","--no-proxy-server"])
            context=browser.new_context(ignore_https_errors=True)
            errors=[];page=context.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(base+"/admin/");page.locator("#password").fill(session["login"])
            page.locator("#login-button").click();page.wait_for_url(base+"/admin/air")
            page.goto(base+"/admin");expect(page.locator("#library-count")).to_contain_text("Треков: 0")
            page.locator("#audio-file").set_input_files(str(args.audio))
            expect(page.locator("#upload-status")).to_contain_text("Трек загружен:",timeout=60000)
            def api(path, body=None, csrf=None):
                return page.evaluate("""async ([path, body, csrf]) => {
                    const response = await fetch(path, {method: body === null ? 'GET' : 'POST',
                        headers: {...(body === null ? {} : {'Content-Type':'application/json'}),
                                  ...(csrf ? {'X-VachaCast-CSRF':csrf} : {})},
                        body: body === null ? undefined : JSON.stringify(body)});
                    return {ok: response.ok, status: response.status, data: await response.json()};
                }""", [path, body, csrf])
            playlists=api("/admin/api/playlists")["data"]["items"]
            assert [x["id"] for x in playlists]==["main"]
            page.locator("#select-page").check();expect(page.locator("#playlist-move")).to_be_enabled()
            page.locator("#playlist-move").click();expect(page.locator("#playlist-target")).to_be_enabled()
            page.locator("#playlist-target").select_option("main")
            expect(page.locator("#move-status")).to_contain_text("Треки перенесены")
            expect(page.locator("#move-dialog")).not_to_be_visible(timeout=5000)
            assert [x["id"] for x in api("/admin/api/playlists")["data"]["items"]]==["main"]
            deadline=time.monotonic()+20
            while not api("/api/status")["data"]["is_online"]:
                assert time.monotonic()<deadline
                page.wait_for_timeout(200)
            result["checks"]+=["one_track_only_main_playlist","first_track_moved_in_browser","broadcast_started_without_extra_playlist"]
            public=context.new_page();public.on("pageerror",lambda e:errors.append(str(e)))
            public.goto(base+"/");expect(public.locator("#play")).to_be_enabled(timeout=15000)
            public.locator("#play").click()
            expect(public.locator("#status")).to_have_text("Вы слушаете эфир.",timeout=20000)
            public.wait_for_function("document.querySelector('audio').currentTime > .5")
            art=public.locator("#cover").get_attribute("src")
            public.locator("#play").click()
            assert public.locator("#audio").get_attribute("src") is None
            assert public.locator("#cover").get_attribute("src")==art
            result["checks"]+=["starter_site_mp3_decoded_in_chrome","stop_releases_audio_and_preserves_cover"]
            if args.hls:
                login=api("/admin/api/login",dict(password=session["login"]))["data"]
                current=api("/api/playback")["data"]["settings"]
                change=api("/admin/api/playback",{"mode":"hls","revision":current["revision"]},login["csrf"])
                assert change["ok"],change["status"]
                public.reload()
                expect(public.locator("#status")).to_contain_text("накапливает запас HLS",timeout=15000)
                expect(public.locator("#play")).to_be_disabled()
                result["checks"].append("initial_hls_accumulation_explained")
                args.output.with_suffix(".progress.json").write_text(json.dumps(result,indent=2)+"\n")
                started=time.monotonic();deadline=started+660
                while not api("/api/playback")["data"]["ready"]:
                    assert time.monotonic()<deadline,"HLS not ready after real ten-minute accumulation"
                    public.wait_for_timeout(2000)
                result["hls_accumulation_wait_seconds"]=round(time.monotonic()-started,2)
                expect(public.locator("#play")).to_be_enabled(timeout=15000)
                start=time.monotonic();public.locator("#play").click()
                public.wait_for_function("(() => { const a=document.querySelector('audio'); return !a.paused && a.readyState >= 3 && !a.seeking; })()",timeout=30000)
                position=public.locator("#audio").evaluate("(a)=>a.currentTime")
                public.wait_for_function("start => document.querySelector('audio').currentTime > start + .3",arg=position,timeout=5000)
                result["ready_hls_play_start_seconds"]=round(time.monotonic()-start,2)
                public.locator("#play").click()
                assert public.locator("#audio").get_attribute("src") is None
                result["checks"]+=["real_hls_ten_minute_window_ready","ready_hls_started_without_ten_minute_wait","hls_stop_releases_source"]
            assert not errors,errors
            result.update(passed=True,browser_errors=errors)
            browser.close()
    finally:
        args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":main()
