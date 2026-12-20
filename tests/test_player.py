"""The player: the user's own files, their sound over HTTP, lyrics, playlists and copying to an MP3 player.

Run from the project folder:  python -m unittest discover tests
Every file is made here in a temporary folder; no real disk and no network is touched.
"""
import contextlib
import errno
import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import types
import unicodedata
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import demo  # noqa: E402
import dorieplay  # noqa: E402
import library  # noqa: E402
import mp3player  # noqa: E402
import platforms  # noqa: E402
import server  # noqa: E402
from platforms import files  # noqa: E402

try:
    import tinytag
except ImportError:   # the tests also run on a plain system Python
    tinytag = None


def sound(path, seconds=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as file:
        file.setparams((1, 1, 8000, 0, 'NONE', ''))
        file.writeframes(b'\x80' * int(8000 * seconds))
    return path


def mp3_with_cover(path, picture):
    """An ID3v2.3 tag (title, artist, lyrics, cover) and silence: enough for a tag reader."""
    def frame(name, data):
        return name + struct.pack('>IH', len(data), 0) + data
    body = (frame(b'TIT2', b'\x03' + 'Перший сніг'.encode()) + frame(b'TPE1', b'\x03' + 'Вітряки'.encode())
            + frame(b'USLT', b'\x03eng\x00' + 'рядок один\nрядок два'.encode())
            + frame(b'APIC', b'\x00image/svg+xml\x00\x03\x00' + picture))
    size = bytes(len(body) >> shift & 0x7F for shift in (21, 14, 7, 0))
    path.write_bytes(b'ID3\x03\x00\x00' + size + body + (b'\xff\xfb\x90\x00' + bytes(413)) * 80)
    return path


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.files = self.home / 'files'
        self.files.mkdir()
        self.songs = library.Library(self.home)
        patcher = mock.patch.object(library, '_library', self.songs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fill(self, *names):
        for name in names:
            sound(self.files / name)
        if str(self.files) not in self.songs.folders:
            self.songs.add_folder(str(self.files))
        self.songs.scan()
        return {track['title']: key for key, track in self.songs.tracks.items()}


class Files(Case):
    def test_songs_without_tags_are_named_by_the_file_name(self):
        self.fill('01. Оля Верес - Нічне місто.wav', 'Kite Theory - Slow Orbit (Live).wav', '03 Маяк.wav',
                  '99 Luftballons.wav', 'notes.txt.wav', '.hidden.wav')
        found = {(track['artist'], track['title']) for track in self.songs.tracks.values()}
        self.assertEqual(found, {('Оля Верес', 'Нічне місто'), ('Kite Theory', 'Slow Orbit (Live)'), ('', 'Маяк'),
                                 ('', '99 Luftballons'), ('', 'notes.txt')})

    def test_a_second_scan_reads_only_new_and_changed_files(self):
        self.fill('A - One.wav', 'B - Two.wav')
        (self.files / 'B - Two.wav').unlink()
        sound(self.files / 'C - Three.wav')
        with mock.patch.object(library, 'read_tags', wraps=library.read_tags) as read:
            self.songs.scan()
        self.assertEqual([call.args[0].name for call in read.call_args_list], ['C - Three.wav'])
        self.assertEqual({t['title'] for t in library.Library(self.home).tracks.values()}, {'One', 'Three'})

    def test_links_to_files_outside_the_chosen_folder_are_not_read(self):
        sound(self.home / 'private.wav')
        (self.files / 'link.wav').symlink_to(self.home / 'private.wav')
        self.assertEqual(self.fill('A - One.wav').keys(), {'One'})

    def test_an_unplugged_disk_keeps_its_songs_and_playlists(self):
        key = self.fill('A - One.wav')['One']
        self.songs.create('Mix', [key])
        self.files.rename(self.home / 'away')
        self.songs.scan()
        self.assertEqual(self.songs.track(key)['title'], 'One')

    def test_a_moved_file_stays_in_the_playlists(self):
        key = self.fill('A - One.wav')['One']
        playlist = self.songs.create('Mix', [key])
        (self.files / 'new').mkdir()
        (self.files / 'A - One.wav').rename(self.files / 'new' / 'A - One.wav')
        self.songs.scan()
        self.assertNotEqual(playlist['ids'], [key])
        self.assertEqual(self.songs.track(playlist['ids'][0])['title'], 'One')

    def test_plays_are_counted_kept_and_follow_a_moved_file(self):
        keys = self.fill('A - One.wav', 'B - Two.wav')
        one, two = keys['One'], keys['Two']
        for song, source in ((one, 'artist/A'), (two, None), (one, 'artist/A'), (two, 'https://example.com'), (two, 'album/X\nB')):
            self.songs.played(song, source)
        self.assertEqual(self.songs.history(), {'plays': {one: 2, two: 3},
                                                'recent': [[two, 'album/X\nB'], [two, ''], [one, 'artist/A']]})
        with self.assertRaises(ValueError):
            self.songs.played('0' * 16)
        (self.files / 'new').mkdir()
        (self.files / 'A - One.wav').rename(self.files / 'new' / 'A - One.wav')
        self.songs.scan()
        again = library.Library(self.home).history()   # read back from the disk
        moved = next(key for key, song in self.songs.tracks.items() if song['title'] == 'One')
        self.assertNotEqual(moved, one)
        self.assertEqual((again['plays'], again['recent'][2]), ({moved: 2, two: 3}, [moved, 'artist/A']))
        self.songs.plays[one] = 5   # the song was played at its old place once before
        (self.files / 'new' / 'A - One.wav').rename(self.files / 'A - One.wav')
        self.songs.scan()
        self.assertEqual(self.songs.plays, {one: 7, two: 3})
        self.songs.forget_history()
        self.assertEqual(library.Library(self.home).history(), {'plays': {}, 'recent': []})
        self.assertNotIn(moved, (self.home / 'music-history.json').read_text())

    def test_folders_are_checked(self):
        self.songs.add_folder(f"'{self.files}'")   # a path dragged into a terminal comes with quotes
        for wrong in ('', 'relative', '/', str(self.home / 'nothing'), str(self.files), None):
            with self.assertRaises(ValueError, msg=repr(wrong)):
                self.songs.add_folder(wrong)
        self.songs.add_folder(str(self.home))   # the parent takes the place of the folder inside it
        self.assertEqual(self.songs.folders, [str(self.home)])

    @unittest.skipUnless(tinytag, 'tinytag is not installed')
    def test_tags_lyrics_and_cover_of_an_mp3(self):
        mp3_with_cover(self.files / 'x.mp3', b'\xff\xd8\xff' + b'picture')
        key = self.fill()['Перший сніг']
        self.assertEqual(self.songs.track(key)['artist'], 'Вітряки')
        self.assertEqual([line['text'] for line in self.songs.lyrics(key)['lines']], ['рядок один', 'рядок два'])
        # the kind is read from the picture, never taken from the tag (here it claims to be an SVG)
        self.assertEqual(self.songs.cover(key), ('image/jpeg', b'\xff\xd8\xffpicture'))
        mp3_with_cover(self.files / 'x.mp3', b'<svg onload=alert(1)>')
        self.assertIsNone(self.songs.cover(key))


class Lyrics(Case):
    def test_timed_lines(self):
        lines = library.parse_lyrics('[ti:Song]\n[offset:+500]\n[00:10.50]second\n[00:01.00][01:02.5]<00:01.00>twice\n')
        self.assertEqual(lines, [{'at': 0.5, 'text': 'twice'}, {'at': 10.0, 'text': 'second'}, {'at': 62.0, 'text': 'twice'}])

    def test_plain_text_keeps_its_order_and_old_encodings_are_read(self):
        key = self.fill('A - One.wav')['One']
        (self.files / 'A - One.txt').write_bytes('перший\n\nдругий'.encode('cp1251'))
        found = self.songs.lyrics(key)
        self.assertEqual((found['from'], [line['text'] for line in found['lines']]), ('file', ['перший', '', 'другий']))

    def test_the_lyrics_site_is_asked_only_when_switched_on_and_once(self):
        key = self.fill('A - One.wav')['One']
        with mock.patch.object(library, 'online_lyrics', return_value='[00:01.00]hello') as ask:
            self.assertEqual(self.songs.lyrics(key)['lines'], [])
            ask.assert_not_called()
            self.assertEqual(self.songs.lyrics(key, online=True)['from'], 'lrclib')
            self.songs.lyrics(key, online=True)
        ask.assert_called_once()


class Matching(Case):
    def track(self, title, artist, seconds=1):
        return {'title': title, 'artists': [artist], 'duration_ms': seconds * 1000}

    def test_a_playlist_becomes_a_playlist_of_own_files(self):
        self.fill('Оля Верес - Нічне місто.wav', 'Mira Solen - Copper Wires (Live).wav')
        source = types.SimpleNamespace(NAME='deezer', LABEL='Deezer', owns=lambda url: True, read_playlist=lambda url: (
            'Mix', [{**self.track('Нічне місто', 'Olya Veres'), 'source_id': '1'},
                    {**self.track('Copper Wires', 'Mira Solen'), 'source_id': '2'},
                    {**self.track('Nowhere', 'Nobody'), 'source_id': '3'}]))
        path = self.home / 'plan.json'
        args = types.SimpleNamespace(playlist='link', to='files', plan=str(path), force=False, no_cache=False)
        quiet = contextlib.redirect_stdout(io.StringIO())
        with mock.patch.object(platforms, 'detect', return_value=source), quiet, \
                mock.patch.object(dorieplay, 'CACHE', self.home / 'cache.json'):
            dorieplay.make_plan(args)
            self.assertFalse((self.home / 'cache.json').exists())
            plan = dorieplay.load(path)
            # the live cut is offered, never taken silently; the third song is not among the files
            self.assertEqual([t['approved'] for t in plan['tracks']], [True, False, False])
            self.assertEqual([len(t['candidates']) for t in plan['tracks']], [1, 1, 0])
            result = dorieplay.apply_plan(args)
            sound(self.files / 'Nobody - Nowhere.wav')   # bought later
            self.songs.scan()
            dorieplay.search_again(path)
            self.assertEqual(dorieplay.apply_plan(args)['added'], 1)
        self.assertRegex(result['url'], r'^#/music/list/[0-9a-f]{12}$')
        playlist = self.songs.playlist(result['url'].rsplit('/', 1)[1])
        self.assertEqual([self.songs.track(key)['title'] for key in playlist['ids']], ['Нічне місто', 'Nowhere'])

    def test_no_files_and_a_deleted_playlist_are_said_in_words(self):
        with self.assertRaisesRegex(ValueError, 'add a folder'):
            files.search(self.track('A', 'B'))
        with self.assertRaisesRegex(ValueError, 'was deleted'):
            files.playlist_counts('gone')
        self.assertEqual(files.add_items(self.songs.create('Mix')['id'], [('0' * 16, 'A — B')])[0][0], 'A — B')


class Playlists(Case):
    def test_the_heart_and_own_playlists(self):
        keys = self.fill('A - One.wav', 'B - Two.wav')
        self.songs.edit(library.LIKED, add=[keys['One']])
        playlist = self.songs.create('  Road  trip ', [keys['One'], keys['Two'], keys['One']])
        with self.assertRaisesRegex(ValueError, 'has changed'):   # another window removed a song first
            self.songs.edit(playlist['id'], remove=0, song='0' * 16)
        self.songs.edit(playlist['id'], remove=0)
        again = library.Library(self.home)
        self.assertEqual([(p['name'], p['ids']) for p in again.playlists],
                         [('', [keys['One']]), ('Road trip', [keys['Two'], keys['One']])])
        self.songs.edit(playlist['id'], delete=True)
        self.assertIsNone(self.songs.playlist(playlist['id']))
        for wrong in ({'delete': True}, {'name': 'x'}, {'remove': 5}, {'remove': True}, {'add': ['nope']}):
            with self.assertRaises(ValueError, msg=wrong):
                self.songs.edit(library.LIKED, **wrong)


    def test_a_broken_file_is_put_aside_not_overwritten(self):
        self.songs.choices_file.write_text('{"playlists": [', encoding='utf-8')
        again = library.Library(self.songs.choices_file.parent)
        again.create('New')
        self.assertEqual(self.songs.choices_file.with_suffix('.broken.json').read_text(encoding='utf-8'), '{"playlists": [')


class Export(Case):
    def setUp(self):
        super().setUp()
        self.disk = self.home / 'PLAYER'
        self.disk.mkdir()

    def names(self, folder='Music/Mix'):
        return sorted(p.name for p in (self.disk / folder).iterdir())

    def test_songs_are_numbered_in_order_and_names_fit_fat(self):
        keys = self.fill('AC_DC - One.wav', 'B - Two.wav')
        self.songs.tracks[keys['One']].update(artist='AC/DC', title='What? "One": <1>.')
        songs = [self.songs.track(key) for key in (keys['Two'], keys['One'])]
        result = mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual((result['added'], result['skipped'], result['folder']), (2, [], os.path.join('Music', 'Mix')))
        self.assertEqual(self.names(), ['01 - B - Two.wav', '02 - AC DC - What One 1.wav', 'Mix.m3u8'])
        self.assertIn('02 - AC DC - What One 1.wav', (self.disk / 'Music/Mix/Mix.m3u8').read_text('utf-8'))
        self.assertEqual(mp3player.safe_name('..'), 'Music')
        self.assertEqual(mp3player.safe_name('../../etc'), 'etc')

    def test_a_second_copy_skips_what_is_there_and_renumbers(self):
        keys = self.fill('A - One.wav', 'B - Two.wav', 'C - Three.wav')
        one, two, three = (self.songs.track(keys[k]) for k in ('One', 'Two', 'Three'))
        mp3player.export([one, two], self.disk, 'Mix')
        (self.disk / 'Music/Mix/mine.mp3').write_bytes(b'my own')
        result = mp3player.export([three, one, two], self.disk, 'Mix')
        self.assertEqual((result['added'], result['already']), (1, 2))
        self.assertEqual(self.names(), ['01 - C - Three.wav', '02 - A - One.wav', '03 - B - Two.wav', 'Mix.m3u8', 'mine.mp3'])

    def test_names_read_back_with_separate_accents_are_the_same_song(self):
        """A real FAT32 disk on a Mac does this; found on 18 Dec 2026, every song with й or ї was copied twice."""
        songs = [self.songs.track(key) for key in self.fill('Гурт - Їжак.wav').values()]
        mp3player.export(songs, self.disk, 'Mix')
        file = self.disk / 'Music/Mix/01 - Гурт - Їжак.wav'
        file.rename(file.with_name(unicodedata.normalize('NFD', file.name)))
        result = mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual((result['added'], result['already'], len(self.names())), (0, 1, 2))
        self.assertIn('01 - Гурт - Їжак.wav', (self.disk / 'Music/Mix/Mix.m3u8').read_text('utf-8'))

    def test_two_songs_with_one_name_are_both_copied(self):
        keys = self.fill('A - One.wav', 'b/A - One.wav')
        self.assertEqual(len(keys), 1)
        result = mp3player.export(list(self.songs.tracks.values()), self.disk, 'Mix')
        self.assertEqual(result['added'], 2)
        self.assertEqual(self.names(), ['01 - A - One.wav', '02 - A - One (2).wav', 'Mix.m3u8'])

    def test_not_enough_space_is_found_before_anything_is_written(self):
        songs = [self.songs.track(key) for key in self.fill('A - One.wav').values()]
        with mock.patch.object(mp3player.shutil, 'disk_usage', return_value=types.SimpleNamespace(free=1000, total=1)):
            with self.assertRaisesRegex(ValueError, 'Not enough space'):
                mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual(self.names(), [])

    def test_a_full_or_pulled_out_player_leaves_no_half_song(self):
        songs = [self.songs.track(key) for key in self.fill('A - One.wav').values()]

        def full(source, target):
            target.write_bytes(b'half')
            raise OSError(errno.ENOSPC, 'No space left on device')
        with mock.patch.object(mp3player, '_copy', full), self.assertRaisesRegex(ValueError, 'is full'):
            mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual(self.names(), [])

        def pulled(source, target):
            self.disk.rename(self.home / 'gone')
            raise OSError(errno.EIO, 'Input/output error')
        with mock.patch.object(mp3player, '_copy', pulled), self.assertRaisesRegex(ValueError, 'disconnected'):
            mp3player.export(songs, self.disk, 'Mix')

    def test_a_link_on_the_player_does_not_lead_elsewhere(self):
        songs = [self.songs.track(key) for key in self.fill('A - One.wav').values()]
        (self.home / 'other').mkdir()
        (self.disk / 'Music').symlink_to(self.home / 'other', target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'link to another place'):
            mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual(list((self.home / 'other').iterdir()), [])

    def test_stop_and_a_lost_file(self):
        keys = self.fill('A - One.wav', 'B - Two.wav')
        songs = [self.songs.track(keys['One']), self.songs.track(keys['Two'])]
        (self.files / 'A - One.wav').unlink()
        result = mp3player.export(songs, self.disk, 'Mix')
        self.assertEqual((result['added'], [label for label, _ in result['skipped']]), (1, ['A - One']))
        with self.assertRaisesRegex(ValueError, 'Stopped'):
            mp3player.export(songs, self.disk, 'Mix', stopped=lambda: True)

    @unittest.skipUnless(mp3player.ffmpeg(), 'ffmpeg is not installed')
    def test_converting_to_mp3(self):
        songs = [self.songs.track(key) for key in self.fill('A - One.wav').values()]
        self.assertEqual(mp3player.export(songs, self.disk, 'Mix', convert=True)['added'], 1)
        made = self.disk / 'Music/Mix/01 - A - One.mp3'
        self.assertIn(made.read_bytes()[:3], (b'ID3', b'\xff\xfb\x50', b'\xff\xf3\x40', b'\xff\xe3\x18'))

    @unittest.skipIf(os.name == 'nt', 'the Mac part; a folder cannot be made read-only with chmod on Windows')
    def test_only_removable_disks_are_offered(self):
        volumes = self.home / 'Volumes'
        for name in ('PLAYER', 'Backup', 'Installer'):
            (volumes / name).mkdir(parents=True)
        (volumes / 'Macintosh HD').symlink_to('/')
        facts = {'PLAYER': b'<key>RemovableMediaOrExternalDevice</key><true/>', 'Backup': b'',
                 'Installer': b'<key>RemovableMediaOrExternalDevice</key><true/><key>BusProtocol</key><string>Disk Image</string>'}

        def diskutil(command, **_):
            return types.SimpleNamespace(stdout=b'<plist version="1.0"><dict>' + facts[Path(command[-1]).name] + b'</dict></plist>')
        os.chmod(volumes / 'Installer', 0o500)
        self.addCleanup(os.chmod, volumes / 'Installer', 0o700)
        with mock.patch.object(mp3player, 'VOLUMES', volumes), mock.patch.object(mp3player.subprocess, 'run', diskutil):
            self.assertEqual([disk['name'] for disk in mp3player._mac()], ['PLAYER'])


class Http(Case):
    def setUp(self):
        super().setUp()
        real = dict(platforms.PLATFORMS)
        self.addCleanup(lambda: (platforms.PLATFORMS.clear(), platforms.PLATFORMS.update(real)))
        platforms.PLATFORMS.clear()
        platforms.PLATFORMS.update(demo.platforms_for_demo(delay=0), files=files)
        for name, file in (('CACHE', 'cache.json'), ('SETTINGS', 'settings.json')):
            patcher = mock.patch.object(dorieplay, name, self.home / file)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(setattr, server.JobOutput, 'echo', True)
        server.JobOutput.echo = False
        self.app = server.App(self.home / 'plans', demo=True)
        self.http, self.port = server.serve(self.app)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def raw(self, path, headers=None, body=None):
        request = urllib.request.Request(f'http://127.0.0.1:{self.port}{path}', headers=headers or {},
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def call(self, path, body=None):
        status, _, data = self.raw('/api/music' + path, {'X-Dorie-Token': self.app.token}, body)
        return status, json.loads(data)

    def wait(self):
        for _ in range(400):
            if self.app.job['state'] != 'running':
                return self.app.job
            time.sleep(0.01)
        self.fail('the job did not finish')

    def test_sound_is_served_in_parts_and_only_with_the_key(self):
        key = self.fill('A - One.wav')['One']
        whole = (self.files / 'A - One.wav').read_bytes()
        address = f'/media/{key}?k={self.app.music.key}'
        for asked, status, part, content_range in (
                (None, 200, whole, None), ('bytes=0-1', 206, whole[:2], f'bytes 0-1/{len(whole)}'),
                ('bytes=100-', 206, whole[100:], f'bytes 100-{len(whole) - 1}/{len(whole)}'),
                ('bytes=-5', 206, whole[-5:], f'bytes {len(whole) - 5}-{len(whole) - 1}/{len(whole)}'),
                ('bytes=10-99999999', 206, whole[10:], f'bytes 10-{len(whole) - 1}/{len(whole)}'),
                (f'bytes={len(whole)}-', 416, b'', f'bytes */{len(whole)}'), ('lines=1-2', 200, whole, None)):
            found = self.raw(address, {'Range': asked} if asked else {})
            self.assertEqual((found[0], found[2], found[1]['Content-Range']), (status, part, content_range), asked)
            self.assertEqual(found[1]['Content-Type'], 'audio/wav')
        self.assertEqual(self.raw(f'/media/{key}')[0], 404)
        self.assertEqual(self.raw(f'/media/{key}?k={self.app.token}')[0], 404)
        self.assertEqual(self.raw(address, {'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.raw(f'/media/..%2F..%2Fetc%2Fpasswd?k={self.app.music.key}')[0], 404)
        (self.files / 'A - One.wav').unlink()
        self.assertEqual(self.raw(address)[0], 404)

    def test_a_folder_is_added_over_http_and_paths_do_not_leave_the_server(self):
        sound(self.files / 'A - One.wav')
        self.assertEqual(self.raw('/api/music')[0], 403)
        self.assertEqual(self.call('/folders', {'add': str(self.files)})[0], 200)
        self.assertEqual(self.wait()['result'], {'songs': 1})
        status, state = self.call('')
        self.assertEqual((status, state['tracks'][0]['title'], state['folders'][0]['there']), (200, 'One', True))
        self.assertNotIn('path', state['tracks'][0])
        self.assertEqual(self.call('/folders', {'remove': str(self.files)})[0], 200)
        self.wait()
        self.assertEqual(self.call('')[1]['tracks'], [])
        self.assertTrue((self.files / 'A - One.wav').exists())
        self.assertEqual(self.call('/nothing')[0], 404)
        self.assertEqual(self.call('/lists', {'name': 'x', 'add': 'not a list'})[0], 400)

    def test_copying_only_goes_to_a_player_the_program_found(self):
        keys = self.fill('A - One.wav')
        disk = self.home / 'PLAYER'
        disk.mkdir()
        self.app.music.demo_player = disk
        self.assertEqual([d['name'] for d in self.call('/devices')[1]['devices']], ['PLAYER'])
        wanted = {'songs': list(keys.values()), 'name': 'Mix'}
        self.assertEqual(self.call('/export', {**wanted, 'device': str(self.home)})[0], 400)
        self.assertEqual(self.call('/export', {**wanted, 'device': str(disk)})[0], 200)
        self.assertEqual(self.wait()['result']['added'], 1)
        self.assertTrue((disk / 'Music/Mix/01 - A - One.wav').is_file())

    def test_many_files_asked_at_once_all_arrive(self):
        gate, seen = threading.Barrier(40), []

        def ask():
            gate.wait()
            with contextlib.suppress(OSError):
                seen.append(self.raw('/player.js')[0])
        threads = [threading.Thread(target=ask) for _ in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(seen, [200] * 40)

    def test_the_listening_history_over_http(self):
        key = self.fill('A - One.wav')['One']
        self.app.job = {'state': 'running', 'plan': None}   # a play counts while something else is being done
        self.assertEqual(self.call('/played', {'song': key, 'from': 'artist/A'}), (200, {'plays': {key: 1}, 'recent': [[key, 'artist/A']]}))
        self.assertEqual(self.call('/played', {'song': ['x']})[0], 400)
        self.assertEqual(self.call('')[1]['history']['plays'], {key: 1})
        self.assertEqual(self.call('/forget', {})[1], {'plays': {}, 'recent': []})

    def test_online_lyrics_are_off_until_switched_on(self):
        key = self.fill('A - One.wav')['One']
        with mock.patch.object(library, 'online_lyrics', return_value='text') as ask:
            self.assertEqual(self.call(f'/lyrics/{key}')[1], {'lines': [], 'from': ''})
            ask.assert_not_called()
            self.assertEqual(self.call('/settings', {'lyrics': True})[0], 400)   # the demo sends nothing
            self.app.demo = False
            self.assertEqual(self.call('/settings', {'lyrics': True}), (200, {'online': True}))
            self.assertEqual(self.call(f'/lyrics/{key}')[1]['from'], 'lrclib')


if __name__ == '__main__':
    unittest.main()
