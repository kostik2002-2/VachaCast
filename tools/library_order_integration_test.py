"""Check library sorting before pagination with isolated, disabled metadata fixtures.

No music imports, live station or external service is used. Fixtures are disabled
so no synthetic metadata row can enter playback, even in the main playlist.
"""
import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import tempfile
import time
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
    args = parser.parse_args()
    binary = args.binary.resolve()
    (ROOT / 'private').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'private', prefix='library-order-') as directory:
        lab = Path(directory)
        password = secrets.token_hex(24)
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        env = {**os.environ, 'VACHACAST_DATA': str(lab / 'data'),
               'VACHACAST_SITE': str(lab / 'site'), 'VACHACAST_BIND': f'127.0.0.1:{port}',
               'VACHACAST_ICECAST': '127.0.0.1:1', 'VACHACAST_SOURCE_PASSWORD': secrets.token_hex(24),
               'VACHACAST_ADMIN_PASSWORD': password, 'VACHACAST_ADMIN_SECURE_COOKIE': 'false'}
        subprocess.run([str(binary), 'check'], env=env, check=True, capture_output=True)
        # Reverse IDs versus alphabetical names: an ID sort or per-page sort fails.
        artists = [f'Artist {i:03}' for i in range(70)] + [f'Группа {i:03}' for i in range(50)]
        rows = []
        with sqlite3.connect(lab / 'data/vachacast.sqlite3') as db:
            db.execute("INSERT INTO playlists(id,name,name_key) VALUES('sort-test','Sort test','sort test')")
            db.execute("UPDATE playlists SET name='Основной плейлист',name_key='основной плейлист' WHERE id='main'")
            for index, artist in enumerate(artists):
                identifier = f'{len(artists)-index:064x}'
                title = f'Track {index:03}'
                db.execute('INSERT INTO tracks(id,artist,title,album,art,duration,path,audio_hash,metadata_hash,enabled) VALUES(?,?,?,?,?,?,?,?,?,0)',
                           (identifier, artist, title, 'Sort batch', '/covers/fallback.svg', 30.,
                            f'library/{identifier}.mp3', identifier, 'metadata-' + identifier))
                membership = 'main' if index % 3 == 0 else 'sort-test' if index % 3 == 1 else None
                if membership:
                    db.execute('INSERT INTO playlist_tracks(playlist_id,track_id) VALUES(?,?)', (membership, identifier))
                rows.append({'id': identifier, 'artist': artist, 'membership': membership})
            snapshot = db.execute('SELECT * FROM tracks ORDER BY id').fetchall()
        jar = http.cookiejar.CookieJar()
        client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def get(path):
            with client.open(base + path, timeout=5) as response:
                return json.load(response)

        with (lab / 'engine.log').open('wb') as log:
            engine = subprocess.Popen([str(binary), 'serve'], env=env, cwd=ROOT, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 10
                while True:
                    assert engine.poll() is None
                    try:
                        get('/api/status')
                        break
                    except OSError:
                        assert time.monotonic() < deadline
                        time.sleep(.05)
                request = urllib.request.Request(base + '/admin/api/login',
                    json.dumps({'password': password}).encode(), {'Content-Type': 'application/json'})
                with client.open(request, timeout=5) as response:
                    assert response.status == 200
                checks = []
                for playlist in ['all', 'main', 'sort-test', 'unassigned']:
                    expected = [row for row in rows if playlist == 'all'
                                or (playlist == 'unassigned' and row['membership'] is None)
                                or row['membership'] == playlist]
                    for search in ['', 'Sort batch']:
                        found = []
                        for page in range((len(expected) + 19) // 20):
                            data = get('/admin/api/library?' + urllib.parse.urlencode(
                                {'playlist': playlist, 'search': search, 'page': page}))
                            assert data['total'] == len(expected) and data['page_size'] == 20
                            assert data['media_stats'] == {'tracks':120,'artists':120,'albums':120}
                            assert data['playlists'][0]['name'] == 'Основная ротация' and data['playlists'][0]['revision'] == 1
                            found.extend(data['items'])
                        assert [row['id'] for row in found] == [row['id'] for row in expected], (playlist, search)
                        assert len({row['id'] for row in found}) == len(expected)
                        checks.append({'playlist': playlist, 'search': bool(search), 'tracks': len(found)})
                with sqlite3.connect(lab / 'data/vachacast.sqlite3') as db:
                    assert db.execute('SELECT * FROM tracks ORDER BY id').fetchall() == snapshot
                    assert db.execute('PRAGMA user_version').fetchone()[0] == 10
                report = {'passed': True, 'fixture_tracks': len(rows), 'global_pages': 6,
                          'checks': checks, 'stable_no_duplicates_or_omissions': True,
                          'track_records_unchanged': True, 'fixtures_disabled_no_audio_played': True, 'global_stats_stable_across_filters': True, 'legacy_main_renamed_once': True}
            finally:
                engine.terminate()
                engine.wait(timeout=10)
    (ROOT / 'private/library-order-integration.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
