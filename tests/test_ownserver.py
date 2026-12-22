"""The user's own servers (Navidrome / Subsonic, Jellyfin) over real HTTP against small stand-ins, and Audius against prepared answers.

Run from the project folder:  python -m unittest discover tests
"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dorieplay  # noqa: E402
import platforms  # noqa: E402
from platforms import audius, jellyfin, ownserver, subsonic  # noqa: E402

SONGS = {f'{n:032x}': (title, artist, seconds) for n, (title, artist, seconds) in
         enumerate([('Маяк', 'Оля Верес', 201), ('Glass Garden', 'Mira Solen', 262), ('Glass Garden (Live)', 'Mira Solen', 300)], 1)}
ONE, TWO, LIVE = SONGS


class Stand(BaseHTTPRequestHandler):
    """Both servers at once; keeps playlists in memory and, like the real ones, says nothing about unknown songs."""
    lists, strict, seen = {}, False, []

    def reply(self, body, status=200, headers=()):
        data = json.dumps(body).encode()
        self.send_response(status)
        for one in headers:
            self.send_header(*one)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        many = parse_qs(url.query, keep_blank_values=True)
        self.query = {key: values[0] for key, values in many.items()}
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        self.seen.append((self.command, url.path, self.query))
        if url.path.startswith('/moved'):
            return self.reply({}, 302, [('Location', 'https://elsewhere.example/rest?t=secret')])
        if url.path.startswith('/rest/'):
            return self.reply({'subsonic-response': self.subsonic(url.path[6:-5], many)})
        return self.jellyfin(url.path, json.loads(body or b'{}'))
    do_POST = do_GET

    def subsonic(self, method, many):
        q = self.query
        if q['t'] != hashlib.md5(('пароль' + q['s']).encode()).hexdigest():
            return {'status': 'failed', 'error': {'code': 40, 'message': 'Wrong username or password'}}
        ok = {'status': 'ok', 'type': 'navidrome'}

        def song(key):
            title, artist, seconds = SONGS[key]
            return {'id': key, 'title': title, 'artist': artist, 'duration': seconds, 'isrc': ['USUM71703861'] if key == ONE else []}
        if method == 'getPlaylists':
            return {**ok, 'playlists': {'playlist': [{'id': key, 'name': name, 'songCount': len(ids)} for key, (name, ids) in self.lists.items()]}}
        if method == 'search3':
            return {**ok, 'searchResult3': {'song': [song(key) for key, one in SONGS.items()
                                                     if all(word in ' '.join(one[:2]).casefold() for word in q['query'].casefold().split())]}}
        if method == 'createPlaylist':
            self.lists[f'{len(self.lists) + 16:032x}'] = (q['name'], [])
            return {**ok, 'playlist': {'id': list(self.lists)[-1], 'name': q['name']}}
        if method in ('getPlaylist', 'updatePlaylist'):
            found = self.lists.get(q.get('id') or q.get('playlistId'))
            if not found:
                return {'status': 'failed', 'error': {'code': 70, 'message': 'Playlist not found'}}
            wanted = many.get('songIdToAdd', [])
            if self.strict and any(key not in SONGS for key in wanted):
                return {'status': 'failed', 'error': {'code': 70, 'message': 'Song not found'}}
            found[1].extend(key for key in wanted if key in SONGS)
            return {**ok, 'playlist': {'name': found[0], 'entry': [song(key) for key in found[1]]}}
        return ok

    def jellyfin(self, path, body):
        def song(key):
            title, artist, seconds = SONGS[key]
            return {'Id': key, 'Name': title, 'Artists': [artist], 'RunTimeTicks': seconds * 10_000_000, 'Type': 'Audio', 'MediaType': 'Audio'}
        if path == '/Users/AuthenticateByName':
            good = body == {'Username': 'ivan', 'Pw': 'пароль'} and 'DeviceId="' in self.headers['Authorization']
            return self.reply({'AccessToken': 'key1', 'User': {'Id': 'u1'}} if good else {}, 200 if good else 401)
        if 'Token="key1"' not in self.headers['Authorization']:
            return self.reply({}, 401)
        q = self.query
        if path == '/Sessions/Logout':
            return self.reply({}, 200)
        if path == '/Playlists':
            self.lists[f'{len(self.lists) + 16:032x}'] = (body['Name'], [])
            return self.reply({'Id': list(self.lists)[-1]})
        if path.startswith('/Playlists/'):
            ids = self.lists[path.split('/')[2]][1]
            if self.command == 'POST':
                ids.extend(key for key in q['ids'].split(',') if key in SONGS)
                return self.reply({}, 200)
            found = [song(key) for key in ids]
        elif q.get('IncludeItemTypes') == 'Playlist' or 'Ids' in q:
            found = [{'Id': key, 'Name': name, 'ChildCount': len(ids), 'MediaType': 'Audio'} for key, (name, ids) in self.lists.items()
                     if q.get('Ids', key) == key]
        else:
            found = [song(key) for key, one in SONGS.items() if q['SearchTerm'].casefold() in one[0].casefold()]
        start = int(q['StartIndex'])
        return self.reply({'Items': found[start:start + min(2, int(q['Limit']))], 'TotalRecordCount': len(found)})   # small pages

    def log_message(self, *args):
        pass


class OwnServers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        Stand.lists, Stand.strict, Stand.seen = {}, False, []
        http = ThreadingHTTPServer(('127.0.0.1', 0), Stand)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.address = f'http://127.0.0.1:{http.server_address[1]}'
        self.servers = (subsonic, jellyfin)
        for one in self.servers:
            patch = mock.patch.object(one, 'TOKEN_FILE', self.dir / f'{one.NAME}.json')
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(dorieplay, 'CACHE', self.dir / 'cache.json')
        patch.start()
        self.addCleanup(patch.stop)

    def quiet(self, work, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result = work(*args)
        return result, out.getvalue()

    def test_the_password_is_checked_and_never_saved(self):
        for one in self.servers:
            with self.assertRaisesRegex(PermissionError, 'Connect your'):
                one.search({'title': 'x', 'artists': [], 'duration_ms': 0})
            with self.assertRaises(PermissionError):
                one.connect(self.address, 'ivan', 'wrong')
            self.assertIsNone(one.saved())
            one.remember(one.connect(self.address + '/app/', ' ivan ', 'пароль'))
            self.assertEqual(one.account(), f'ivan @ {self.address}')
            self.assertNotIn('пароль', one.TOKEN_FILE.read_text(encoding='utf-8'))
            if sys.platform != 'win32':
                self.assertEqual(one.TOKEN_FILE.stat().st_mode & 0o777, 0o600)
            self.assertTrue(one.disconnect())
            self.assertIsNone(one.saved())

    def test_a_playlist_goes_from_one_server_to_the_other_and_a_rerun_adds_nothing(self):
        for source, target in ((subsonic, jellyfin), (jellyfin, subsonic)):
            Stand.lists = {'a' * 32: ('Дорога', [ONE, TWO, ONE])}   # a song twice stays twice
            for one in self.servers:
                one.remember(one.connect(self.address, 'ivan', 'пароль'))
            [found] = source.my_playlists()
            self.assertEqual((found['name'], found['songs']), ('Дорога', 3))
            self.assertIs(platforms.detect(found['link']), source)
            plan = self.dir / f'{target.NAME}-plan.json'
            self.quiet(dorieplay.make_plan, types.SimpleNamespace(playlist=found['link'], to=target.NAME, plan=str(plan), force=False, no_cache=False))
            saved = dorieplay.load(plan)
            self.assertEqual([t['match_id'] for t in saved['tracks'] if t['approved']], [ONE, TWO, ONE])
            self.assertEqual(saved['account'], target.account())
            args = types.SimpleNamespace(plan=str(plan))
            self.assertEqual(self.quiet(dorieplay.apply_plan, args)[0]['added'], 3)
            self.assertEqual(Stand.lists[dorieplay.load(plan)['target_playlist_id']], ('Дорога', [ONE, TWO, ONE]))
            again = self.quiet(dorieplay.apply_plan, args)[0]
            self.assertEqual((again['added'], again['already']), (0, 3))
            self.assertFalse(dorieplay.CACHE.exists())   # nothing about the user's own server is cached
            target.TOKEN_FILE.write_text(json.dumps({**target.saved(), 'user': 'other'}))
            with self.assertRaisesRegex(ValueError, 'another server or user'):
                self.quiet(dorieplay.apply_plan, args)

    def test_a_song_the_server_does_not_have_is_reported_and_the_rest_goes_in(self):
        gone = 'f' * 32
        for one, strict in ((subsonic, False), (subsonic, True), (jellyfin, False)):
            one.remember(one.connect(self.address, 'ivan', 'пароль'))
            Stand.strict = strict
            made = one.create_playlist('x')
            refused, out = self.quiet(one.add_items, made, [(ONE, 'first'), (gone, 'lost'), (TWO, 'second')])
            self.assertEqual([label for label, _ in refused], ['lost'])
            self.assertEqual(Stand.lists[made][1], [ONE, TWO])
            self.assertEqual(out, 'Added: first\nAdded: second\n')

    def test_two_ids_in_one_field_are_refused(self):
        jellyfin.remember(jellyfin.connect(self.address, 'ivan', 'пароль'))
        made = jellyfin.create_playlist('x')
        refused, _ = self.quiet(jellyfin.add_items, made, [(f'{ONE},{TWO}', 'both'), (TWO, 'second')])
        self.assertEqual(([label for label, _ in refused], Stand.lists[made][1]), (['both'], [TWO]))

    def test_an_old_server_that_does_not_name_the_new_playlist(self):
        lists = [{'id': '1', 'name': 'Mix'}]

        def call(method, name=None, **_):
            if method == 'createPlaylist' and name == 'Mix':
                lists.append({'id': '2', 'name': 'Mix'})
            return {'playlists': {'playlist': list(lists)}} if method == 'getPlaylists' else {}
        with mock.patch.object(subsonic, 'call', call):
            self.assertEqual(subsonic.create_playlist('Mix'), '2')
            with self.assertRaisesRegex(RuntimeError, 'did not say which playlist'):
                subsonic.create_playlist('nothing happens')

    def test_a_plan_belongs_to_the_server_it_was_read_from(self):
        Stand.lists = {'a' * 32: ('Дорога', [ONE, TWO])}
        for one in self.servers:
            one.remember(one.connect(self.address, 'ivan', 'пароль'))
        args = types.SimpleNamespace(playlist=f"subsonic:playlist:{'a' * 32}", to='jellyfin', plan=str(self.dir / 'p.json'), force=False, no_cache=False)
        self.quiet(dorieplay.make_plan, args)
        subsonic.TOKEN_FILE.write_text(json.dumps({**subsonic.saved(), 'user': 'other'}))
        with self.assertRaisesRegex(ValueError, 'belongs to another transfer'):
            self.quiet(dorieplay.make_plan, args)

    def test_a_short_name_that_leads_to_the_internet_gets_no_password_over_http(self):
        for found, fine in ((['8.8.8.8'], False), (['192.168.1.5'], True), (['2a02:a460::1', '192.168.1.5'], True)):
            with mock.patch('socket.getaddrinfo', return_value=[(0, 0, 0, '', (ip, 80)) for ip in found]), \
                    mock.patch.object(subsonic, 'sign_in', return_value={}) as sign_in:
                if fine:
                    subsonic.connect('nas:4533', 'ivan', 'пароль')
                else:
                    with self.assertRaisesRegex(ValueError, 'leads to a server on the internet'):
                        subsonic.connect('nas:4533', 'ivan', 'пароль')
                self.assertEqual(sign_in.called, fine)

    def test_the_sign_in_does_not_follow_a_redirect_and_stays_out_of_errors(self):
        subsonic.remember(subsonic.connect(self.address, 'ivan', 'пароль'))
        subsonic.TOKEN_FILE.write_text(json.dumps({**subsonic.saved(), 'address': self.address + '/moved'}))
        with self.assertRaisesRegex(ValueError, 'moved to another address .https://elsewhere.example.') as caught:
            subsonic.my_playlists()
        self.assertNotIn('secret', str(caught.exception))
        subsonic.TOKEN_FILE.write_text(json.dumps({**subsonic.saved(), 'address': 'http://127.0.0.1:9'}))   # nothing listens there
        with self.assertRaisesRegex(RuntimeError, 'does not answer') as caught:
            subsonic.my_playlists()
        self.assertNotIn(subsonic.saved()['token'], str(caught.exception))

    def test_another_program_at_the_address_is_named_as_the_problem(self):
        for one in self.servers:
            with mock.patch.object(one, 'send', side_effect=ownserver.Refused('no (404).')):
                with self.assertRaisesRegex(ValueError, 'Check the address'):
                    one.connect(self.address, 'ivan', 'пароль')

    def test_addresses(self):
        for typed, clean in (('192.168.1.5:4533', 'http://192.168.1.5:4533'), ('music.example.com/sub/', 'https://music.example.com/sub'),
                             ('https://x.example/web/#/home', 'https://x.example'), ('nas.local', 'http://nas.local'),
                             ('http://100.64.1.2:4533', 'http://100.64.1.2:4533')):
            self.assertEqual(ownserver.clean_address(typed), clean)
        for bad in ('', 'http://music.example.com', 'http://8.8.8.8', 'https://user:pw@x.example', 'ftp://nas', 'https://x.example:abc', 'https://a b'):
            with self.assertRaises(ValueError, msg=bad):
                ownserver.clean_address(bad)
        subsonic.remember(subsonic.connect(self.address, 'ivan', 'пароль'))
        self.assertTrue(subsonic.owns(self.address + '/app/#/playlist/abc/show'))
        self.assertFalse(subsonic.owns(self.address + '1/app/#/playlist/abc/show'))   # another port
        self.assertEqual(subsonic.playlist_id(self.address + '/app/#/playlist/abc/show'), 'abc')


class Audius(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.calls, self.answers = [], {}
        for name, value in (('CLIENT_FILE', Path(folder.name) / 'client.json'), ('TOKEN_FILE', Path(folder.name) / 'signin.json'),
                            ('_client', None), ('_made', set()), ('_counted', {})):
            patch = mock.patch.object(audius, name, value)
            patch.start()
            self.addCleanup(patch.stop)

        def request(method, url, **options):
            path = url.removeprefix(audius.API)
            self.calls.append((method, path, options))
            found = self.answers[f'{method} {path}']
            status, body, headers = found.pop(0) if len(found) > 1 else found[0]
            return types.SimpleNamespace(status_code=status, ok=status < 400, json=lambda: body, headers=headers)
        patch = mock.patch('requests.request', request)
        patch.start()
        self.addCleanup(patch.stop)

    def answer(self, call, *found):
        self.answers[call] = [(status, body, {}) for status, body in found]

    def test_reads_a_public_playlist_without_a_key(self):
        self.answers['GET /resolve'] = [(302, None, {'Location': '/v1/playlists/P1'})]
        self.answer('GET /playlists/P1', (200, {'data': [{'id': 'P1', 'playlist_name': 'Mix'}]}))
        self.answer('GET /playlists/P1/tracks', (200, {'data': [
            {'id': 'a', 'title': 'Odesza - A Moment Apart', 'duration': 234, 'user': {'name': 'x'}}, {'id': 'b', 'title': 'Gone', 'is_delete': True}]}))
        name, tracks = audius.read_playlist('https://audius.co/x/playlist/mix-1?ref=1')
        self.assertEqual((name, [(t['artists'], t['title'], t['duration_ms']) for t in tracks]), ('Mix', [(['Odesza'], 'A Moment Apart', 234000)]))
        self.answers['GET /resolve'] = [(302, None, {'Location': 'https://evil.example/v1/playlists/P1'})]
        with self.assertRaisesRegex(ValueError, 'not found'):
            audius.read_playlist('https://audius.co/x/playlist/mix-1')
        self.assertIs(platforms.detect('https://audius.co/x/playlist/mix-1'), audius)
        self.assertFalse(audius.owns('https://evil.example/audius.co/x'))

    def test_adding_keeps_what_is_there_and_never_writes_over_a_list_it_cannot_read(self):
        audius.CLIENT_FILE.write_text('{"client_id": "key"}')
        audius.TOKEN_FILE.write_text(json.dumps({'client_id': 'key', 'access_token': 'old', 'refresh_token': 'r', 'user_id': 'me1'}))
        self.answer('POST /playlists', (401, {}), (201, {'playlist_id': 'P9'}))
        self.answer('POST /oauth/token', (200, {'access_token': 'new'}))   # no new refresh token: the old one is kept
        self.answer('PUT /playlists/P9', (200, {}))
        self.assertEqual(audius.create_playlist('Нова'), 'P9')
        self.assertEqual(json.loads(audius.TOKEN_FILE.read_text())['refresh_token'], 'r')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([label for label, _ in audius.add_items('P9', [('a', 'A'), ('../x', 'bad')])], ['bad'])
            self.answer('GET /playlists/P9', (200, {'data': [{'playlist_contents': [{'track_id': 'a', 'timestamp': 1}]}]}))
            audius.add_items('P9', [('b', 'B')])
        method, path, options = self.calls[-1]
        self.assertEqual((method, options['params']['user_id'], [one['track_id'] for one in options['json']['playlist_contents']]), ('PUT', 'me1', ['a', 'b']))
        self.assertEqual(options['headers'], {'Authorization': 'Bearer new'})
        written = len(self.calls)
        for unsure in ([], [{'id': 'P9'}], [{'playlist_contents': [], 'track_count': 2}]):
            self.answer('GET /playlists/P9', (200, {'data': unsure}))
            with self.assertRaisesRegex(RuntimeError, 'does not show this playlist yet'):
                audius.add_items('P9', [('c', 'C')])
        self.assertNotIn('PUT', [method for method, *_ in self.calls[written:]])

    def test_a_lost_answer_and_a_list_still_changing_neither_lose_nor_double_songs(self):
        audius.CLIENT_FILE.write_text('{"client_id": "key"}')
        audius.TOKEN_FILE.write_text(json.dumps({'client_id': 'key', 'access_token': 'x', 'user_id': 'me1'}))
        self.answer('POST /playlists', (201, {'playlist_id': 'P9'}))
        self.answer('PUT /playlists/P9', (500, {}), (200, {}))
        audius.create_playlist('Нова')
        with self.assertRaises(RuntimeError):
            audius.add_items('P9', [('a', 'A')])   # it was saved all the same
        now = [{'track_id': 'a', 'timestamp': 1}]
        self.answer('GET /playlists/P9', (200, {'data': {'playlist_contents': [], 'track_count': 0}}), (200, {'data': {'playlist_contents': now}}))
        self.assertEqual(audius.playlist_counts('P9'), {})   # an old answer
        with self.assertRaisesRegex(RuntimeError, 'does not show this playlist yet'):
            audius.add_items('P9', [('a', 'A'), ('b', 'B')])
        self.assertEqual(audius.playlist_counts('P9'), {'a': 1})
        with contextlib.redirect_stdout(io.StringIO()):
            audius.add_items('P9', [('b', 'B')])
        self.assertEqual([one['track_id'] for one in self.calls[-1][2]['json']['playlist_contents']], ['a', 'b'])

    def test_unlisted_songs_of_a_playlist_are_asked_for_by_id_and_keep_their_place(self):
        self.answers['GET /resolve'] = [(302, None, {'Location': '/v1/playlists/P1'})]
        self.answer('GET /playlists/P1', (200, {'data': [{'id': 'P1', 'playlist_name': 'Mix', 'playlist_contents': [
            {'track_id': key} for key in ('a', 'hid', 'gone', 'a')]}]}))
        self.answer('GET /playlists/P1/tracks', (200, {'data': [{'id': 'a', 'title': 'A - One'}]}))
        self.answer('GET /tracks', (200, {'data': [{'id': 'hid', 'title': 'B - Two', 'is_unlisted': True}]}))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            tracks = audius.read_playlist('https://AUDIUS.CO/x/playlist/mix-1')[1]
        self.assertEqual([t['source_id'] for t in tracks], ['a', 'hid', 'a'])
        self.assertIn('no longer has: 1', out.getvalue())

    def test_song_details_do_not_stay_in_a_plan(self):
        plan = dorieplay.clear_details({'from': 'audius', 'to': 'spotify', 'tracks': [
            {'source_id': 'a', 'title': 'T', 'artists': ['A'], 'approved': True, 'match_id': 's', 'candidates': [{'id': 's', 'title': 'T'}]}]})
        self.assertEqual(plan['tracks'], [{'source_id': 'a', 'approved': True, 'match_id': 's', 'candidates': [{'id': 's', 'title': 'T'}]}])


if __name__ == '__main__':
    unittest.main()
