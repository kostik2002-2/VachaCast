"""Serve public starter assets and generated audio on loopback, never a live station."""
import argparse,json,mimetypes,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser();p.add_argument("--fixtures",type=Path,required=True)
    p.add_argument("--chrome",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    args=p.parse_args();mode="mp3"
    song=dict(title="<img src=x onerror=alert(1)>",artist="Synthetic fixture",art="/covers/fallback.svg")
    result=dict(passed=False,modes={})
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            path=unquote(urlsplit(self.path).path)
            if path in ["/api/nowplaying","/api/playback/gallery"]:
                body=json.dumps(dict(station=dict(name="Synthetic radio",description="Test"),is_online=True,
                                     now_playing=dict(song=song))).encode();kind="application/json"
            elif path=="/api/playback":
                body=json.dumps(dict(settings=dict(mode=mode,revision=1),delay_seconds=600 if mode=="hls" else 0,
                    ready=True,published_hls_seconds=700,mp3="/listen/vachacast/radio.mp3",hls="/hls/live.m3u8")).encode();kind="application/json"
            elif path=="/listen/vachacast/radio.mp3":body=(args.fixtures/"tone.mp3").read_bytes();kind="audio/mpeg"
            elif path=="/covers/fallback.svg":body=b'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240"/>';kind="image/svg+xml"
            else:
                clean=path.lstrip("/") or "index.html"
                if ".." in Path(clean).parts or "\\" in clean:self.send_error(404);return
                if clean=="vachacast-icon.png":file=ROOT/"admin/brand/vachacast-icon.png"
                elif clean=="vendor/hls.min.js":file=ROOT/"admin/vendor/hls-1.6.19.min.js"
                elif clean.startswith("hls/"):file=args.fixtures/clean
                else:file=ROOT/"installer/starter-site"/clean
                if not file.is_file():self.send_error(404);return
                body=file.read_bytes();kind="application/vnd.apple.mpegurl" if file.suffix==".m3u8" else (
                    "video/mp2t" if file.suffix==".ts" else mimetypes.guess_type(str(file))[0] or "application/octet-stream")
            self.send_response(200);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=str(args.chrome),headless=True)
            for current in ["mp3","hls"]:
                mode=current;context=browser.new_context();page=context.new_page();errors=[];csp=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.on("console",lambda message:csp.append(message.text) if message.type=="error" and
                    ("Content Security Policy" in message.text or "Refused to" in message.text) else None)
                page.goto("http://127.0.0.1:"+str(server.server_port)+"/")
                expect(page.locator("#track")).to_have_text(song["title"])
                assert page.locator("#track img").count()==0
                expect(page.locator("#play")).to_be_enabled()
                started=time.monotonic();page.locator("#play").click()
                page.wait_for_function("() => {const a=document.querySelector('audio');return !a.paused&&a.readyState>=3&&!a.seeking;}",timeout=30000)
                position=page.locator("#audio").evaluate("(a)=>a.currentTime")
                page.wait_for_function("t=>document.querySelector('audio').currentTime>t+.3",arg=position,timeout=5000)
                art=page.locator("#cover").get_attribute("src");page.locator("#play").click()
                assert page.locator("#audio").get_attribute("src") is None
                assert page.locator("#cover").get_attribute("src")==art
                assert not errors and not csp,(errors,csp)
                result["modes"][current]=dict(decoded_clock_advances=True,csp_errors=csp,page_errors=errors,
                                             start_seconds=round(time.monotonic()-started,3),source_released=True,
                                             cover_retained=True,metadata_uses_text=True)
                context.close()
            mode="mp3"
            context=browser.new_context(viewport=dict(width=1280,height=1000))
            page=context.new_page()
            page.goto("http://127.0.0.1:"+str(server.server_port)+"/")
            expect(page.locator("#play")).to_be_enabled()
            page.locator("#station").evaluate("(e)=>e.textContent='Sunday Radio'")
            page.locator("#description").evaluate("(e)=>e.textContent='Музыка для вашего ритма. Каждый день, в прямом эфире.'")
            page.locator("#track").evaluate("(e)=>e.textContent='After the rain'")
            page.locator("#artist").evaluate("(e)=>e.textContent='Night Signals'")
            page.locator("#cover").evaluate("(e)=>e.src='cover.svg'")
            page.locator("#volume").fill("35")
            assert abs(page.locator("#audio").evaluate("(a)=>a.volume")-.35)<.001
            assert page.locator("#play").evaluate("(e)=>e.getBoundingClientRect().bottom<innerHeight")
            page.screenshot(path=str(args.output.parent/"starter-desktop-040.png"),full_page=True)
            page.set_viewport_size(dict(width=390,height=844))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.screenshot(path=str(args.output.parent/"starter-mobile-040.png"),full_page=True)
            result["layout"]=dict(desktop_width=1280,mobile_width=390,mobile_horizontal_overflow=False,volume_control=True)
            context.close()
            browser.close()
        result["passed"]=True
    finally:
        server.shutdown();server.server_close();args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))

if __name__=="__main__":main()
