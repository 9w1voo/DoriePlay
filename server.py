"""Dorie Play in the browser: a local server over the same core as the command line.

  python server.py          real services (keys and sign-in exactly as for dorieplay.py)
  python server.py --demo   invented playlist and fake services, to look around without keys

It listens on 127.0.0.1 only. Plans live in the plans/ folder in the data folder (paths.py).
"""
import argparse
import atexit
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import dorieplay
import library
import mp3player
import musicapi
import paths
import platforms
import songfile
import version
from platforms import signin, youtube

WEB = Path(__file__).resolve().parent / 'web'   # the page: part of the program, read only
PLANS = paths.data_folder() / 'plans'
STATIC = {'/': ('index.html', 'text/html'), '/app.css': ('app.css', 'text/css'),
          '/app.js': ('app.js', 'text/javascript'), '/i18n.js': ('i18n.js', 'text/javascript'),
          '/mascot.js': ('mascot.js', 'text/javascript'),
          '/player.js': ('player.js', 'text/javascript'), '/player.css': ('player.css', 'text/css'),
          '/dorie-pixel.woff2': ('dorie-pixel.woff2', 'font/woff2'),   # our own font: packaging/pixel_font.py
          '/logo.svg': ('logo.svg', 'image/svg+xml'), '/soundcloud-white.png': ('soundcloud-white.png', 'image/png'),
          '/soundcloud-black.png': ('soundcloud-black.png', 'image/png'),
          '/spotify-white.svg': ('spotify-white.svg', 'image/svg+xml'),
          '/spotify-black.svg': ('spotify-black.svg', 'image/svg+xml'),
          **{f'/flag-{code}.svg': (f'flag-{code}.svg', 'image/svg+xml') for code in ('en', 'uk', 'nl', 'ru', 'es')}}
