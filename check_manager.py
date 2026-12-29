import base64
import contextlib
import http.client
import importlib.util
import io
import json
import re
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import threading
from types import ModuleType
from unittest.mock import patch
from urllib.parse import urlencode

if sys.platform == 'win32':
    sys.modules['fcntl'] = ModuleType('fcntl')
    sys.modules['fcntl'].LOCK_EX = 1
    sys.modules['fcntl'].LOCK_NB = 2
    sys.modules['fcntl'].flock = lambda *_: None
spec = importlib.util.spec_from_file_location('manager', Path(__file__).with_name('atm10-manager.py'))
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)

def stat_line(seconds, text):
    return f'{seconds} example-minecraft-host java[1373]: {text}'


stamp = 1797348060
spark = '[minecraft/MinecraftServer]: [\u26a1] '
entries = [
    stat_line(stamp, '[minecraft/PlayerList]: George joined the game'),
    stat_line(stamp+1, '[minecraft/MinecraftServer]: George joined the game'),
    stat_line(stamp+2, spark+'TPS from last 5s, 10s, 1m, 5m, 15m:'),
    stat_line(stamp+2, spark+'7.4, 8.9, 9.4, 9.1, 10.1'),
    stat_line(stamp+2, spark+'Tick durations (min/med/95%ile/max ms) from last 10s, 1m:'),
    stat_line(stamp+2, spark+'79.9/115.6/189.1/255.1; 79.9/126.0/183.8/296.6'),
    stat_line(stamp+121, spark+'https://spark.lucko.me/exampleFixture1'),
    stat_line(stamp+122, '[ForkJoinPool.commonPool-worker-211/INFO] [minecraft/MinecraftServer]: https://spark.lucko.me/exampleReport123'),
    stat_line(stamp+123, '[minecraft/MinecraftServer]: George left the game'),
    stat_line(stamp+124, '[minecraft/PlayerList]: Sam left the game'),
]
logins, samples, reports = manager.parse_statistics('\n'.join(entries))
assert logins == {'george': ['George', 2, stamp+1, stamp+123], 'sam': ['Sam', 0, None, stamp+124]}
assert samples == [{'at': stamp+2, 'tps': 9.4, 'median': 126.0, 'p95': 183.8}]
assert reports == {'exampleFixture1': stamp+121, 'exampleReport123': stamp+122}
with patch.object(manager.subprocess, 'run', return_value=manager.subprocess.CompletedProcess(
        [], 0, '\n'.join(reversed(entries)), '')) as journal:
    assert manager.statistics() == (logins, samples, reports, False)
    assert '--reverse' in journal.call_args.args[0]
assert manager.merge_player_activity(logins, {}) == {
    'george': ['George', 0, stamp+1, stamp+123], 'sam': ['Sam', 0, None, stamp+124]}
assert manager.merge_player_activity(logins, {'george': ['George', 1, stamp+125, None]})['george'] == [
    'George', 1, stamp+125, stamp+123]
with patch.object(manager.subprocess, 'run', return_value=manager.subprocess.CompletedProcess(
        [], 0, '\n'.join(reversed(entries)), '')), patch.object(manager, 'save') as persist:
    manager.remember_player_activity({})
    assert persist.call_args.kwargs['player_activity']['george'] == ['George', 0, stamp+1, stamp+123]
assert manager.sample_interval({}) == 15
assert manager.sample_interval({'statistics_sample_minutes': 0}) == 0

candidate = b'MANAGER_VERSION = "1.1.0"\n'
digest = manager.hashlib.sha256(candidate).hexdigest()
url = f'https://github.com/{manager.MANAGER_REPO}/releases/download/manager-v1.1.0/atm10-manager.py'
release = {'tag_name': 'manager-v1.1.0', 'assets': [
    {'name': 'atm10-manager.py', 'browser_download_url': url, 'digest': 'sha256:' + digest}]}
