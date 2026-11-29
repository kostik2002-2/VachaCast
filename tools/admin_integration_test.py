"""Real HTTP/import/Icecast checks in a new temporary, loopback-only laboratory.

Requires the compiled binary, Icecast, FFmpeg and FFprobe. Never connects to an
existing station. Reports contain no credentials or private infrastructure.
"""
import argparse
import base64
import hashlib
import http.client
import http.cookiejar
import http.server
import json
import os
from pathlib import Path
import secrets
import sqlite3
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--icecast', type=Path, required=True)
    args = parser.parse_args()
    binary, icecast = args.binary.resolve(), args.icecast.resolve()
    private = ROOT / 'private'
    private.mkdir(exist_ok=True)
    report = {'passed': False, 'checks': []}
    processes = []
    stopped = threading.Event()
    stream_result = {'bytes': 0, 'errors': []}
    with tempfile.TemporaryDirectory(dir=private, prefix='admin-integration-') as temporary:
        lab = Path(temporary)
        fixtures = lab / 'fixtures'
        subprocess.run(['python3', str(ROOT / 'tools/generate_fixtures.py'), str(fixtures)], check=True, capture_output=True, timeout=90)
        port, ice_port = free_port(), free_port()
        while ice_port == port:
            ice_port = free_port()
        base = f'http://127.0.0.1:{port}'
        source_password = secrets.token_hex(24)
        password = secrets.token_hex(24)
        env = {**os.environ, 'VACHACAST_DATA': str(lab / 'data'), 'VACHACAST_SITE': str(lab / 'site'),
               'VACHACAST_BIND': f'127.0.0.1:{port}', 'VACHACAST_ICECAST': f'127.0.0.1:{ice_port}',
               'VACHACAST_SOURCE_PASSWORD': source_password, 'RUST_LOG': 'info'}
        env.pop('VACHACAST_ADMIN_PASSWORD', None)
        env.pop('VACHACAST_ADMIN_SECURE_COOKIE', None)
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def request(path, body=None, headers=None, method=None, status=200, client=opener):
            req = urllib.request.Request(base + path, body, headers or {}, method=method)
            try:
                response = client.open(req, timeout=10)
            except urllib.error.HTTPError as error:
                response = error
            raw = response.read()
            assert response.status == status, (path, response.status, status, raw[:500])
            data = json.loads(raw) if response.headers.get_content_type() == 'application/json' else raw
            return data, response.headers

        def start_engine(enabled):
            current = dict(env)
            if enabled:
                current['VACHACAST_ADMIN_PASSWORD'] = password
            log = (lab / ('engine-on.log' if enabled else 'engine-off.log')).open('wb')
            proc = subprocess.Popen([str(binary), 'serve'], env=current, stdout=log, stderr=log, cwd=ROOT)
            processes.append(proc)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                assert proc.poll() is None, 'Engine exited during startup'
                try:
                    request('/api/status')
                    return proc
                except (OSError, urllib.error.URLError):
                    time.sleep(.05)
            raise AssertionError('HTTP server did not start')

        def done(job, expected='completed'):
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                value, _ = request('/admin/api/uploads/' + job['id'])
                if value['status'] != 'processing':
                    assert value['status'] == expected, value
                    return value
                time.sleep(.05)
            raise AssertionError('Import job timed out')

        def check(name):
            report['checks'].append(name)
            print('PASS:', name, flush=True)

        def wait_empty(directory):
            deadline = time.monotonic() + 3
            while directory.exists() and any(directory.iterdir()):
                assert time.monotonic() < deadline, 'Upload temporary files not cleaned'
                time.sleep(.05)

        try:
            proc = start_engine(False)
            request('/admin', status=404)
            request('/admin/air', status=404)
            request('/admin/api/air', status=404)
            request('/admin/api/broadcast', status=404)
            request('/admin/api/session', status=404)
            check('Administration disabled when no password is configured')
            proc.terminate()
            proc.wait(timeout=10)

            cfg = lab / 'icecast.xml'
            resources = icecast.parent.parent / 'share/icecast2'
            cfg.write_text(f'<icecast><location>Isolated lab</location><admin>lab@example.invalid</admin><hostname>localhost</hostname><limits><clients>20</clients><sources>2</sources><queue-size>131072</queue-size><burst-size>16384</burst-size></limits><authentication><source-password>{source_password}</source-password><relay-password>{secrets.token_hex(24)}</relay-password><admin-user>admin</admin-user><admin-password>{secrets.token_hex(24)}</admin-password></authentication><listen-socket><port>{ice_port}</port><bind-address>127.0.0.1</bind-address></listen-socket><fileserve>1</fileserve><paths><basedir>{lab}</basedir><logdir>{lab}</logdir><webroot>{resources}/web</webroot><adminroot>{resources}/admin</adminroot><pidfile>{lab}/icecast.pid</pidfile></paths><logging><accesslog>-</accesslog><errorlog>-</errorlog><loglevel>2</loglevel></logging><security><chroot>0</chroot></security></icecast>')
            log = (lab / 'icecast.log').open('wb')
            ice = subprocess.Popen([str(icecast), '-c', str(cfg)], stdout=log, stderr=log)
            processes.append(ice)
            time.sleep(.2)
            proc = start_engine(True)

            request('/admin/api/library', status=401)
            request('/admin/api/air', status=401)
            request('/admin/api/broadcast', status=401)
            html, headers = request('/admin')
            assert b'VachaCast' in html and "frame-ancestors 'none'" in headers['Content-Security-Policy']
            css, _ = request('/admin/assets/bootstrap.css')
            assert b'v5.3.8' in css and hashlib.sha384(css).digest() == hashlib.sha384((ROOT / 'admin/vendor/bootstrap-5.3.8.min.css').read_bytes()).digest()
            request('/admin/assets/secrets.env', status=404)
            request('/private/icecast.xml', status=404)
            request('/admin/api/login', json.dumps({'password': 'wrong'}).encode(), {'Content-Type': 'application/json'}, status=401)
            request('/admin/api/login', json.dumps({'password': password}).encode(), {'Content-Type': 'application/json', 'Origin': 'https://evil.invalid'}, status=403)
            login, headers = request('/admin/api/login', json.dumps({'password': password}).encode(), {'Content-Type': 'application/json'})
            assert 'HttpOnly' in headers['Set-Cookie'] and 'SameSite=Strict' in headers['Set-Cookie'] and 'Path=/admin' in headers['Set-Cookie']
            csrf = login['csrf']
            library, _ = request('/admin/api/library')
            assert library['total'] == 0
            check('Owner login, cookies, CSP, closed library and static asset allowlist')
            original_name = 'Группа — <track>.mp3'
            upload_headers = {'Content-Type': 'application/octet-stream', 'X-VachaCast-CSRF': csrf, 'X-VachaCast-Filename': base64.b64encode(original_name.encode()).decode()}
            request('/admin/api/uploads', b'not audio', {'Content-Type': 'application/octet-stream'}, status=403)
            request('/admin/api/uploads', b'not audio', {**upload_headers, 'Origin': 'https://evil.invalid'}, status=403)
            request('/admin/api/uploads', b'not audio', {**upload_headers, 'X-VachaCast-Metadata': 'invalid'}, status=400)
            request('/admin/api/uploads', b'not audio', {**upload_headers, 'X-VachaCast-Filename': 'invalid'}, status=400)
            request('/admin/api/uploads', b'not audio', {**upload_headers, 'Content-Type': 'text/plain'}, status=415)
            cookies = '; '.join(f'{c.name}={c.value}' for c in jar)
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            connection.putrequest('POST', '/admin/api/uploads')
            for key, value in {**upload_headers, 'Cookie': cookies, 'Content-Length': str(128 * 1024 * 1024 + 1)}.items():
                connection.putheader(key, value)
            connection.endheaders()
            assert connection.getresponse().status == 413
            connection.close()
            check('CSRF, cross-origin upload, metadata, content-type and size rejection')

            mp3 = (fixtures / 'test-1.mp3').read_bytes()
            before_hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in fixtures.iterdir()}
            job, _ = request('/admin/api/uploads', mp3, upload_headers, status=202)
            first = done(job)['track']
            stored = lab / 'data/library' / (first['id'] + '.mp3')
            assert stored.read_bytes() == mp3
            check('MP3 upload imported without changing any file bytes')
            playlist_headers = {'Content-Type':'application/json','X-VachaCast-CSRF':csrf}
            index,_ = request('/admin/api/playlists')
            assert len(index['items'])==1 and index['items'][0]['id']=='main' and index['items'][0]['name']=='Основная ротация'
            assert index['unassigned']==1 and index['items'][0]['track_count']==0
            assert request('/admin/api/library?playlist=main')[0]['total']==0
            assert request('/admin/api/library?playlist=unassigned')[0]['total']==1
            assert request('/api/upcoming')[0]['items']==[]
            request('/admin/api/playlists',client=urllib.request.build_opener(),status=401)
            request('/admin/api/playlists',json.dumps({'name':'Blocked'}).encode(),{'Content-Type':'application/json'},status=403)
            request('/admin/api/playlists',json.dumps({'name':'Blocked'}).encode(),{**playlist_headers,'Origin':'https://evil.invalid'},status=403)
            request('/admin/api/playlists',json.dumps({'name':'  '}).encode(),playlist_headers,status=400)
            request('/admin/api/playlists',json.dumps({'name':'ОСНОВНАЯ РОТАЦИЯ'}).encode(),playlist_headers,status=409)
            request('/admin/api/library?playlist=missing',status=404)
            request('/admin/api/playlists/main/tracks',json.dumps({'revision':0,'ids':[first['id']],'action':'move'}).encode(),playlist_headers,status=204)
            assert request('/admin/api/library?playlist=unassigned')[0]['total']==0
            assert request('/admin/api/library?playlist=main')[0]['total']==1
            request('/admin/api/playlists/main/delete',json.dumps({'revision':1}).encode(),playlist_headers,status=403)
            assert request('/admin/api/library?playlist=main')[0]['total']==1
            check('Default playlist exists; fresh uploads remain unassigned and off air; assignment requires owner CSRF and valid input')


            deadline = time.monotonic() + 15
            while True:
                data, _ = request('/api/status')
                if data['is_online']:
                    break
                assert time.monotonic() < deadline, 'Source did not start from the uploaded track'
                time.sleep(.1)

            def monitor():
                try:
                    with urllib.request.urlopen(base + '/listen/vachacast/radio.mp3', timeout=10) as response:
                        while not stopped.is_set():
                            chunk = response.read(16384)
                            if not chunk:
                                raise AssertionError('Audio source ended during import')
                            stream_result['bytes'] += len(chunk)
                except Exception as error:
                    if not stopped.is_set():
                        stream_result['errors'].append(str(error))
            reader = threading.Thread(target=monitor, daemon=True)
            reader.start()
            metadata = {'artist': 'Тестовая Группа', 'title': '<script>alert(1)</script>', 'album': 'Альбом'}
            encoded = base64.b64encode(json.dumps(metadata).encode()).decode()
            flac_job, _ = request('/admin/api/uploads', (fixtures / 'test-0.flac').read_bytes(), {**upload_headers, 'X-VachaCast-Metadata': encoded}, status=202)
            request('/admin/api/uploads', b'busy', upload_headers, status=409)
            second = done(flac_job)['track']
            assert second['artist'] == metadata['artist'] and second['title'] == metadata['title'] and second['album'] == metadata['album']
            encoded_file = lab / 'data/library' / (second['id'] + '.mp3')
            probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(encoded_file)]))['streams'][0]
            assert probe['codec_name'] == 'mp3' and probe['bit_rate'] == '320000' and probe['sample_rate'] == '44100' and probe['channels'] == 2
            query = urllib.parse.urlencode({'search': 'тестовая группа'})
            found, _ = request('/admin/api/library?' + query)
            assert found['total'] == 1 and found['items'][0]['title'] == metadata['title']
            check('FLAC conversion, supplied metadata, Unicode search and single-import concurrency')

            duplicate, _ = request('/admin/api/uploads', mp3, upload_headers, status=202)
            repeated = done(duplicate)['track']
            assert repeated['id'] != first['id']
            assert (lab / 'data/library' / (repeated['id'] + '.mp3')).read_bytes() == mp3
            detail, _ = request('/admin/api/tracks/' + repeated['id'])
            request('/admin/api/tracks/' + repeated['id'] + '/delete', json.dumps({'revision':detail['revision']}).encode(), playlist_headers, status=204)
            assert stored.read_bytes() == mp3
            for filename in ['invalid-192.mp3', 'invalid-vbr.mp3', 'invalid-truncated.mp3']:
                rejected, _ = request('/admin/api/uploads', (fixtures / filename).read_bytes(), upload_headers, status=202)
                done(rejected, 'failed')
            invalid, _ = request('/admin/api/uploads', b'invalid audio content', upload_headers, status=202)
            done(invalid, 'failed')
            check('Repeat upload stored independently; wrong bitrate, VBR, truncated and non-audio files rejected')

            contacts = []
            class Trap(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    contacts.append(self.path)
                    self.send_error(404)
                def log_message(self, *_args):
                    pass
            with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Trap) as trap:
                watcher = threading.Thread(target=trap.serve_forever, daemon=True)
                watcher.start()
                try:
                    playlist = f'#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nhttp://127.0.0.1:{trap.server_port}/segment.mp3\n#EXT-X-ENDLIST\n'.encode()
                    remote, _ = request('/admin/api/uploads', playlist, upload_headers, status=202)
                    done(remote, 'failed')
                    assert not contacts, 'Media probe contacted a URL from an uploaded playlist'
                finally:
                    trap.shutdown()
            cover = lab / 'oversize-cover.png'
            broad = lab / 'oversize-cover.mp3'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=8194x2', '-frames:v', '1', '-threads', '1', str(cover)], check=True)
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(fixtures / 'test-2.mp3'), '-i', str(cover), '-map', '0:a', '-map', '1:v', '-c:a', 'copy', '-c:v', 'png', '-disposition:v', 'attached_pic', str(broad)], check=True)
            oversized, _ = request('/admin/api/uploads', broad.read_bytes(), upload_headers, status=202)
            assert 'обложка' in done(oversized, 'failed')['error']
            check('Uploaded playlists cannot fetch network URLs; oversized embedded artwork is rejected')

            untagged = lab / 'untagged.mp3'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(fixtures / 'test-2.mp3'), '-map', '0:a', '-map_metadata', '-1', '-c:a', 'copy', str(untagged)], check=True)
            missing, _ = request('/admin/api/uploads', untagged.read_bytes(), upload_headers, status=202)
            third = done(missing)['track']
            assert all(third[key] == 'Без названия' for key in ['artist', 'title', 'album'])
            assert third['art'] == '/covers/fallback.svg'
            assert 'Без' in request('/covers/fallback.svg')[0].decode()
            assert (lab / 'data/library' / (third['id'] + '.mp3')).read_bytes() == untagged.read_bytes()
            library, _ = request('/admin/api/library')
            assert library['total'] == 3
            assert all('path' not in item for item in library['items'])
            check('Untagged MP3 imports with placeholders, no artwork and no audio rewrite')
            other,_ = request('/admin/api/playlists',json.dumps({'name':'  Рок <live>  '}).encode(),playlist_headers,status=201)
            other=other['playlist']; assert other['name']=='Рок <live>'
            request('/admin/api/playlists',json.dumps({'name':'рок <LIVE>'}).encode(),playlist_headers,status=409)
            request('/admin/api/playlists/'+other['id']+'/tracks',json.dumps({'revision':0,'ids':[second['id'],third['id']],'action':'move'}).encode(),playlist_headers,status=204)
            assert request('/admin/api/library?playlist='+other['id'])[0]['total']==2
            assert request('/admin/api/library?playlist=unassigned')[0]['total']==0
            with sqlite3.connect(lab/'data/vachacast.sqlite3') as connection:
                assert all(row[0]==first['id'] for row in connection.execute('SELECT track_id FROM queue'))
            request('/admin/api/playlists/'+other['id']+'/tracks',json.dumps({'revision':0,'ids':[first['id']],'action':'move'}).encode(),playlist_headers,status=409)
            request('/admin/api/playlists/'+other['id']+'/tracks',json.dumps({'revision':1,'ids':[first['id'],'0'*64],'action':'move'}).encode(),playlist_headers,status=409)
            assert request('/admin/api/library?playlist='+other['id'])[0]['total']==2
            destination,_=request('/admin/api/playlists',json.dumps({'name':'Destination'}).encode(),playlist_headers,status=201)
            destination=destination['playlist']
            request('/admin/api/playlists/'+destination['id']+'/tracks',json.dumps({'revision':0,'ids':[third['id']],'action':'move'}).encode(),playlist_headers,status=204)
            assert request('/admin/api/library?playlist='+other['id'])[0]['total']==1
            assert request('/admin/api/library?playlist='+destination['id'])[0]['total']==1
            assert len(request('/admin/api/library?playlist='+destination['id'])[0]['items'][0]['playlists'])==1
            assert (lab/'data/library'/(third['id']+'.mp3')).exists()
            request('/admin/api/playlists/'+other['id']+'/tracks',json.dumps({'revision':2,'ids':[third['id']],'action':'move'}).encode(),playlist_headers,status=204)
            check('Exclusive moves remove old assignments and queue entries; stale/mixed-invalid batches stay atomic; audio stays unchanged')


            track_url = '/admin/api/tracks/' + first['id']
            detail, _ = request(track_url)
            assert detail['source_filename'] == original_name
            anonymous = urllib.request.build_opener()
            request(track_url, client=anonymous, status=401)
            request(track_url + '/audio', client=anonymous, status=401)
            ranged, range_headers = request(track_url + '/audio', headers={'Range': 'bytes=0-4095'}, status=206)
            assert ranged == mp3[:4096] and range_headers['Content-Range'].startswith('bytes 0-4095/')
            _, head_headers = request(track_url + '/audio', method='HEAD')
            assert int(head_headers['Content-Length']) == len(mp3)
            assert 'media-src' in request('/admin')[1]['Content-Security-Policy']
            check('Authenticated preview supports exact-byte ranges and HEAD; anonymous access denied')

            mutation = {'Content-Type': 'application/json', 'X-VachaCast-CSRF': csrf}
            edit = {'revision': detail['revision'], 'artist': 'Новая группа', 'title': '<img src=x> Edited', 'album': 'Новый альбом'}
            request(track_url, json.dumps(edit).encode(), {'Content-Type': 'application/json'}, status=403)
            request(track_url, json.dumps(edit).encode(), {**mutation, 'Origin': 'https://evil.invalid'}, status=403)
            changed, _ = request(track_url, json.dumps(edit).encode(), mutation)
            assert changed['track']['artist'] == edit['artist'] and changed['revision'] != detail['revision']
            request(track_url, json.dumps(edit).encode(), mutation, status=409)
            request(track_url, json.dumps({**edit, 'revision': changed['revision'], 'title': ''}).encode(), mutation, status=400)
            assert stored.read_bytes() == mp3
            check('Metadata edit preserves audio, rejects empty fields, stale versions and cross-origin/CSRF requests')

            previous_art = first['art']
            for extension in ['png', 'jpg', 'webp']:
                image = fixtures / 'cover-0.png'
                if extension != 'png':
                    image = lab / ('new-cover.' + extension)
                    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(fixtures / 'cover-0.png'), '-frames:v', '1', '-threads', '1', str(image)], check=True, capture_output=True)
                current, _ = request(track_url)
                replaced, _ = request(track_url + '/cover', image.read_bytes(), {**upload_headers, 'X-VachaCast-Revision': current['revision']})
                assert replaced['track']['art'].endswith('.webp')
                picture, _ = request(replaced['track']['art'])
                assert replaced['track']['art'] == '/covers/' + hashlib.sha256(picture).hexdigest() + '.webp'
            current, _ = request(track_url)
            for width,height in [(1200,600),(600,1200)]:
                image = lab / f'crop-{width}-{height}.png'
                # Green center, red/blue outer strips: only a central square is all green.
                pixels = bytearray()
                for y in range(height):
                    for x in range(width):
                        coordinate = x if width > height else y
                        pixels.extend((255,0,0) if coordinate < 300 else (0,0,255) if coordinate >= 900 else (0,204,0))
                subprocess.run(['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{width}x{height}','-i','pipe:0','-frames:v','1',str(image)],input=bytes(pixels),check=True,capture_output=True)
                current,_ = request(track_url)
                replaced,_ = request(track_url+'/cover',image.read_bytes(),{**upload_headers,'X-VachaCast-Revision':current['revision']})
                normalized = lab/'data'/replaced['track']['art'].lstrip('/')
                probe = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(normalized)]))['streams'][0]
                assert (probe['width'],probe['height']) == (600,600)
                rgb = subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(normalized),'-vf','scale=1:1','-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'])
                assert rgb[1]>170 and rgb[0]<35 and rgb[2]<35, list(rgb)
                assert request(track_url)[0]['source_filename'] == original_name
                current = replaced
            check('Filename survives editing; landscape and portrait covers crop the center to 600x600 rather than stretch or pad')
            cover_headers = {**upload_headers, 'X-VachaCast-Revision': current['revision']}
            request(track_url + '/cover', b'<svg xmlns="http://www.w3.org/2000/svg"/>', cover_headers, status=400)
            request(track_url + '/cover', cover.read_bytes(), cover_headers, status=400)
            request(track_url + '/cover', (fixtures / 'cover-0.png').read_bytes(), {**cover_headers, 'X-VachaCast-Revision': 'stale'}, status=409)
            removed, _ = request(track_url + '/cover/remove', json.dumps({'revision': current['revision']}).encode(), mutation)
            assert removed['track']['art'] == '/covers/fallback.svg' and stored.read_bytes() == mp3
            assert (lab / 'data' / previous_art.lstrip('/')).is_file()
            wait_empty(lab / 'data/admin-cover')
            check('JPEG/PNG/WebP covers are normalized, versioned and removable; SVG, oversized dimensions and stale edits rejected')

            playing, _ = request('/api/nowplaying')
            active_id = playing['now_playing']['song']['id']
            active, _ = request('/admin/api/tracks/' + active_id)
            blocked, _ = request('/admin/api/tracks/' + active_id + '/delete', json.dumps({'revision': active['revision']}).encode(), mutation, status=409)
            assert blocked['error'] == 'on_air'
            target = third if third['id'] != active_id else second
            target_url = '/admin/api/tracks/' + target['id']
            target_detail, _ = request(target_url)
            target_file = lab / 'data/library' / (target['id'] + '.mp3')
            original_target = target_file.read_bytes()
            with sqlite3.connect(lab / 'data/vachacast.sqlite3') as connection:
                connection.execute('INSERT INTO queue(track_id) VALUES(?)', [target['id']])
            request(target_url + '/delete', json.dumps({'revision': target_detail['revision']}).encode(), mutation, status=204)
            request(target_url, status=404)
            request(target_url + '/audio', status=404)
            assert not target_file.exists()
            assert any(path.read_bytes() == original_target for path in (lab / 'data/trash').glob('*/audio.mp3'))
            with sqlite3.connect(lab / 'data/vachacast.sqlite3') as connection:
                assert connection.execute('SELECT enabled FROM tracks WHERE id=?', [target['id']]).fetchone()[0] == -1
                assert connection.execute('SELECT count(*) FROM queue WHERE track_id=?', [target['id']]).fetchone()[0] == 0
            restore_fields = base64.b64encode(json.dumps({'artist': target['artist'], 'title': target['title'], 'album': target['album']}).encode()).decode()
            restored_job, _ = request('/admin/api/uploads', original_target, {**upload_headers, 'X-VachaCast-Metadata': restore_fields}, status=202)
            restored = done(restored_job)['track']
            assert restored['id'] != target['id']
            assert (lab / 'data/library' / (restored['id'] + '.mp3')).read_bytes() == original_target
            assert not target_file.exists()
            restored_library=request('/admin/api/library')[0]
            assert next(item for item in restored_library['items'] if item['id']==restored['id'])['playlists']==[]
            assert restored_library['total'] == 3
            check('Playing-track protection, queue removal, recoverable trash and re-upload of a deleted track')
            playing,_=request('/api/nowplaying'); current_id=playing['now_playing']['song']['id']
            protected,_=request('/admin/api/tracks/'+current_id)
            selected=[{'id':current_id,'revision':protected['revision']}]
            request('/admin/api/tracks/delete',json.dumps({'tracks':selected}).encode(),{'Content-Type':'application/json'},status=403)
            request('/admin/api/tracks/delete',json.dumps({'tracks':selected}).encode(),{**mutation,'Origin':'https://evil.invalid'},status=403)
            bad=[{'id':current_id,'revision':'stale'}]
            request('/admin/api/tracks/delete',json.dumps({'tracks':bad}).encode(),mutation,status=409)
            spared,_=request('/admin/api/tracks/delete',json.dumps({'tracks':selected}).encode(),mutation)
            assert spared['deleted']==0 and spared['kept'][0]['id']==current_id
            large,_=request('/admin/api/tracks/delete',json.dumps({'tracks':selected*100}).encode(),mutation)
            assert large['deleted']==0 and len(large['kept'])==1
            request('/admin/api/tracks/delete',json.dumps({'tracks':selected*101}).encode(),mutation,status=400)
            request('/admin/api/tracks/delete',json.dumps({'tracks':selected+[{'id':'0'*64,'revision':'stale'}]}).encode(),mutation,status=409)
            deleting,_=request('/admin/api/playlists',json.dumps({'name':'Delete with current playback'}).encode(),mutation,status=201)
            deleting=deleting['playlist']
            others=request('/admin/api/library')[0]['items'];victim=next(t for t in others if t['id']!=current_id)
            request('/admin/api/playlists/'+deleting['id']+'/tracks',json.dumps({'revision':0,'ids':[current_id,victim['id']],'action':'move'}).encode(),mutation,status=204)
            request('/admin/api/playlists/'+deleting['id']+'/delete',json.dumps({'revision':0}).encode(),mutation,status=409)
            request('/admin/api/playlists/'+deleting['id']+'/delete',json.dumps({'revision':1}).encode(),{'Content-Type':'application/json'},status=403)
            # A sufficiently long synthetic current track keeps the on-air guard deterministic.
            assert request('/api/nowplaying')[0]['now_playing']['song']['id']==current_id
            result,_=request('/admin/api/playlists/'+deleting['id']+'/delete',json.dumps({'revision':1}).encode(),mutation)
            assert result['playlist_deleted'] and result['deleted']==1 and result['kept'][0]['id']==current_id
            assert request('/admin/api/library?playlist=main')[0]['items'][0]['id']==current_id
            assert (lab/'data/library'/(current_id+'.mp3')).exists() and not (lab/'data/library'/(victim['id']+'.mp3')).exists()
            request('/admin/api/library?playlist='+deleting['id'],status=404)
            assert request('/api/nowplaying')[0]['now_playing']['song']['id']==current_id
            check('Bulk deletion requires auth/CSRF and current revisions; playlist deletion keeps on-air audio in main without interrupting playback and trashes other tracks')


            wait_empty(lab / 'data/admin-upload')
            wait_empty(lab / 'data/incoming')
            sock = socket.create_connection(('127.0.0.1', port), timeout=3)
            raw = f'POST /admin/api/uploads HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {cookies}\r\nX-VachaCast-CSRF: {csrf}\r\nContent-Type: application/octet-stream\r\nTransfer-Encoding: chunked\r\n\r\n10\r\n0123456789abcdef\r\n'
            sock.sendall(raw.encode()); time.sleep(.1); sock.close(); time.sleep(.2)
            wait_empty(lab / 'data/admin-upload')
            check('Failed and interrupted web uploads clean their temporary files')

            assert before_hashes == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in fixtures.iterdir()}
            deadline = time.monotonic() + 10
            while stream_result['bytes'] < 65536:
                assert time.monotonic() < deadline and not stream_result['errors'], stream_result
                time.sleep(.1)
            assert not stream_result['errors'], stream_result
            deadline = time.monotonic() + 15
            while True:
                try:
                    health, _ = request('/healthz')
                    assert health['healthy']
                    break
                except AssertionError:
                    assert time.monotonic() < deadline
                    time.sleep(.2)
            check('Real MP3 stream continues through imports; HLS health is fresh; source fixtures unchanged')
            request('/admin/api/logout', b'', {'X-VachaCast-CSRF': 'wrong'}, status=403)
            request('/admin/api/logout', b'', {'X-VachaCast-CSRF': csrf}, status=204)
            request('/admin/api/library', status=401)
            request('/admin/api/uploads/' + job['id'], status=401)
            for _ in range(5):
                request('/admin/api/login', b'{"password":"wrong"}', {'Content-Type': 'application/json'}, status=401)
            request('/admin/api/login', json.dumps({'password': password}).encode(), {'Content-Type': 'application/json'}, status=429)
            check('Logout invalidates access and repeated failed logins are throttled')
            report.update(passed=True, imported_tracks=3, mp3_source_bytes_unchanged=True,
                          original_fixtures_unchanged=True, stream_bytes_observed=stream_result['bytes'], stream_errors=stream_result['errors'])
        finally:
            stopped.set()
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
    (private / 'admin-integration.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
