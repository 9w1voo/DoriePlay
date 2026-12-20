"""The player's part of the local server: /api/music/... and the sound and cover files.

server.py checks the Host and the token before anything here runs. <audio> and <img> cannot send a header, so
/media and /cover use a second random key in the address instead; it opens nothing but the user's own songs.
"""
import contextlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import dorieplay
import library
import mp3player

BUSY = 'Another task is still running. Try again when it is finished.'
SAFE = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer'}
PICK = {   # the system's own "choose a folder" window: a web page is never told where a folder is
    'darwin': ['osascript', '-e', 'activate', '-e', 'POSIX path of (choose folder)'],
    'win32': ['powershell', '-NoProfile', '-STA', '-Command',
              '[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; '
              '$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; '
              '$pick = New-Object System.Windows.Forms.FolderBrowserDialog; '
              'if ($pick.ShowDialog($owner) -eq "OK") { $pick.SelectedPath }']}


class Music:
    def __init__(self, app):
        self.app, self.key = app, secrets.token_urlsafe(24)
        self.stop, self.picking = threading.Event(), threading.Lock()
        self.demo_player = None   # the demo shows an invented player, never the real disks

    def handle(self, method, parts, body):
        """The answer for /api/music/<parts>; ValueError texts are shown to the user, LookupError = 404."""
        songs, name, rest = library.get(), parts[0] if parts else '', parts[1:]
        if method == 'GET':
            if not parts:
                return self.state()
            if name == 'lyrics' and len(rest) == 1:
                return songs.lyrics(rest[0], online=self.online_lyrics())
            if name == 'devices' and not rest:
                return {'devices': self.devices(), 'ffmpeg': bool(mp3player.ffmpeg())}
        elif method == 'POST':
            if name == 'folders' and not rest:
                if self.app.busy():   # before the change: it is only complete after a scan
                    raise ValueError(BUSY)
                songs.remove_folder(body['remove']) if body.get('remove') else songs.add_folder(body.get('add'))
                return self.scan()
            if name == 'pick' and not rest:
                return {'folder': self.pick()}
            if name == 'scan' and not rest:
                return self.scan()
            if name == 'settings' and not rest:
                if not isinstance(body.get('lyrics'), bool):
                    raise ValueError('Invalid request.')
                if self.app.demo:
                    raise ValueError('The demo sends nothing anywhere, so it does not look for lyrics online.')
                dorieplay.save_settings({'lyrics': body['lyrics']})
                return {'online': body['lyrics']}
            if name == 'lists' and len(rest) <= 1:
                if rest:
                    songs.edit(rest[0], add=self.ids(body.get('add')), remove=body.get('remove'), song=body.get('song'),
                               name=body.get('name'), delete=body.get('delete') is True)
                else:
                    songs.create(body.get('name'), self.ids(body.get('add')))
                return {'playlists': songs.playlists}
            if name == 'played' and not rest:
                songs.played(body.get('song'), body.get('from'))
                return songs.history()
            if name == 'forget' and not rest:
                songs.forget_history()
                return songs.history()
            if name == 'export' and not rest:
                return self.export(body)
            if name == 'stop' and not rest:
                self.stop.set()
                return {}
        raise LookupError

    @staticmethod
    def ids(value):
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(key, str) for key in value):
            raise ValueError('Invalid request.')
        return value

    @staticmethod
    def online_lyrics():
        return dorieplay.settings().get('lyrics') is True

    def state(self):
        songs = library.get()
        usual = Path.home() / 'Music'
        return {'key': self.key, 'online': self.online_lyrics(), 'playlists': songs.playlists,
                'history': songs.history(), 'folders': [{'path': folder, 'there': Path(folder).is_dir()} for folder in songs.folders],
                'usual': str(usual) if not self.app.demo and usual.is_dir() else '',
                'tracks': [{'id': key, 'kind': Path(track['path']).suffix[1:].lower(), **{field: track[field] for field in
                            ('title', 'artist', 'album', 'album_artist', 'number', 'disc', 'seconds', 'cover')}}
                           for key, track in songs.tracks.items()]}

    def scan(self):
        def work(job):
            def progress(done, total):
                job['done'], job['total'] = done, total
            job['result'] = {'songs': library.get().scan(progress)}
        return self.start('scan', work)

    def start(self, kind, work):
        with self.app.lock:
            if self.app.busy():
                raise ValueError(BUSY)
            return self.app.run(kind, None, work)

    def pick(self):
        """The folder the user chose in the system's window, or None. The window can stay open for minutes."""
        command = PICK.get(sys.platform)
        if not command or not self.picking.acquire(blocking=False):
            return None
        try:
            answer = subprocess.run(command, capture_output=True, timeout=600, creationflags=mp3player.NO_WINDOW)
            return answer.stdout.decode('utf-8', 'replace').strip() or None
        except (OSError, subprocess.SubprocessError):
            return None
        finally:
            self.picking.release()

    def devices(self):
        if self.app.demo:
            return [disk for disk in [self.demo_player and mp3player.describe(self.demo_player)] if disk]
        return mp3player.devices()

    def export(self, body):
        device = next((disk for disk in self.devices() if disk['id'] == body.get('device')), None)
        if not device:   # only a disk the program itself found: a path from outside is never written to
            raise ValueError('The player is not connected any more.')
        if not device['writable']:
            raise ValueError('This computer can only read this player, not write to it.')
        chosen = [library.get().track(key) for key in self.ids(body.get('songs'))]
        if not chosen:
            raise ValueError('There are no songs to copy.')
        title = body.get('name') if isinstance(body.get('name'), str) else 'Dorie Play'
        self.stop.clear()

        def work(job):
            def progress(done, total):
                job['done'], job['total'] = done, total
            job['total'] = len(chosen)
            job['result'] = mp3player.export(chosen, device['id'], title, body.get('convert') is True, progress,
                                             self.stop.is_set)
        return self.start('export', work)

    # --- sound and covers ----------------------------------------------------------------------

    def serve(self, handler, path, query):
        """/media/<id>?k=<key> and /cover/<id>?k=<key>; False when the address is not one of ours."""
        found = re.fullmatch(r'/(media|cover)/([0-9a-f]{16})', path)
        if not found or not secrets.compare_digest(query.encode(), f'k={self.key}'.encode()):
            return False
        try:
            song = Path(library.get().track(found[2])['path'])
            cover = library.get().cover(found[2]) if found[1] == 'cover' else None
            if found[1] == 'cover' and not cover:
                return False
            file = None if cover else open(song, 'rb')
            size = song.stat().st_size
        except (OSError, ValueError):   # the file is gone
            return False
        with contextlib.suppress(OSError), file or contextlib.nullcontext():
            # suppressed: the browser jumped to another place in the song or went away, or the disk was pulled out;
            # the answer has begun, so there is nothing left to say
            if cover:   # kept for the visit: a list asks for the same cover many times
                self.head(handler, 200, cover[0], len(cover[1]), {'Cache-Control': 'private, max-age=3600'})
                handler.wfile.write(cover[1])
            else:
                self.sound(handler, file, size, library.AUDIO[song.suffix.lower()])
        handler.close_connection = True
        return True

    @staticmethod
    def head(handler, status, kind, length, extra):
        handler.send_response(status)
        for header, value in {'Content-Type': kind, 'Content-Length': str(length), **SAFE, **extra}.items():
            handler.send_header(header, value)
        handler.end_headers()

    def sound(self, handler, file, size, kind):
        """The whole file or the asked part of it. Safari plays nothing without a right answer to 'bytes=0-1'."""
        extra = {'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store'}
        asked = re.fullmatch(r'bytes=(\d*)-(\d*)', handler.headers.get('Range') or '')
        if not asked or not (asked[1] or asked[2]):
            self.head(handler, 200, kind, size, extra)
            shutil.copyfileobj(file, handler.wfile, 256 * 1024)
            return
        if asked[1]:
            start, end = int(asked[1]), min(int(asked[2] or size - 1), size - 1)
        else:   # the last N bytes
            start, end = max(0, size - int(asked[2])), size - 1
        if start > end:
            self.head(handler, 416, kind, 0, {**extra, 'Content-Range': f'bytes */{size}'})
            return
        self.head(handler, 206, kind, end - start + 1, {**extra, 'Content-Range': f'bytes {start}-{end}/{size}'})
        file.seek(start)
        left = end - start + 1
        while left and (piece := file.read(min(left, 256 * 1024))):
            handler.wfile.write(piece)
            left -= len(piece)