assert manager.manager_release([release]) == ('1.1.0', url, digest)
assert manager.manager_release([dict(release, prerelease=True)]) is None
assert manager.manager_release([dict(release, tag_name='v1.1.0')]) is None
with TemporaryDirectory() as temp:
    base = Path(temp)
    installed = base / 'manager.py'
    installed.write_bytes(b'prior')
    config_file = base / 'settings.json'
    config_file.write_text('{}')
    settings_file = config_file.read_bytes()
    services = ('atm10-dashboard.service', 'atm10-admin.service')
    with patch.object(manager, 'BASE', base), patch.object(manager, 'CONFIG', config_file), \
         patch.object(manager, 'manager_download', return_value=candidate), \
         patch.object(manager, 'restart_manager_dashboards', side_effect=[False, True, False, False]) as attempt, \
         patch.object(manager, 'systemctl') as rollback:
        try:
            manager.install_manager_release('1.1.0', url, '0'*64)
        except ValueError:
            assert installed.read_bytes() == b'prior'
        else:
            raise AssertionError('Invalid release checksum accepted')
        attempt.assert_not_called()
        manager.install_manager_release('1.1.0', url, digest)
        assert attempt.call_count == 2
        assert installed.read_bytes() == candidate
        assert (base / 'manager.py.previous').read_bytes() == b'prior'
        rollback.assert_not_called()
        installed.write_bytes(b'prior')
        try:
            manager.install_manager_release('1.1.0', url, digest)
        except RuntimeError:
            assert attempt.call_count == 4
            assert installed.read_bytes() == b'prior'
            assert config_file.read_bytes() == settings_file
            rollback.assert_called_once_with('restart', *services, check=False, timeout=30)
        else:
            raise AssertionError('Unhealthy dashboard did not trigger rollback')


with patch.object(manager, 'systemctl') as restart, \
     patch.object(manager, 'dashboard_ready', side_effect=[False, True, True]) as ready, \
     patch.object(manager.time, 'sleep'), patch.object(manager.time, 'monotonic', side_effect=range(30, 40)):
    assert manager.restart_manager_dashboards(services, '0.0.0.0')
    restart.assert_called_once_with('restart', *services, timeout=30)
    assert [call.args[:2] for call in ready.call_args_list] == [
        ('0.0.0.0', 8765), ('0.0.0.0', 8765), ('127.0.0.1', 8766)]


with TemporaryDirectory() as temp, patch.object(manager, 'BASE', Path(temp)):
    incoming = Path(temp) / 'incoming'
    nested = incoming / 'nested'
    nested.mkdir(parents=True)
    old = incoming / 'ServerFiles-8.6.zip'
    used = nested / 'ServerFiles-8.7.zip'
    future = nested / 'ServerFiles-8.8.zip'
    unknown = nested / 'my-world.zip'
    stale = nested / ('ServerFiles-8.8.' + 'x'*32 + '.part')
    fresh = incoming / ('ServerFiles-8.8.' + 'y'*32 + '.part')
    backup = Path(temp) / 'ServerFiles-8.6.zip'
    for entry in (old, used, future, unknown, stale, fresh, backup):
        entry.write_bytes(b'abc')
    current = manager.time.time()
    manager.os.utime(stale, (current - 8*86400, current - 8*86400))
    symlink = nested / 'ServerFiles-8.5.zip'
    try:
        symlink.symlink_to(backup)
    except OSError:
        pass
    assert manager.cleanup_uploads({'version': '8.7', 'pending': {'target': '8.8'}}, current) == (0, 0)
    assert manager.cleanup_uploads({'version': '8.7'}, current) == (3, 9)
    assert all(not item.exists() for item in (old, used, stale))
    assert all(item.exists() for item in (future, unknown, fresh, backup))
    assert not symlink.exists() or symlink.is_symlink()


with patch.object(manager, 'console') as send, patch.object(manager.time, 'time', return_value=1797348060), \
     patch.object(manager.subprocess, 'run', return_value=manager.subprocess.CompletedProcess(
         [], 0, '1797348060.500000 host java: [minecraft/MinecraftServer]: There are 2 of a max of 20 players online: George, Sam_2', '')):
    assert manager.online_roster() == 'George, Sam_2'
    send.assert_called_once_with('list')

assert 'sk-exampleSecret12345' not in manager.redact_crash(
    'token=sk-exampleSecret12345 client 192.0.2.1')
with patch.object(manager, 'build_opener') as opener:
    opener.return_value.open.return_value = io.BytesIO(json.dumps({
        'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'Watchdog timeout'}]}]
    }).encode())
    assert manager.analyse_crash('test-only-key', 'edited log excerpt') == 'Watchdog timeout'
    request = opener.return_value.open.call_args.args[0]
    assert request.full_url == 'https://api.openai.com/v1/responses'
    assert json.loads(request.data)['input'] == 'edited log excerpt'
    assert json.loads(request.data)['store'] is False
    assert request.get_header('Authorization') == 'Bearer test-only-key'

with TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
    base = Path(temp)
    live = base / 'serverfiles'
    live.mkdir()
    (live / 'run.sh').write_text('echo atm10')
    (live / 'server.properties').write_text('server-port=25567\nserver-ip=127.0.0.1\n')
    (live / 'world').mkdir()
    (live / 'world' / 'level.dat').write_text('ATM10 world')
    stack.enter_context(patch.object(manager, 'BASE', base))
    stack.enter_context(patch.object(manager, 'LIVE', live))
    stack.enter_context(patch.object(manager, 'STATE', base / 'state.json'))
    stack.enter_context(patch.object(manager.shutil, 'disk_usage', return_value=type('Disk', (), {'free': 50*manager.GIB})()))
    stack.enter_context(patch.object(manager.subprocess, 'run'))
    stack.enter_context(patch.object(manager, 'install_atm11_minimotd', return_value='MiniMOTD installed.'))
    stack.enter_context(patch.object(manager, 'atm11_java', return_value='/java25/bin/java'))
    stack.enter_context(patch.object(manager, 'minecraft_port_open', return_value=False))
    archive = base / 'incoming-atm11' / 'ServerFiles-1.0.0.zip'
    archive.parent.mkdir()
    with manager.zipfile.ZipFile(archive, 'w') as zip_file:
        zip_file.writestr('startserver.sh', 'echo atm11')
        zip_file.writestr('mods/example.jar', '')
    state = {'version': '8.7', 'atm11_eula': True}
    config = {'port': 25567}
    running = [True]
    events = []
    def switch_stop():
        events.append(('stop', manager.selection()['profile']))
        running[0] = False
    def switch_start():
        events.append(('start', manager.selection()['profile']))
        running[0] = True
    stack.enter_context(patch.object(manager, 'active', side_effect=lambda: running[0]))
    stack.enter_context(patch.object(manager, 'status', side_effect=lambda _: 0 if running[0] else None))
    stack.enter_context(patch.object(manager, 'stop', side_effect=switch_stop))
    stack.enter_context(patch.object(manager, 'start', side_effect=switch_start))
    ready = stack.enter_context(patch.object(manager, 'await_profile'))
    manager.switch_profile(config, state, 'atm11')
    assert manager.selection()['profile'] == 'atm11'
    assert events == [('stop', 'atm10'), ('start', 'atm11')]
    assert (live / 'world' / 'level.dat').read_text() == 'ATM10 world'
    assert not (manager.live_path('atm11') / 'world').exists()
    assert manager.properties(manager.live_path('atm11') / 'server.properties')['server-port'] == '25567'
    assert manager.read_profile('atm11')['version'] == '1.0.0'
    context = manager.PROFILE.set('atm11')
    try:
        ready.side_effect = RuntimeError('target failed')
        try:
            manager.switch_profile(config, {'version': '1.0.0'}, 'atm10')
        except RuntimeError:
            assert manager.selection()['profile'] == 'atm11'
            assert events[-4:] == [('stop', 'atm11'), ('start', 'atm10'),
                                   ('stop', 'atm10'), ('start', 'atm11')]
        else:
            raise AssertionError('Failed profile startup did not roll back')
    finally:
        manager.PROFILE.reset(context)


with TemporaryDirectory() as temp:
    stage = Path(temp)
    (stage / 'mods').mkdir()
    jar = b'fixture'
    filename = 'minimotd-neoforge-2.2.3.jar'
    url = 'https://cdn.modrinth.com/data/16vhQOQN/versions/iOfZT6kW/' + filename
    metadata = {'id': 'iOfZT6kW', 'project_id': '16vhQOQN', 'loaders': ['neoforge'],
                'game_versions': ['26.1.2'], 'files': [{'primary': True, 'filename': filename,
                'url': url, 'size': len(jar), 'hashes': {'sha512': manager.hashlib.sha512(jar).hexdigest()}}]}
    response = io.BytesIO(jar)
    response.geturl = lambda: url
    with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(json.dumps(metadata).encode()), response]) as fetch:
        assert manager.install_atm11_minimotd(stage, '1.0.0') == 'MiniMOTD installed.'
        assert (stage / 'mods' / filename).read_bytes() == jar
        assert all(not call.args[0].has_header('Authorization') for call in fetch.call_args_list)
        assert manager.install_atm11_minimotd(stage, '1.0.0') == 'MiniMOTD already present.'
        assert fetch.call_count == 2