PLAN_NAME = re.compile(r'[A-Za-z0-9_-]{1,60}')
YOUTUBE_SEARCHES_PER_DAY = 100
LIST_LIMIT = 400_000         # characters of a pasted list or an opened playlist file: about 6,000 songs
FILE_LIMIT = 64 * 1024**2    # a music library exported as XML can be tens of MB
FILE_JOB = 'playlist-file'   # the page's address while a playlist is being saved as a file; there is no plan
# Any web page can send requests to 127.0.0.1, and this server can change the user's playlists:
# every API call needs the token that only our own page receives, and the Host must be ours.
SECURITY_HEADERS = {
    'Content-Security-Policy': "default-src 'self'; frame-src https://www.youtube-nocookie.com "
                               "https://open.spotify.com https://w.soundcloud.com https://audius.co; object-src 'none'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def key_file(name, value, redirect):
    """What to write for a pasted key, or ApiError if it does not look like one. Messages never quote it."""
    if name == 'spotify':
        if not re.fullmatch(r'[0-9a-fA-F]{32}', value):
            raise ApiError(400, 'A Spotify Client ID is 32 characters: digits and the letters a to f.')
        return {'client_id': value.lower()}
    if name == 'audius':   # the shape is not documented, so only what surely is no key is refused
        if not re.fullmatch(r'[\w-]{16,200}', value):
            raise ApiError(400, 'An Audius API key is one word of letters and digits.')
        return {'client_id': value}
    try:
        data = json.loads(value)
    except ValueError:
        data = None
    if name == 'youtube':
        installed = data.get('installed') if isinstance(data, dict) else None
        if not (isinstance(installed, dict) and str(installed.get('client_id', '')).endswith('.apps.googleusercontent.com')
                and isinstance(installed.get('client_secret'), str) and installed.get('token_uri')):
            raise ApiError(400, 'Paste the whole JSON file of a Google OAuth client of the "Desktop app" type.')
        return {'installed': installed}
    raise ApiError(404, 'There is no such service.')


def save_new(folder, name, data):
    """Write <name>.csv, or "<name> (2).csv" when there is one already; never over an existing file."""
    for number in range(1, 1000):
        path = folder / (f'{name}.csv' if number == 1 else f'{name} ({number}).csv')
        try:
            with open(path, 'xb') as file:
                file.write(data)
            return path
        except FileExistsError:
            continue
    raise OSError('There are too many files with this name in Downloads.')


class JobOutput:
    """Collects what the core prints while a job runs (it replaces stdout for that time)."""

    echo = True

    def __init__(self, job):
        self.job, self.rest = job, ''

    def write(self, text):
        if self.echo and sys.__stdout__ is not None:   # sign-in links stay visible in the terminal too
            # A windowed app on Windows has no console, and a cp1252 console cannot print every title.
            with contextlib.suppress(OSError, ValueError):
                sys.__stdout__.write(text)
        *lines, self.rest = (self.rest + text).split('\n')
        for line in filter(None, lines):
            found = signin.parse(line)
            self.job['signin'] = found   # any other line means the sign-in is over
            if found:
                continue
            self.job['lines'] = (self.job['lines'] + [line])[-6:]
            if self.job['kind'] == 'apply' and line.startswith('Added:'):
                self.job['done'] += 1
        return len(text)

    def flush(self):
        pass


class App:
    """Everything the interface can do. One job (search or transfer) runs at a time."""

    def __init__(self, plans_dir, demo=False):
        self.plans, self.demo = Path(plans_dir), demo
        self.plans.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.token = secrets.token_urlsafe(24)
        self.lock = threading.RLock()
        self.job = None
        self.update = None   # {'version'} when a newer release is out (version.check)
        self.music = musicapi.Music(self)

    # --- plans ---------------------------------------------------------------------------------

    def path(self, name):
        if not isinstance(name, str) or not PLAN_NAME.fullmatch(name):
            raise ApiError(400, 'Invalid plan name.')
        return self.plans / f'{name}.json'

    def load(self, name):
        path = self.path(name)
        if not path.exists():
            raise ApiError(404, 'There is no such plan.')
        return dorieplay.load(path)

    def summary(self, name, plan):
        tracks = plan['tracks']
        return {'name': name, 'title': plan.get('name'), 'from': plan.get('from'), 'to': plan.get('to'),
                'total': len(tracks),
                'approved': sum(1 for t in tracks if t.get('approved') and t.get('match_id')),
                'applied': bool(plan.get('target_playlist_id')), 'target_url': plan.get('target_url') or '',
                'cleared': bool(plan.get('soundcloud_cleared')),
                'updated': self.path(name).stat().st_mtime}

    def summaries(self):
        found = []
        for path in self.plans.glob('*.json'):
            with contextlib.suppress(Exception):   # a broken file must not hide the other plans
                found.append(self.summary(path.stem, dorieplay.load(path)))
        return sorted(found, key=lambda plan: plan['updated'], reverse=True)

    def start_demo(self):
        """The page's "Try the demo": invented services until the program is started again."""
        if not self.demo:
            if self.busy():
                raise ApiError(409, 'Wait until the search or transfer has finished.')
            self.plans, self.music.demo_player = use_demo()
            self.demo, self.job = True, None   # a finished real task does not belong to the demo
        return self.state()

    def busy(self, name=None):
        job = self.job
        return bool(job and job['state'] == 'running' and (name is None or job['plan'] == name))

    # --- what the pages ask for ----------------------------------------------------------------

    def state(self):
        return {'demo': self.demo, 'job': self.job, 'plans': self.summaries(),
                'platforms': [{'name': p.NAME, 'label': p.LABEL, **self.connection(p)}
                              for p in platforms.PLATFORMS.values()],
                'youtube_searches_left': self.youtube_searches_left(), 'songbase': self.songbase(),
                'version': version.VERSION, 'update': self.update}

    @staticmethod
    def songbase():
        return {'on': bool(dorieplay.songbase_url()), 'locked': 'DORIEPLAY_SONGBASE' in os.environ}

    def save_settings(self, body):
        """The page's switches; for now only whether the song base is asked."""
        if not isinstance(body.get('songbase'), bool):
            raise ApiError(400, 'Invalid request.')
        if 'DORIEPLAY_SONGBASE' in os.environ:
            raise ApiError(409, 'DORIEPLAY_SONGBASE is set where the program was started, and it wins over this switch.')
        with self.lock:
            dorieplay.save_settings({'songbase': body['songbase']})
        return {'songbase': self.songbase()}

    def connection(self, platform):
        """Whether the key and a saved sign-in are in place; a guess from files, nothing is contacted."""
        no_key = not getattr(platform, 'NEEDS_KEY', True)   # SoundCloud runs on Dorie Play's own app
        own = getattr(platform, 'OWN_SERVER', False)
        # playlists the page can offer to choose from: the player's, a connected server's
        lists = hasattr(platform, 'my_playlists') and (platform is not platforms.files or bool(platform.my_playlists()))
        if self.demo:
            return {'key': True, 'no_key': no_key, 'signed_in': True, 'own': own, 'lists': lists}
        if own:
            saved = platform.saved()
            return {'key': bool(saved), 'no_key': False, 'signed_in': bool(saved), 'own': True, 'lists': bool(saved),
                    'address': saved['address'] if saved else '', 'user': saved['user'] if saved else ''}
        key = True if no_key else bool(platform.client_id() if hasattr(platform, 'client_id') else platform.CLIENT_FILE.exists())
        token = getattr(platform, 'TOKEN_FILE', None)   # the user's own files have no sign-in
        return {'key': key, 'no_key': no_key, 'signed_in': token is None or token.exists(), 'own': False, 'lists': lists}

    def connect(self, name, body):
        """Sign in to the user's own music server. The password goes to that server only and is not saved."""
        module = platforms.PLATFORMS.get(name)
        if not getattr(module, 'OWN_SERVER', False):
            raise ApiError(404, 'There is no such service.')
        if self.demo:
            raise ApiError(400, 'The demo connects to nothing.')
        if self.busy():
            raise ApiError(409, 'Wait until the running task is finished.')
        try:   # without the lock: a server that is off answers only after half a minute
            found = module.connect(body.get('address'), body.get('user'), body.get('password'))
        except (ValueError, PermissionError, RuntimeError) as error:
            raise ApiError(400, str(error)) from error
        with self.lock:
            if self.busy():   # started in the meantime: it must not go on with another server
                raise ApiError(409, 'Wait until the running task is finished.')
            module.remember(found)
            return {'saved': True, **self.connection(module)}

    def playlists(self, name):
        """The user's playlists of one service, for the page's list to choose from."""
        module = platforms.PLATFORMS.get(name)
        if not hasattr(module, 'my_playlists'):
            raise ApiError(404, 'There is no such service.')
        try:
            return {'playlists': module.my_playlists()}
        except (ValueError, PermissionError, RuntimeError) as error:
            raise ApiError(400, str(error)) from error

    def save_key(self, name, value, replace=False):
        """The set-up page: check that a pasted key has the right shape and save it in the data folder,
        readable only by this user. The value is never sent back, printed or logged; whether the key
        really works shows at the first sign-in. A saved sign-in belongs to the old key (YouTube's
        token even carries the old client inside), so it is removed: the next use signs in again."""
        if name == 'soundcloud':
            raise ApiError(404, 'SoundCloud needs no key.')
        if self.demo:
            raise ApiError(400, 'The demo does not save keys.')
        if name not in ('spotify', 'youtube', 'audius'):
            raise ApiError(404, 'There is no such service.')
        if name == 'spotify' and os.environ.get('SPOTIPY_CLIENT_ID'):
            raise ApiError(409, 'SPOTIPY_CLIENT_ID is set where the program was started (for example in '
                                '~/.zshrc), and it wins over a key saved here. Remove it there and start '
                                'the program again, or change the Client ID there.')
        if not isinstance(value, str) or not value.strip() or len(value) > 20000:
            raise ApiError(400, 'Paste the key first.')
        module = platforms.get(name)
        data = key_file(name, value.strip(), getattr(module, 'DEFAULT_REDIRECT', ''))
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Wait until the running task is finished.')
            if module.CLIENT_FILE.exists() and not replace:
                raise ApiError(409, 'A key for this service is already saved. Tick "Replace" to change it.')
            descriptor = os.open(module.CLIENT_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
                json.dump(data, file, indent=2)
            os.chmod(module.CLIENT_FILE, 0o600)
            module.TOKEN_FILE.unlink(missing_ok=True)
            module._client = None
            return {'saved': True, **self.connection(module)}

    def sign_out(self, name):
        """Sign out of a service that can end the access (revoked: it confirmed) and forget the sign-in here. The data of
        SoundCloud and Audius also leaves the saved plans and the search cache, so that Dorie Play keeps none of it."""
        module = platforms.PLATFORMS.get(name)
        if self.demo and module:
            raise ApiError(400, 'The demo has nothing to sign out of.')
        if not hasattr(module, 'disconnect'):
            raise ApiError(404, 'There is no such service.')
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Wait until the running task is finished.')
            revoked = module.disconnect()
            for path in self.plans.glob('*.json') if name in dorieplay.SESSION_ONLY else ():
                with contextlib.suppress(Exception):   # a broken file must not stop the sign-out
                    plan = dorieplay.load(path)
                    if (isinstance(plan, dict) and name in (plan.get('from'), plan.get('to'))
                            and not plan.get('soundcloud_cleared')):
                        dorieplay.save(path, dorieplay.clear_details(plan))
            with contextlib.suppress(OSError, ValueError):   # the sign-in is already gone: still answer
                dorieplay.read_cache()   # drops the answers that may not be kept and writes the file back
            return {'signed_out': True, 'revoked': revoked, **self.connection(module)}

    def youtube_searches_left(self):
        """An estimate from the search cache: searches made since midnight Pacific time, when YouTube
        resets its limit. Searches made by other programs with the same key are not seen."""
        try:
            pacific = ZoneInfo('America/Los_Angeles')
        except ZoneInfoNotFoundError:
            # shortcut: without a time zone database (Windows without tzdata) Pacific standard time is used,
            # an hour off in summer; tzdata is in requirements.txt
            pacific = timezone(timedelta(hours=-8))
        reset = datetime.now(pacific).replace(hour=0, minute=0, second=0).timestamp()
        try:
            cache = json.loads(dorieplay.CACHE.read_text(encoding='utf-8'))
            used = sum(1 for key, entry in cache.items() if key.startswith('youtube|') and entry['at'] >= reset)
        except (OSError, ValueError, KeyError, TypeError):
            used = 0
        return max(0, YOUTUBE_SEARCHES_PER_DAY - used)

    def plan(self, name):
        with self.lock:
            return {**self.summary(name, plan := self.load(name)), 'tracks': plan['tracks']}

    @staticmethod
    def link(url):
        """(link or list, its service) from what was pasted."""
        url = (url or '').strip() if isinstance(url, str) else ''
        if '\n' in url and len(url) > LIST_LIMIT:
            raise ApiError(400, f'The list is too long: at most {LIST_LIMIT:,} characters (about 6,000 songs). Split it into parts.')
        if not url or ('\n' not in url and len(url) > 500):
            raise ApiError(400, 'Paste a playlist link or a list of songs.')
        try:
            return url, platforms.detect(url)
        except ValueError as error:
            raise ApiError(400, str(error)) from error

    def start_file(self, url):
        """Read a playlist and save it as a CSV file in the user's Downloads: the way to services that let no program in."""
        url, source = self.link(url)
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Another task is still running.')

            def work(job):
                name, tracks = source.read_playlist(url)
                if not tracks:
                    raise ValueError('The playlist has no songs that can be transferred.')
                data = songfile.to_csv(name, tracks).encode()
                # The demo writes to its scratch folder. A Mac may refuse Downloads: then the data folder.
                for folder in [self.plans.parent] if self.demo else [Path.home() / 'Downloads', paths.data_folder()]:
                    try:
                        path = save_new(folder, mp3player.safe_name(name), data)
                        break
                    except OSError as error:
                        failed = error
                else:
                    raise failed
                lines = [songfile.text.line({**track, 'isrc': ''}) for track in tracks]
                job['result'] = {'path': str(path), 'songs': len(tracks), 'text': '\n'.join(filter(None, lines))}
            return self.run('file', FILE_JOB, work)

    def show_file(self):
        """Open the folder with the file just saved. The page sends no path: only our own file can be shown."""
        job = self.job
        path = Path(job['result']['path']) if job and job['kind'] == 'file' and job['result'] else None
        if not path or not path.exists():
            raise ApiError(404, 'The file is not there any more.')
        command = {'darwin': ['open', '-R', str(path)], 'win32': f'explorer /select,"{path}"'}.get(
            sys.platform, ['xdg-open', str(path.parent)])
        with contextlib.suppress(OSError):
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {}

    def start_plan(self, url, to=None):
        """Search a playlist. Continues an unfinished plan of the same playlist, or opens the finished one."""
        url, source = self.link(url)
        try:
            target = platforms.get(to) if to else next(p for p in platforms.PLATFORMS.values() if p is not source)
        except ValueError as error:
            raise ApiError(400, str(error)) from error
        if target is source:
            raise ApiError(400, 'Source and target are the same platform.')
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Another task is still running.')
            name = None
            for summary in self.summaries():
                plan = self.load(summary['name'])
                if (plan.get('from') == source.NAME and plan.get('to') == target.NAME and not summary['applied']
                        and not plan.get('soundcloud_cleared')
                        and dorieplay.same_playlist(source, plan.get('source'), url)):
                    name = summary['name']
                    break
            if name is None:
                name = time.strftime('plan-%Y%m%d-%H%M%S')
            args = types.SimpleNamespace(playlist=url, to=target.NAME, plan=str(self.path(name)),
                                         force=False, no_cache=False)

            def work(job):
                def progress(done, total):
                    job['done'], job['total'] = done, total
                try:
                    dorieplay.make_plan(args, progress)
                except ValueError as error:
                    if 'already complete' in str(error):       # a finished plan is simply opened
                        return
                    if 'playlist changed' not in str(error):
                        raise
                    # The playlist was edited since that plan was made: keep the old plan, start a new one.
                    job['plan'] = time.strftime('plan-%Y%m%d-%H%M%S')
                    args.plan = str(self.path(job['plan']))
                    dorieplay.make_plan(args, progress)
            return self.run('plan', name, work)

    def edit(self, name, index, approved, match_id):
        """The user's decision for one song: take a candidate, or leave the song out."""
        with self.lock:
            if self.busy(name):
                raise ApiError(409, 'Wait until the running task is finished.')
            plan = self.load(name)
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(plan['tracks']):
                raise ApiError(400, 'There is no such song in the plan.')
            track = plan['tracks'][index]
            if approved:
                if match_id not in [c.get('id') for c in track.get('candidates') or []]:
                    raise ApiError(400, 'Choose one of the candidates of this song.')
                track['match_id'] = match_id
            track['approved'], track['decided'] = bool(approved), True
            dorieplay.save(self.path(name), plan)
            return {**self.summary(name, plan), 'track': track}

    def start_apply(self, name):
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Another task is still running.')
            plan = self.load(name)
            approved = sum(1 for t in plan['tracks'] if t.get('approved') and t.get('match_id'))
            if not approved:
                raise ApiError(400, 'No approved songs in this plan yet.')
            path = self.path(name)

            def work(job):
                job['total'] = approved
                job['result'] = result = dorieplay.apply_plan(types.SimpleNamespace(plan=str(path)))
                saved = dorieplay.load(path)
                saved['target_url'] = result['url']
                dorieplay.save(path, saved)
            return self.run('apply', name, work)

    def start_again(self, name):
        """After new files were added: look again for the songs that were not found. Only for the user's own
        files; on a service it would spend the daily searches on the same answers."""
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Another task is still running.')
            plan = self.load(name)
            if plan.get('to') != 'files' or plan.get('soundcloud_cleared'):
                raise ApiError(400, 'Only a plan to your own files can be searched again.')

            def work(job):
                def progress(done, total):
                    job['done'], job['total'] = done, total
                dorieplay.search_again(self.path(name), progress)
            return self.run('plan', name, work)

    def start_check(self, name):
        """Before an export to YouTube Music: ask YouTube which chosen videos are gone (1 quota unit
        per 50). The answer lives only in the job, never in the plan file (YouTube's rules on API data)."""
        with self.lock:
            if self.busy():
                raise ApiError(409, 'Another task is still running.')
            plan = self.load(name)
            if plan.get('to') != 'youtube':
                raise ApiError(400, 'Only a plan to YouTube can be checked.')
            target = platforms.get('youtube')
            chosen = []
            for index, track in enumerate(plan['tracks']):
                if track.get('approved') and track.get('match_id'):
                    with contextlib.suppress(ValueError):   # an unreadable hand-edited link: apply reports it
                        chosen.append((index, dorieplay.chosen_id(track, target)))
            if not chosen:
                raise ApiError(400, 'No approved songs in this plan yet.')

            def work(job):
                job['total'] = len(chosen)
                gone = target.unavailable([video for _, video in chosen])
                job['done'] = len(chosen)
                job['result'] = {'unavailable': [{'index': i, 'id': v} for i, v in chosen if v in gone]}
                print(f'Checked {len(chosen)} videos, not available: {len(job["result"]["unavailable"])}.')
            return self.run('check', name, work)

    def run(self, kind, name, work):
        job = self.job = {'kind': kind, 'plan': name, 'state': 'running', 'done': 0, 'total': 0,
                          'lines': [], 'error': '', 'result': None, 'signin': None, 'quota': False,
                          'started': time.time()}
        begun = dict(job)   # quick work may end before the answer leaves: the page must first see it running

        def target():
            try:
                with contextlib.redirect_stdout(JobOutput(job)):
                    work(job)
                job['state'] = 'done'
            except Exception as error:   # shown to the user; progress so far is in the plan file
                # the page shows the YouTube limit by this flag, never by reading the English error text
                job['quota'] = str(error) == youtube.QUOTA_MESSAGE
                job['error'], job['state'] = f'{error}', 'error'
        threading.Thread(target=target, daemon=True).start()
        return begun


def make_handler(app, port):
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}

    class Handler(BaseHTTPRequestHandler):
        server_version = 'DoriePlay'

        def reply(self, status, body, kind='application/json'):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind if kind.startswith(('image/', 'font/')) else f'{kind}; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            for header, value in SECURITY_HEADERS.items():
                self.send_header(header, value)
            self.end_headers()
            self.wfile.write(data)

        def handle_api(self, method):
            try:
                if self.headers.get('Host') not in hosts:
                    raise ApiError(403, 'Open the address printed by the program.')
                path, _, query = self.path.partition('?')
                if method == 'GET' and path.startswith(('/media/', '/cover/')) and app.music.serve(self, path, query):
                    return None
                if method == 'GET' and path in STATIC:
                    file, kind = STATIC[path]
                    page = (WEB / file).read_bytes()
                    if kind.startswith('text/'):   # images and fonts are bytes, exactly as stored
                        page = page.replace(b'__TOKEN__', app.token.encode())
                    return self.reply(200, page, kind)
                if not path.startswith('/api/'):
                    raise ApiError(404, 'Not found.')
                if not secrets.compare_digest(self.headers.get('X-Dorie-Token') or '', app.token):
                    raise ApiError(403, 'Reload the page.')
                body = {}
                if method == 'POST' and path == '/api/songfile':   # the file itself, not JSON
                    length = int(self.headers.get('Content-Length') or 0)
                    if not 0 <= length <= FILE_LIMIT:
                        raise ApiError(413, 'This file is too large.')
                    name = unquote(re.sub(r'^name=', '', query))[:200]
                    try:
                        return self.reply(200, {'lists': songfile.read(name, self.rfile.read(length))})
                    except ValueError as error:
                        raise ApiError(400, str(error)) from error
                if method == 'POST':
                    length = int(self.headers.get('Content-Length') or 0)
                    if length > 3 * LIST_LIMIT:   # Cyrillic letters are 2 bytes each, line ends are escaped
                        raise ApiError(413, 'Request is too large.')
                    try:
                        body = json.loads(self.rfile.read(length) or b'{}')
                    except ValueError as error:
                        raise ApiError(400, 'Invalid request.') from error
                    if not isinstance(body, dict):
                        raise ApiError(400, 'Invalid request.')
                parts = path[5:].split('/')
                if (method, parts) == ('GET', ['state']):
                    return self.reply(200, app.state())
                if (method, parts) == ('GET', ['job']):
                    return self.reply(200, {'job': app.job})
                if (method, parts) == ('POST', ['plans']):
                    return self.reply(200, app.start_plan(body.get('url'), body.get('to') or None))
                if method == 'GET' and len(parts) == 2 and parts[0] == 'plans':
                    return self.reply(200, app.plan(parts[1]))
                if method == 'POST' and len(parts) == 3 and parts[0] == 'plans' and parts[2] == 'track':
                    return self.reply(200, app.edit(parts[1], body.get('index'), body.get('approved'),
                                                    body.get('match_id')))
                if method == 'POST' and len(parts) == 3 and parts[0] == 'plans' and parts[2] == 'apply':
                    return self.reply(200, app.start_apply(parts[1]))
                if method == 'POST' and len(parts) == 3 and parts[0] == 'plans' and parts[2] == 'check':
                    return self.reply(200, app.start_check(parts[1]))
                if (method, parts) == ('POST', ['file']):
                    return self.reply(200, app.start_file(body.get('url')))
                if (method, parts) == ('POST', ['file', 'show']):
                    return self.reply(200, app.show_file())
                if method == 'GET' and len(parts) == 2 and parts[0] == 'playlists':
                    return self.reply(200, app.playlists(parts[1]))
                if method == 'POST' and len(parts) == 2 and parts[0] == 'connect':
                    return self.reply(200, app.connect(parts[1], body))
                if (method, parts) == ('POST', ['demo']):
                    return self.reply(200, app.start_demo())
                if method == 'POST' and len(parts) == 3 and parts[0] == 'plans' and parts[2] == 'again':
                    return self.reply(200, app.start_again(parts[1]))
                if parts[0] == 'music':
                    try:
                        return self.reply(200, app.music.handle(method, parts[1:], body))
                    except ValueError as error:
                        raise ApiError(400, str(error)) from error
                    except LookupError:
                        raise ApiError(404, 'Not found.') from None
                if (method, parts) == ('POST', ['settings']):
                    return self.reply(200, app.save_settings(body))
                if method == 'POST' and len(parts) == 2 and parts[0] == 'keys':
                    return self.reply(200, app.save_key(parts[1], body.get('value'), body.get('replace') is True))
                if method == 'POST' and len(parts) == 2 and parts[0] == 'signout':
                    return self.reply(200, app.sign_out(parts[1]))
                raise ApiError(404, 'Not found.')
            except ApiError as error:
                self.reply(error.status, {'error': str(error)})
            except Exception as error:
                self.reply(500, {'error': f'{type(error).__name__}: {error}'})

        def do_GET(self):
            self.handle_api('GET')

        def do_POST(self):
            self.handle_api('POST')

        def log_message(self, *args):
            pass

    return Handler


class _Server(signin.ExclusiveBind, ThreadingHTTPServer):
    """On Windows a second copy must not share the port (see signin.ExclusiveBind)."""
    request_queue_size = 128   # with the usual 5, macOS resets some of the files and covers a page asks for at once


def serve(app, port=0):
    """(server, port). Port 0 lets the system pick a free one (tests)."""
    server = _Server(('127.0.0.1', port), BaseHTTPRequestHandler)
    server.RequestHandlerClass = make_handler(app, server.server_address[1])
    return server, server.server_address[1]


def use_demo():
    """Invented services, songs and a scratch folder for the rest of this run; returns the demo's plans folder and the
    folder that stands for an MP3 player."""
    import demo as fake
    scratch = Path(tempfile.mkdtemp(prefix='dorieplay-demo-')).resolve()
    atexit.register(shutil.rmtree, scratch, ignore_errors=True)   # the invented music is about 20 MB
    # first everything that can fail (a full disk), then the switch: never half real, half demo
    fake.make_music(scratch / 'music')
    music = library.Library(scratch)
    music.add_folder(scratch / 'music')
    music.scan()
    fake.make_history(music)
    player = scratch / 'MP3 PLAYER'
    player.mkdir()
    library._library = music
    platforms.PLATFORMS.clear()
    platforms.PLATFORMS.update(fake.platforms_for_demo(), files=fake.files)
    dorieplay.CACHE = scratch / 'cache.json'   # the demo neither reads nor fills the real cache
    dorieplay.SETTINGS = scratch / 'settings.json'
    os.environ['DORIEPLAY_SONGBASE'] = ''   # invented songs: never ask the real song base
    return scratch / 'plans', player


def make_app(demo):
    """The app over the real services, or over invented ones in a scratch folder (--demo)."""
    if not demo:
        return App(PLANS)
    plans, player = use_demo()
    app = App(plans, demo=True)
    app.music.demo_player = player
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--demo', action='store_true', help='Invented playlist and fake services, no keys needed')
    parser.add_argument('--port', type=int, default=8765, help='Not 8888 or 8890: sign-in uses those')
    parser.add_argument('--no-browser', action='store_true', help='Do not open the page automatically')
    args = parser.parse_args()
    paths.ensure(paths.data_folder())
    app = make_app(args.demo)
    try:
        server, port = serve(app, args.port)
    except OSError as error:
        parser.exit(1, f'Cannot start on port {args.port} ({error.strerror}). Is Dorie Play already running? '
                       'Try --port 8766.\n')
    url = f'http://127.0.0.1:{port}/'
    print(f'Dorie Play{" (demo)" if args.demo else ""}: {url}\nStop with Ctrl+C.', flush=True)
    if not args.no_browser:
        signin.open_url(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')


if __name__ == '__main__':
    main()
