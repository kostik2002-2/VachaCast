"""Exercise the administration UI against a new isolated local engine.

Requires Playwright, a local browser, FFmpeg and the compiled Linux engine.
Creates only synthetic test tracks. Screenshots and raw reports stay private.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def drop_files(page, paths, selector='#upload-dropzone'):
    data = [{'name': path.name, 'data': base64.b64encode(path.read_bytes()).decode()} for path in paths]
    transfer = page.evaluate_handle("""files => {
      const transfer = new DataTransfer();
      for (const file of files) transfer.items.add(new File([Uint8Array.from(atob(file.data), c => c.charCodeAt(0))], file.name));
      return transfer;
    }""", data)
    try:
        for name in ['dragenter', 'dragover', 'drop']:
            page.dispatch_event(selector, name, {'dataTransfer': transfer})
    finally:
        transfer.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--executable', type=Path)
    parser.add_argument('--channel', default='chromium')
    parser.add_argument('--headed', action='store_true')
    args = parser.parse_args()
    (ROOT / 'private').mkdir(exist_ok=True)
    report = {'passed': False, 'views': [], 'checks': []}
    with tempfile.TemporaryDirectory(dir=ROOT / 'private', prefix='admin-browser-') as directory:
        lab = Path(directory)
        fixtures = lab / 'fixtures'
        subprocess.run(['python3', str(ROOT / 'tools/generate_fixtures.py'), str(fixtures)], check=True, capture_output=True)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        password = secrets.token_hex(24)
        env = {**os.environ, 'VACHACAST_DATA': str(lab / 'data'), 'VACHACAST_SITE': str(lab / 'site'),
               'VACHACAST_BIND': f'127.0.0.1:{port}', 'VACHACAST_ICECAST': '127.0.0.1:1',
               'VACHACAST_SOURCE_PASSWORD': secrets.token_hex(24), 'VACHACAST_ADMIN_PASSWORD': password,
               'VACHACAST_ADMIN_SECURE_COOKIE': 'false'}
        log = (lab / 'engine.log').open('wb')
        engine = subprocess.Popen([str(args.binary.resolve()), 'serve'], env=env, cwd=ROOT, stdout=log, stderr=log)
        try:
            base = f'http://127.0.0.1:{port}'
            deadline = time.monotonic() + 10
            while True:
                assert engine.poll() is None
                try:
                    urllib.request.urlopen(base + '/api/status', timeout=1).close()
                    break
                except OSError:
                    assert time.monotonic() < deadline
                    time.sleep(.05)
            with sync_playwright() as p:
                launch = {'headless': not args.headed}
                if args.executable:
                    launch['executable_path'] = str(args.executable.resolve())
                elif args.channel != 'chromium':
                    launch['channel'] = args.channel
                browser = p.chromium.launch(**launch)
                try:
                    report['browser_version'] = browser.version
                    page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                    errors, csp_errors, external_requests = [], [], []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('console', lambda message: csp_errors.append(message.text) if message.type == 'error' and ('Content Security Policy' in message.text or 'Refused to' in message.text) else None)
                    page.on('request', lambda r: external_requests.append(r.url) if not r.url.startswith(base + '/') else None)
                    page.goto(base + '/admin', wait_until='domcontentloaded')
                    page.locator('#login-view').wait_for(state='visible')
                    page.locator('#password').fill('wrong-password')
                    page.locator('#login-button').click()
                    page.locator('#login-error').filter(has_text='Неверный пароль').wait_for()
                    page.locator('#password').fill(password)
                    page.locator('#login-button').click()
                    page.wait_for_url(base + '/admin/air')
                    page.locator('.admin-header-nav a[href="/admin"]').click()
                    page.locator('#workspace').wait_for(state='visible')
                    page.locator('#empty').filter(has_text='первый файл').wait_for()
                    cookies = browser.contexts[0].cookies()
                    assert any(c['name'] == 'vachacast_admin' and c['httpOnly'] and c['sameSite'] == 'Strict' for c in cookies)
                    report['checks'].append('Login form, wrong password, session cookie and empty library')

                    with page.expect_file_chooser() as chooser:
                        page.locator('#upload-dropzone').focus()
                        page.keyboard.press('Enter')
                    assert chooser.value.is_multiple()
                    chooser.value.set_files([])
                    drop_files(page, [fixtures / 'test-1.mp3'], 'body')
                    expect(page.locator('#tracks tr')).to_have_count(0)
                    report['checks'].append('Keyboard-accessible picker; cancellation/outside drop do not upload or navigate')
                    page.locator('#audio-file').set_input_files(str(fixtures / 'test-1.mp3'))
                    page.locator('#upload-status').filter(has_text='Трек загружен:').wait_for(timeout=30000)
                    expect(page.locator('#tracks tr')).to_have_count(1)
                    assert 'Synthetic chord 330 Hz' in page.locator('#tracks').inner_text()
                    page.locator('#audio-file').set_input_files(str(fixtures / 'test-1.mp3'))
                    page.locator('#upload-status').filter(has_text='Трек загружен:').wait_for(timeout=30000)
                    expect(page.locator('#tracks tr')).to_have_count(2)
                    def remove_duplicate_copy(remaining):
                        page.locator('#nav-duplicates').click()
                        expect(page.locator('#tracks tr')).to_have_count(2)
                        page.once('dialog', lambda dialog: dialog.accept())
                        page.locator('#tracks .track-actions button').last.click()
                        expect(page.locator('#tracks tr')).to_have_count(0)
                        expect(page.locator('#empty')).to_have_text('Дубликатов нет.')
                        page.locator('#nav-all').click()
                        expect(page.locator('#tracks tr')).to_have_count(remaining)
                    remove_duplicate_copy(1)
                    page.locator('#audio-file').set_input_files(str(fixtures / 'invalid-192.mp3'))
                    page.locator('#upload-status').filter(has_text='Нужен MP3').wait_for(timeout=30000)
                    report['checks'].append('Repeated MP3 upload accepted; duplicate view deletes one copy; invalid bitrate rejected')

                    title = '<img src=x onerror="document.body.dataset.injected=1">'
                    tagged_flac = fixtures / 'html-tags.flac'
                    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(fixtures / 'test-0.flac'),
                                    '-map', '0', '-c', 'copy', '-metadata', 'artist=Тестовая Группа',
                                    '-metadata', 'title=' + title, '-metadata', 'album=Тестовый альбом',
                                    str(tagged_flac)], check=True, capture_output=True)
                    page.locator('#audio-file').set_input_files(str(tagged_flac))
                    page.locator('#upload-status').filter(has_text='Трек загружен:').wait_for(timeout=30000)
                    expect(page.locator('#tracks tr')).to_have_count(2)
                    assert page.locator('body').get_attribute('data-injected') is None
                    assert title in page.locator('#tracks').inner_text()
                    assert page.locator('#tracks img').count() == 2
                    page.locator('#search').fill('тестовая группа')
                    expect(page.locator('#tracks tr')).to_have_count(1)
                    expect(page.locator('#tracks')).to_contain_text('Тестовая Группа')
                    page.locator('#search').fill('такого трека нет')
                    page.locator('#empty').filter(has_text='ничего не найдено').wait_for()
                    page.locator('#search').fill('')
                    expect(page.locator('#tracks tr')).to_have_count(2)
                    report['checks'].append('FLAC automatic upload, per-file tags, Unicode search and safe rendering of HTML-like tags')
                    # A real mixed batch continues after server rejection, duplicate and local validation.
                    batch_flac = fixtures / 'batch-new.flac'
                    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                                    'sine=frequency=523.25:duration=2', '-ar', '44100', '-ac', '2',
                                    '-metadata', 'artist=Batch artist', '-metadata', 'title=Batch FLAC',
                                    str(batch_flac)], check=True, capture_output=True)
                    selected = [str(fixtures / 'invalid-192.mp3'), str(fixtures / 'test-1.mp3'),
                                str(batch_flac), str(fixtures / 'test-2.mp3')]
                    drop_files(page, [Path(path) for path in selected])
                    expect(page.locator('#upload-dropzone')).to_be_enabled(timeout=60000)
                    expect(page.locator('#upload-status')).to_have_text('Загружено: 3. Ошибок: 1.')
                    assert page.locator('#upload-queue li').evaluate_all('(rows)=>rows.map(r=>r.dataset.state)') == ['failed', 'completed', 'completed', 'completed']
                    expect(page.locator('#tracks tr')).to_have_count(5)
                    remove_duplicate_copy(4)
                    assert 'Batch artist' in page.locator('#tracks').inner_text()
                    assert page.locator('#artist, #title, #album, #upload-button').count() == 0
                    report['checks'].append('Automatic drag-and-drop mixed batch: invalid bitrate, duplicate, FLAC, MP3; individual tags and per-file results')

                    assert page.locator('#preview-panel, #preview-audio, audio').count() == 0
                    assert page.get_by_role('button', name='Прослушать', exact=False).count() == 0
                    expect(page.locator('#tracks .bi-pencil-square')).to_have_count(4)
                    expect(page.locator('#tracks .bi-trash')).to_have_count(4)
                    for selector in ['.track-title-link', '.track-cover-link', '.actions-group a']:
                        row = page.locator('#tracks tr').filter(has=page.get_by_role('link', name='Batch FLAC', exact=True))
                        row.locator(selector).click()
                        page.locator('#editor-workspace').wait_for(state='visible')
                        expect(page.locator('#edit-title')).to_have_value('Batch FLAC')
                        if selector != '.actions-group a':
                            page.get_by_role('link', name='← Медиатека', exact=True).click()
                            page.locator('#workspace').wait_for(state='visible')
                    page.locator('#editor-audio').evaluate('(audio)=>audio.play()')
                    page.wait_for_function('() => document.querySelector("#editor-audio").currentTime > 0.2')
                    page.locator('#editor-audio').evaluate('(audio)=>audio.pause()')
                    expect(page.locator('#source-filename')).to_have_text('batch-new.flac')
                    edited_title = '<img src=x> Edited batch'
                    page.locator('#edit-artist').fill('Изменённая группа')
                    page.locator('#edit-title').fill(edited_title)
                    page.locator('#save-metadata').click()
                    expect(page.locator('#metadata-status')).to_have_text('Данные сохранены.')
                    drop_files(page, [fixtures / 'cover-1.png'], '#cover-dropzone')
                    expect(page.locator('#cover-status')).to_have_text('Обложка сохранена.', timeout=30000)
                    assert not page.locator('#edit-cover').get_attribute('src').endswith('fallback.svg')
                    page.locator('#remove-cover').click()
                    expect(page.locator('#cover-status')).to_have_text('Обложка убрана.')
                    expect(page.locator('#edit-cover')).to_have_attribute('src', '/covers/fallback.svg')
                    page.locator('#cover-file').set_input_files({'name': 'invalid.png', 'mimeType': 'image/png', 'buffer': b'not a picture'})
                    expect(page.locator('#editor-error')).to_contain_text('не прошла проверку', timeout=30000)
                    for name, size in [('desktop', {'width': 1440, 'height': 1000}), ('mobile', {'width': 390, 'height': 844})]:
                        page.set_viewport_size(size)
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                        page.screenshot(path=str(ROOT / 'private' / f'editor-{name}.png'), full_page=True)
                    page.get_by_role('link', name='← Медиатека', exact=True).click()
                    page.locator('#workspace').wait_for(state='visible')
                    expect(page.locator('#tracks')).to_contain_text(edited_title)
                    assert page.locator('#tracks img').count() == 4
                    page.once('dialog', lambda dialog: dialog.dismiss())
                    page.get_by_role('button', name='Удалить ' + edited_title, exact=True).click()
                    expect(page.get_by_role('button', name='Удалить ' + edited_title, exact=True)).to_be_enabled()
                    expect(page.locator('#tracks tr')).to_have_count(4)
                    page.once('dialog', lambda dialog: dialog.accept())
                    page.get_by_role('button', name='Удалить ' + edited_title, exact=True).click()
                    expect(page.locator('#tracks tr')).to_have_count(3)
                    page.locator('#audio-file').set_input_files(str(batch_flac))
                    expect(page.locator('#upload-dropzone')).to_be_enabled(timeout=30000)
                    expect(page.locator('#upload-status')).to_contain_text('Трек загружен:')
                    expect(page.locator('#tracks tr')).to_have_count(4)
                    report['checks'].append('List without playback; Bootstrap icons; title/art/icon navigation; editor audio, save/cover/remove/rejection, safe metadata, deletion cancel/confirm and re-upload restore')

                    # Client-side invalid files do not prevent the later valid/duplicate file.
                    page.locator('#audio-file').set_input_files([
                        {'name': '<img src=x>.txt', 'mimeType': 'text/plain', 'buffer': b'invalid'},
                        {'name': 'empty.mp3', 'mimeType': 'audio/mpeg', 'buffer': b''},
                        {'name': 'repeat.mp3', 'mimeType': 'audio/mpeg', 'buffer': (fixtures / 'test-1.mp3').read_bytes()}])
                    expect(page.locator('#upload-dropzone')).to_be_enabled(timeout=30000)
                    expect(page.locator('#upload-status')).to_have_text('Загружено: 1. Ошибок: 2.')
                    remove_duplicate_copy(4)
                    assert page.locator('#upload-queue img').count() == 0
                    assert '<img src=x>.txt' in page.locator('#upload-queue').inner_text()
                    report['checks'].append('Invalid extension and empty file rejected separately; filename rendered as text')

                    # An uncertain transport or busy server stops unsent files, without automatic retries.
                    for response_kind in ['busy', 'network']:
                        seen = []
                        def fail_upload(route):
                            seen.append(route.request.url)
                            if response_kind == 'busy':
                                route.fulfill(status=409, content_type='application/json',
                                              body=json.dumps({'message': 'Дождитесь завершения текущей загрузки'}))
                            else:
                                route.abort('failed')
                        page.route('**/admin/api/uploads', fail_upload)
                        page.locator('#audio-file').set_input_files([str(fixtures / 'test-1.mp3'), str(fixtures / 'test-2.mp3')])
                        expect(page.locator('#upload-dropzone')).to_be_enabled(timeout=10000)
                        expect(page.locator('#upload-status')).to_contain_text('Не отправлено: 1.')
                        assert seen and len(seen) == 1
                        assert page.locator('#upload-queue li').evaluate_all('(rows)=>rows.map(r=>r.dataset.state)') == ['failed', 'stopped']
                        page.unroute('**/admin/api/uploads', fail_upload)
                    report['checks'].append('Busy-server and connection-loss cases stop the batch after one request without replay')
                    for image in page.locator('#tracks img').all():
                        image.evaluate('(image)=>image.decode()')
                    for name, size in [('desktop', {'width': 1440, 'height': 1000}), ('mobile', {'width': 390, 'height': 844})]:
                        page.set_viewport_size(size)
                        page.wait_for_timeout(300)
                        layout = page.evaluate("""()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,tracks:document.querySelectorAll('#tracks tr').length,uploadEnabled:!document.querySelector('#upload-dropzone').disabled})""")
                        assert layout['width'] >= layout['scrollWidth'] and layout['tracks'] == 4 and layout['uploadEnabled'], layout
                        page.screenshot(path=str(ROOT / 'private' / f'admin-{name}.png'), full_page=True)
                        report['views'].append({'name': name, **layout})
                    page.reload(wait_until='domcontentloaded')
                    page.locator('#workspace').wait_for(state='visible')
                    expect(page.locator('#tracks tr')).to_have_count(4)
                    # Different untagged tracks of equal duration must all import successfully.
                    missing_files = []
                    for index, extension in enumerate(['mp3', 'flac', 'mp3', 'flac']):
                        path = fixtures / f'missing-{index}.{extension}'
                        command = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                                   f'sine=frequency={701 + index}:duration=2']
                        if index == 3:
                            command += ['-i', str(fixtures / 'cover-1.png'), '-map', '0:a', '-map', '1:v', '-disposition:v', 'attached_pic', '-c:v', 'png']
                        command += ['-ar', '44100', '-ac', '2']
                        command += ['-c:a', 'libmp3lame', '-b:a', '320k'] if extension == 'mp3' else ['-c:a', 'flac']
                        command += ['-map_metadata', '-1']
                        if index == 2:
                            command += ['-metadata', 'artist=Есть группа', '-metadata', 'title=Есть название']
                        subprocess.run(command + [str(path)], check=True, capture_output=True)
                        missing_files.append(path)
                    page.locator('#audio-file').set_input_files([str(path) for path in missing_files])
                    expect(page.locator('#upload-dropzone')).to_be_enabled(timeout=60000)
                    expect(page.locator('#upload-status')).to_have_text('Загружено: 4. Ошибок: 0.')
                    expect(page.locator('#tracks tr')).to_have_count(8)
                    records = browser.contexts[0].request.get(base + '/admin/api/library').json()['items']
                    unidentified = [track for track in records if track['artist'] == track['title'] == track['album'] == 'Без названия']
                    assert len(unidentified) == 3
                    assert sum(track['art'] == '/covers/fallback.svg' for track in unidentified) == 2
                    partial = next(track for track in records if track['title'] == 'Есть название')
                    assert partial['artist'] == 'Есть группа' and partial['album'] == 'Без названия'
                    assert 'Без' in browser.contexts[0].request.get(base + '/covers/fallback.svg').text()
                    for track in unidentified:
                        assert any(track['id'] in row.get_attribute('href') for row in page.locator('#tracks .track-title-link').all())
                    for path in missing_files:
                        if path.suffix == '.mp3':
                            # Match by original frame-based hash through the import result ordering in upload queue is unnecessary;
                            # compare against every original MP3 stored in this isolated lab.
                            assert any(audio.read_bytes() == path.read_bytes() for audio in (lab / 'data/library').glob('*.mp3'))
                    raw = next(track for track in unidentified if track['art'] == '/covers/fallback.svg')
                    page.locator('.track-title-link[href="/admin/tracks/' + raw['id'] + '"]').click()
                    page.locator('#editor-workspace').wait_for(state='visible')
                    for selector in ['#edit-artist', '#edit-title', '#edit-album']:
                        expect(page.locator(selector)).to_have_value('Без названия')
                    page.locator('#cover-file').set_input_files(str(fixtures / 'cover-1.png'))
                    expect(page.locator('#cover-status')).to_have_text('Обложка сохранена.', timeout=30000)
                    page.locator('#edit-title').fill('Исправленное название')
                    page.locator('#save-metadata').click()
                    expect(page.locator('#metadata-status')).to_have_text('Данные сохранены.')
                    page.get_by_role('link', name='← Медиатека', exact=True).click()
                    page.locator('#workspace').wait_for(state='visible')
                    expect(page.locator('#tracks')).to_contain_text('Исправленное название')
                    report['checks'].append('Equal-duration untagged MP3/FLAC and partial tags import with placeholders; existing artwork/tags retained; MP3 bytes unchanged; editor corrections succeed')
                    page.locator('#logout').click()
                    page.locator('#login-view').wait_for(state='visible')
                    page.reload(wait_until='domcontentloaded')
                    page.locator('#login-view').wait_for(state='visible')
                    assert not [c for c in browser.contexts[0].cookies() if c['name'] == 'vachacast_admin']
                    assert not errors and not csp_errors and not external_requests, (errors, csp_errors, external_requests)
                    report['checks'].append('Desktop/mobile layout, session reload, logout and local-only resources')
                    report.update(passed=True, page_errors=errors, csp_errors=csp_errors, external_requests=external_requests)
                finally:
                    browser.close()
        finally:
            engine.terminate()
            engine.wait(timeout=10)
    (ROOT / 'private/admin-browser.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