for profile, major in [('atm10', 21), ('atm11', 25)]:
    with TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
        root = Path(temp)
        base = root / 'manager'
        base.mkdir()
        live = root / 'serverfiles'
        archive = root / 'ServerFiles-1.0.0.zip'
        with manager.zipfile.ZipFile(archive, 'w') as z:
            z.writestr('startserver.sh', 'echo server')
            z.writestr('mods/example.jar', '')
        for name, value in {'BASE': base, 'LIVE': live, 'STATE': base / 'state.json'}.items():
            stack.enter_context(patch.object(manager, name, value))
        stack.enter_context(patch.object(manager.shutil, 'disk_usage', return_value=type('Disk', (), {'free': 50*manager.GIB})()))
        stack.enter_context(patch.object(manager.subprocess, 'run'))
        mini = stack.enter_context(patch.object(manager, 'install_atm11_minimotd', return_value='MiniMOTD installed.'))
        java = stack.enter_context(patch.object(manager, 'profile_java', side_effect=RuntimeError('Missing Java')))
        config = {'port': 25565}
        try:
            manager.fresh_install(profile, archive, config)
        except RuntimeError:
            assert not manager.live_path(profile).exists()
        else:
            raise AssertionError('Install succeeded without required Java')
        java.side_effect = None
        java.return_value = f'/java{major}/bin/java'
        manager.fresh_install(profile, archive, config)
        java.assert_called_with(config, profile, major)
        assert config[profile + '_java'] == f'/java{major}/bin/java'
        assert manager.selection()['profile'] == profile
        target = manager.live_path(profile)
        assert manager.read_profile(profile)['version'] == '1.0.0'
        assert (target / 'eula.txt').read_text() == 'eula=true\n'
        assert (target / 'startserver.sh').is_file()
        assert not (target / 'world').exists()
        assert not manager.live_path('atm10' if profile == 'atm11' else 'atm11').exists()
        assert mini.call_count == (1 if profile == 'atm11' else 0)
        assert archive.is_file()
        try:
            manager.fresh_install(profile, archive, config)
        except ValueError:
            assert (target / 'startserver.sh').is_file()
        else:
            raise AssertionError('Fresh installer overwrote an existing server')


changelog = '## 📦 [8.10] - 🗓️ 2026-11-29\n## 📦 8.9 - 2026-11-28'.encode()
page = b'<a href="/minecraft/modpacks/all-the-mods-10/files/123"><span>ServerFiles-8.10.zip</span></a>'
with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(changelog), io.BytesIO(page)]):
    assert manager.public_release('8.9') == ('8.10', manager.PROJECT + '/files/123', None)
with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(changelog), io.BytesIO(b'<html></html>')]):
    assert manager.public_release('8.9') == ('8.10', None, None)

with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    port = listener.getsockname()[1]

    def reply():
        with listener.accept()[0] as conn, conn.makefile('rb') as stream:
            size = manager.read_varint(stream)
            assert stream.read(size)[0] == 0
            assert stream.read(2) == b'\x01\x00'
            data = b'{"players":{"online":2}}'
            packet = b'\x00' + manager.varint(len(data)) + data
            conn.sendall(manager.varint(len(packet)) + packet)

    thread = threading.Thread(target=reply)
    thread.start()
    assert manager.players(port=port) == 2
    thread.join(3)

with TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
    root = Path(temp)
    live = root / 'live'
    base = root / 'base'
    live.mkdir()
    base.mkdir()
    (live / 'world').mkdir()
    (live / 'world/level.dat').write_text('original')
    config = dict(world='world', preserve=[])
    for name, obj in dict(LIVE=live, BASE=base, STATE=base / 'state.json', sync_dir=lambda _: None,
                          active=lambda: True, in_window=lambda _: True, systemctl=lambda *a, **k: None,
                          stop=lambda: None, start=lambda: None).items():
        stack.enter_context(patch.object(manager, name, obj))

    def exchange(first, second):
        intermediate = root / 'exchange'
        first.rename(intermediate)
        second.rename(first)
        intermediate.rename(second)

    def stage_pack(_, directory):
        stage = directory / 'server'
        stage.mkdir()
        (stage / 'run.sh').touch()
        return stage

    for name, obj in dict(exchange=exchange, stage_pack=stage_pack).items():
        stack.enter_context(patch.object(manager, name, obj))
    stack.enter_context(patch.object(manager.subprocess, 'run'))
    stack.enter_context(patch.object(manager.shutil, 'disk_usage', return_value=type('Disk', (), {'free': 500 * manager.GIB})()))
    stack.enter_context(patch.object(manager.time, 'sleep'))
    state = {'version': '8.6'}
    with patch.object(manager, 'status', return_value=0):
        manager.update(state, config, '8.7', {'fileLength': 0})
    assert state['version'] == '8.7'
    assert (Path(state['backup']) / 'world/level.dat').read_text() == 'original'
    assert (live / 'world/level.dat').read_text() == 'original'
    with patch.object(manager, 'status', side_effect=[0] + [None] * 60):
        try:
            manager.update(state, config, '8.8', {'fileLength': 0})
        except RuntimeError as error:
            assert 'startup checks' in str(error)
        else:
            raise AssertionError('Failure should propagate after rollback')
    assert state['version'] == '8.7' and state['blocked'] == '8.8' and not state['pending']
    assert (live / 'world/level.dat').read_text() == 'original'
    assert json.loads((base / 'state.json').read_text()) == state
    backup_config = dict(config, timezone='Europe/London')
    with patch.object(manager.subprocess, 'run', return_value=type('Result', (), {'stdout': '1024 server'})()), \
         patch.object(manager, 'stop') as stopped, patch.object(manager, 'start') as started:
        manager.full_backup(state, backup_config)
        stopped.assert_called_once()
        started.assert_called_once()
    manual = Path(state['last_manual_backup'])
    assert (manual / 'world/level.dat').read_text() == 'original'
    assert state['backup_activity'] == 'Full backup saved.' and state['backup_in_progress'] is None
    assert state['last_manual_backup_at'].endswith(' UTC')
    assert manager.backup_status(dict(state, backup_activity='Full backup queued.')) == 'No backup pending.'
    assert manager.backup_status(dict(state, backup_requested=True)) == 'Full backup queued.'
    assert manager.backup_status(dict(state, backup_in_progress={'restart': True})) == 'Backup saved. Finishing server restart.'
    assert manager.backup_status(dict(state, backup_activity='Backup interrupted or failed: disk')) == 'Backup interrupted or failed: disk'
    assert manager.backup_date({'last_manual_backup': '/tmp/20261214-000812Z-test/server'}) == '2026-12-14 00:08:12 UTC (backup started)'
    assert Path(state['backup']).is_dir()
    request_id = 'a' * 32
    assert 'queued' in manager.control('backup', request_id)
    state = manager.read(manager.STATE)
    assert state['backup_requested']
    manager.save(state, backup_requested=False)
    assert 'already been accepted' in manager.control('backup', request_id)
    assert not manager.read(manager.STATE)['backup_requested']
    props = live / 'server.properties'
    props.write_bytes(b'level-name=world\r\nmotd=Old\r\nserver-port=25565\r\n')
    manager.save_motd(' §aHello 🙂\nworld\\')
    assert manager.listing_motd() == ' §aHello 🙂\nworld\\'
    assert props.read_bytes().endswith(b'\r\nserver-port=25565\r\n')

    def png_chunk(kind, data):
        chunk = kind + data
        return manager.struct.pack('>I', len(data)) + chunk + manager.struct.pack('>I', manager.zlib.crc32(chunk))

    png = (b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', manager.struct.pack('>IIBBBBB', 64, 64, 8, 2, 0, 0, 0))
           + png_chunk(b'IDAT', manager.zlib.compress(bytes(64 * (1 + 64 * 3)))) + png_chunk(b'IEND', b''))
    manager.save_icon(base64.b64encode(png))
    assert (live / 'server-icon.png').read_bytes() == png
    try:
        manager.save_icon(base64.b64encode(png[:-1]))
    except ValueError:
        pass
    else:
        raise AssertionError('Truncated PNG was accepted')
    assert (live / 'server-icon.png').read_bytes() == png

    check_state = {'version': '8.9', 'public_error': 'Old parser failure'}
    listing = page.replace(b'</span>', b'</span> Latest release R 1.21.1')
    with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(changelog), io.BytesIO(listing)]):
        manager.check_public(check_state)
    assert check_state['latest'] == '8.10' and check_state['public_error'] is None
    assert 'server pack is available' in manager.check_result(check_state)
    assert 'up to date (ATM10 8.10)' in manager.check_result(dict(check_state, version='8.10'))
    assert check_state['public_pack'] == manager.PROJECT + '/files/123'
    with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(changelog), OSError('HTTP 403')]):
        manager.check_public(check_state)
    assert check_state['latest'] == '8.10' and check_state['public_error'] is None
    assert 'HTTP 403' in manager.check_result(check_state)
    with patch.object(manager, 'urlopen', side_effect=[io.BytesIO(changelog), io.BytesIO(listing)]):
        manager.check_public(check_state)
    with patch.object(manager, 'urlopen', return_value=io.BytesIO(b'<html>Unexpected response</html>')):
        manager.check_public(check_state)
    assert 'Could not read a release version' in check_state['public_error']
    assert check_state['public_pack'] == manager.PROJECT + '/files/123'
    manager.save(state, latest='8.8')

    salt = bytes(32)
    password = b'test-dashboard-password'
    digest = manager.hashlib.pbkdf2_hmac('sha256', password, salt, 600_000)
    (base / 'dashboard-auth.json').write_text(json.dumps(dict(username='george', salt=salt.hex(), hash=digest.hex())))

    def test_page(admin, lan_controls=False, tunnel=False):
        factory = manager.ThreadingHTTPServer
        server = None
        def bind(address, handler):
            nonlocal server
            assert address[0] == '127.0.0.1'
            server = factory(('127.0.0.1', 0), handler)
            return server

        settings = {'maintenance_start': 3, 'maintenance_end': 6, 'timezone': 'Europe/London',
                    'hang_restart': True, 'dashboard_admin_client': '127.0.0.1' if lan_controls else '192.0.2.10'}
        if tunnel:
            settings['dashboard_public_host'] = 'atm.example.com'
        runner = threading.Thread(target=manager.dashboard, args=(settings, admin), daemon=True)
        can_control = True
        with patch.object(manager, 'ThreadingHTTPServer', bind), patch.object(manager, 'status', return_value=0), \
                patch.object(manager, 'systemctl', return_value=type('Result', (), {'stdout': 'active'})()), \
                patch.object(manager.subprocess, 'run', return_value=manager.subprocess.CompletedProcess([], 0, 'There are 0 players\n', '')) as journal, \
                patch.object(manager, 'control', return_value='Command sent') as handler, \
                patch.object(manager.shutil, 'disk_usage', return_value=type('Disk', (), {'free': 10 * manager.GIB})()):
            ready = threading.Event()
            original_bind = bind
            def signal_bind(*args):
                result = original_bind(*args)
                ready.set()
                return result
            with patch.object(manager, 'ThreadingHTTPServer', signal_bind):
                runner.start()
                assert ready.wait(5)
            try:
                conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                headers = {'Host': '127.0.0.1:8766' if admin else '127.0.0.1:8765'}
                if tunnel:
                    headers['Host'] = settings['dashboard_public_host']
                conn.request('GET', '/', headers=headers)
                response = conn.getresponse()
                assert response.status == 200 and not response.getheader('WWW-Authenticate')
                assert b'<h1>ATM10 sign in</h1>' in response.read()
                with patch.object(manager, 'selection', return_value={'profile': 'atm11'}):
                    conn.request('GET', '/', headers=headers)
                    response = conn.getresponse()
                    assert response.status == 200
                    signin = response.read()
                    assert b'<h1>ATM11 sign in</h1>' in signin
                    assert b'<h1>ATM10 sign in</h1>' not in signin
                    assert b'ATM10 sign in' in signin[:8192]  # older updater can still probe readiness

                conn.request('GET', '/console', headers=headers)
                response = conn.getresponse()
                assert response.status == 401
                response.read()
                conn.request('GET', '/statistics', headers=headers)
                response = conn.getresponse()
                assert response.status == 401
                response.read()
                login_headers = dict(headers, Origin=('https://' if tunnel else 'http://') + headers['Host'])
                conn.request('POST', '/login', urlencode({'username': 'george', 'password': 'wrong'}), headers=login_headers)
                response = conn.getresponse()
                assert response.status == 401 and b'Username or password is incorrect' in response.read()
                conn.request('POST', '/login', urlencode({'username': 'george', 'password': password.decode()}), headers=login_headers)
                response = conn.getresponse()
                cookie = response.getheader('Set-Cookie')
                assert response.status == 303 and 'HttpOnly' in cookie and ('Secure' in cookie) == tunnel
                response.read()
                headers['Cookie'] = cookie.split(';', 1)[0]
                conn.request('GET', '/', headers=headers)
                response = conn.getresponse()
                body = response.read().decode()
                assert response.status == 200
                token = re.search(r'name="token" value="([^"]+)"', body)
                assert bool(token) == can_control
                assert 'Upload server ZIP' in body
                assert '<title>ATM10 server</title>' in body
                assert 'href="/statistics"' in body
                conn.request('GET', '/statistics', headers=headers)
                response = conn.getresponse()
                assert response.status == 200
                assert b'Run 2-minute Spark profile' in response.read()
                conn.request('GET', '/crashes', headers=headers)
                response = conn.getresponse()
                assert response.status == 200
                crash_page = response.read()
                assert b'Unexpected service exits' in crash_page and b'Recent live console output' in crash_page
                assert b'AI Analysis' not in crash_page

                journal.reset_mock()
                archive_buffer = io.BytesIO()
                with manager.zipfile.ZipFile(archive_buffer, 'w') as pack:
                    pack.writestr('run.sh', 'echo test')
                data = archive_buffer.getvalue()
                upload_headers = dict(login_headers, Cookie=headers['Cookie'], **{'X-Upload-Token': token[1], 'X-Pack-Version': '8.8', 'X-Upload-Id': 'a' * 32, 'X-Upload-Size': str(len(data))})
                archive_path = base / 'incoming' / 'ServerFiles-8.8.zip'
                # Send two chunks. The complete ZIP is published only on the final chunk.
                for offset, chunk in [(0, data[:20]), (20, data[20:])]:
                    upload_headers['X-Upload-Offset'] = str(offset)
                    conn.request('POST', '/upload-pack', chunk, headers=upload_headers)
                    response = conn.getresponse()
                    assert response.status == 204, response.read()
                    response.read()
                assert archive_path.read_bytes() == data
                upload_headers.update({'X-Pack-Profile': 'atm11', 'X-Pack-Version': '1.0.0',
                                       'X-Upload-Offset': '0'})
                conn.request('POST', '/upload-pack', data, headers=upload_headers)
                response = conn.getresponse()
                assert response.status == 204, response.read()
                response.read()
                assert (base / 'incoming-atm11' / 'ServerFiles-1.0.0.zip').read_bytes() == data
                assert manager.selection()['profile'] == 'atm10'
                assert not manager.live_path('atm11').exists()
                assert archive_path.read_bytes() == data

                assert ('without the leading slash' in body) == can_control
                conn.request('GET', '/console', headers=headers)
                response = conn.getresponse()
                console_output = response.read()
                assert response.status == (200 if can_control else 404)
                if can_control:
                    assert json.loads(console_output)['output'] == 'There are 0 players\n'
                    assert journal.call_args.args[0][:4] == ['journalctl', '--user', '-u', 'atm10.service']
                else:
                    journal.assert_not_called()
                form = urlencode({'token': token[1] if token else '', 'action': 'command', 'command': 'list'})
                conn.request('POST', '/control', form, headers=headers)
                response = conn.getresponse()
                response.read()
                assert response.status == (403 if can_control else 404)
                handler.assert_not_called()
                if can_control:
                    headers['Origin'] = ('https://' if tunnel else 'http://') + headers['Host']
                    headers['Accept'] = 'application/json'
                    conn.request('POST', '/control', form, headers=headers)
                    response = conn.getresponse()
                    assert response.status == 200 and json.loads(response.read()) == {'message': 'Command sent'}
                    handler.assert_called_once_with('command', 'list')
                conn.request('POST', '/logout', urlencode({'token': token[1]}), headers=headers)
                response = conn.getresponse()
                assert response.status == 303 and 'Max-Age=0' in response.getheader('Set-Cookie')
                response.read()
                conn.request('GET', '/console', headers=headers)
                response = conn.getresponse()
                assert response.status == 401
                response.read()
                conn.close()
            finally:
                server.shutdown()
                server.server_close()
                runner.join(5)

    test_page(False)
    test_page(False, lan_controls=True)
    test_page(True)
    test_page(True, tunnel=True)
    test_page(False, tunnel=True)

print('Minecraft status, update and rollback, dashboard separation, and admin form checks passed')
