"""The user's own music files: folders, tags, covers, lyrics and playlists.

Three files in the data folder: music.json (folders and playlists, the user's choices), music-index.json (what was
read from the files; losing it only costs a new scan) and music-history.json (what was listened to). A song's id comes from its path, and the page only ever
sends ids, never paths. Nothing here goes to the network except `online_lyrics`, and only when the user switched
it on.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import unicodedata
from collections import Counter
from pathlib import Path

import paths
import version
from matching import normalize, parse_video

# What browsers play; AIFF and Ogg do not play everywhere, the page skips a file it cannot play.
AUDIO = {'.mp3': 'audio/mpeg', '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.flac': 'audio/flac', '.wav': 'audio/wav',
         '.ogg': 'audio/ogg', '.opus': 'audio/ogg', '.aif': 'audio/aiff', '.aiff': 'audio/aiff'}
LIKED = 'liked'   # the playlist behind the heart button; always there, its name is the page's text
NUMBER = re.compile(r'^(?:\d{1,3}[.)]\s*|\d{1,3}\s*[-_]\s+|0\d[\s_-]+)')   # "01. Song", "7 - Song", "03 Song"
STAMP = re.compile(r'\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]')
LRCLIB = 'https://lrclib.net/api/get'
SOURCE = re.compile(r'(artist|album|list)/.{1,1000}', re.DOTALL)   # where a song was started from, as in the page's address
_library = None


def get():
    """The library of this program (the demo and the tests put their own in its place)."""
    global _library
    if _library is None:
        _library = Library(paths.data_folder())
    return _library


def _read(path):
    try:
        found = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except ValueError:
        found = None
    if isinstance(found, dict):
        return found
    path.replace(path.with_suffix('.broken.json'))   # the next save must not wipe playlists a person could still rescue
    return {}


def _save(path, data):
    temp = path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def _text(value):
    """A tag as one clean line; file names on a Mac come with separate accents (й as и + ˘)."""
    return ' '.join(unicodedata.normalize('NFC', str(value or '')).split())


def read_tags(path):
    """What the page and the matching need to know about a file; a file without tags is named by its file name."""
    tag = None
    try:
        from tinytag import TinyTag
        tag = TinyTag.get(str(path), image=True)
    except Exception:   # a broken file, or tinytag is not installed: the file name still says what it is
        pass
    title, artist = _text(tag and tag.title), _text(tag and tag.artist)
    if not title:
        artists, title = parse_video(NUMBER.sub('', _text(path.stem).replace('_', ' ')), '')
        artist = artist or ', '.join(a for a in artists if a)
    isrc = (tag.other.get('isrc') or [''])[0] if tag else ''
    return {'title': title or _text(path.stem), 'artist': artist, 'album': _text(tag and tag.album),
            'album_artist': _text(tag and tag.albumartist), 'number': (tag and tag.track) or 0,
            'disc': (tag and tag.disc) or 0, 'seconds': round((tag and tag.duration) or 0, 1), 'isrc': _text(isrc),
            'cover': bool(tag and tag.images.any) or folder_cover(path) is not None}


def folder_cover(path):
    for name in ('cover.jpg', 'cover.png', 'folder.jpg', 'front.jpg'):
        if (path.parent / name).is_file():
            return path.parent / name
    return None


def image_kind(data):
    """By the first bytes, not by what the tag claims: only a picture may leave the server as one."""
    for start, kind in ((b'\xff\xd8\xff', 'image/jpeg'), (b'\x89PNG', 'image/png'), (b'GIF8', 'image/gif')):
        if data.startswith(start):
            return kind
    return 'image/webp' if data[:4] == b'RIFF' and data[8:12] == b'WEBP' else None


def parse_lyrics(text):
    """[{'at': seconds or None, 'text'}]: .lrc lines with times are sorted, plain text keeps its order."""
    offset = re.search(r'\[offset:\s*([+-]?\d+)\s*\]', text, re.IGNORECASE)
    shift = int(offset[1]) / 1000 if offset else 0
    timed = []
    for line in text.splitlines():
        stamps = STAMP.findall(line)
        words = re.sub(r'<\d+:[\d.]+>', '', STAMP.sub('', line)).strip()   # <00:12.00> = word times, not shown
        timed += [{'at': max(0, int(m) * 60 + float(s.replace(':', '.')) - shift), 'text': words} for m, s in stamps]
    if timed:
        return sorted(timed, key=lambda line: line['at'])
    lines = [line.strip() for line in text.strip().splitlines()]
    return [{'at': None, 'text': line} for line in lines if not re.fullmatch(r'\[\w+:.*\]', line)]


class Library:
    def __init__(self, folder):
        self.choices_file, self.index_file = Path(folder) / 'music.json', Path(folder) / 'music-index.json'
        self.lock = threading.RLock()
        choices = _read(self.choices_file)
        self.folders = [f for f in choices.get('folders') or [] if isinstance(f, str)]
        self.playlists = [p for p in choices.get('playlists') or [] if isinstance(p, dict) and p.get('id')]
        if not self.playlist(LIKED):
            self.playlists.insert(0, {'id': LIKED, 'name': '', 'ids': []})
        self.tracks = _read(self.index_file)
        self.history_file = Path(folder) / 'music-history.json'
        history = _read(self.history_file)
        # how often each song was played, and the last plays, newest first: [song, source or '']
        self.plays = {key: n for key, n in (history.get('plays') or {}).items() if isinstance(n, int)}
        self.recent = [one for one in history.get('recent') or [] if isinstance(one, list) and len(one) == 2 and all(isinstance(part, str) for part in one)]
        self._words = (None, {})      # (the tracks it was built from, word -> ids)
        self._online = {}             # lyrics from LRCLIB, for this run only

    def save(self):
        _save(self.choices_file, {'folders': self.folders, 'playlists': self.playlists})

    # --- folders and files ---------------------------------------------------------------------

    def add_folder(self, text):
        text = str(text or '').strip().strip('\'"')
        folder = Path(text).expanduser()
        if not text or not folder.is_absolute() or not folder.is_dir():
            raise ValueError('There is no such folder. Paste the full path, for example /Users/me/Music.')
        folder = folder.resolve()
        if folder == Path(folder.anchor):
            raise ValueError('Choose a folder with music, not the whole disk.')
        with self.lock:
            if any(folder.is_relative_to(known) for known in self.folders):
                raise ValueError('This folder is already in your music.')
            # a parent replaces the folders inside it
            self.folders = [known for known in self.folders if not Path(known).is_relative_to(folder)] + [str(folder)]
            self.save()

    def remove_folder(self, text):
        """Forget the folder; the files themselves are not touched."""
        with self.lock:
            self.folders = [known for known in self.folders if known != text]
            self.save()

    def scan(self, progress=None):
        """Read new and changed files; unchanged ones (same size and time) are taken from the index."""
        with self.lock:
            folders, old = list(self.folders), self.tracks
        found, files = {}, []
        for folder in folders:
            if not Path(folder).is_dir():   # an unplugged disk: its songs stay in the playlists
                found.update({i: t for i, t in old.items() if Path(t['path']).is_relative_to(folder)})
                continue
            for place, inner, names in os.walk(folder):
                inner[:] = [name for name in inner if not name.startswith('.')]
                files += [Path(place) / name for name in names
                          if not name.startswith('.') and Path(name).suffix.lower() in AUDIO]
        for number, path in enumerate(files, 1):
            try:
                if path.is_symlink():   # it could point outside the folders the user chose
                    continue
                stat = path.stat()
                key = hashlib.sha1(str(path).encode('utf-8', 'surrogateescape')).hexdigest()[:16]
                known = old.get(key)
                if not (known and known['size'] == stat.st_size and known['mtime'] == stat.st_mtime):
                    known = {'path': str(path), 'size': stat.st_size, 'mtime': stat.st_mtime, **read_tags(path)}
                found[key] = known
            except (OSError, UnicodeError):   # vanished or unreadable while scanning
                continue
            if progress:
                progress(number, len(files))
        with self.lock:
            self._follow_moves(old, found)
            self.tracks = found
            _save(self.index_file, found)
        return len(found)

    def _follow_moves(self, old, new):
        """A moved or renamed file gets a new id: the same size, title and artist keep it in the playlists."""
        def mark(track):
            return track['size'], track['title'], track['artist']
        fresh = {mark(track): key for key, track in new.items() if key not in old}
        moved = {key: fresh[mark(track)] for key, track in old.items() if key not in new and mark(track) in fresh}
        if moved:
            for playlist in self.playlists:
                playlist['ids'] = [moved.get(key, key) for key in playlist['ids']]
            self.save()
            plays = Counter()   # a file that came back to an old place joins the plays it had there
            for key, n in self.plays.items():
                plays[moved.get(key, key)] += n
            self.plays = dict(plays)
            self.recent = [[moved.get(key, key), source] for key, source in self.recent]
            self.save_history()

    def track(self, key):
        found = self.tracks.get(key) if isinstance(key, str) else None
        if not found:
            raise ValueError('This song is not in your music any more.')
        return found

    def cover(self, key):
        """(kind, bytes) or None."""
        path = Path(self.track(key)['path'])
        data = None
        try:
            from tinytag import TinyTag
            image = TinyTag.get(str(path), tags=True, duration=False, image=True).images.any
            data = image.data if image else None
        except Exception:
            pass
        if not data and folder_cover(path):
            data = folder_cover(path).read_bytes()
        kind = image_kind(data) if data else None
        return (kind, data) if kind else None

    # --- matching a playlist with the files ----------------------------------------------------

    def search(self, track):
        """Candidates for matching.rank: the songs that share the most words with this one."""
        tracks = self.tracks
        if self._words[0] is not tracks:
            words = {}
            for key, song in tracks.items():
                for word in set(normalize(f"{song['title']} {song['artist']}").split()):
                    words.setdefault(word, []).append(key)
            self._words = (tracks, words)
        words = self._words[1]
        hits = Counter(key for word in set(normalize(f"{track['title']} {' '.join(track['artists'])}").split())
                       for key in words.get(word, ()))
        return [{'id': key, 'title': tracks[key]['title'], 'artist': tracks[key]['artist'],
                 'seconds': round(tracks[key]['seconds']), 'topic': False, 'url': '', 'isrc': tracks[key]['isrc'],
                 'album': tracks[key]['album']} for key, _ in hits.most_common(40)]

    # --- playlists -----------------------------------------------------------------------------

    def playlist(self, key):
        return next((p for p in self.playlists if p['id'] == key), None)

    def create(self, name, ids=()):
        name = _text(name)[:120]
        if not name:
            raise ValueError('Give the playlist a name.')
        with self.lock:
            playlist = {'id': secrets.token_hex(6), 'name': name, 'ids': []}
            self.playlists.append(playlist)
            self.edit(playlist['id'], add=list(ids))
            return playlist

    def edit(self, key, add=None, remove=None, song=None, name=None, delete=False):
        """`remove` is a place in the list (a song may be there twice), `song` the one the page saw there."""
        with self.lock:
            playlist = self.playlist(key)
            if not playlist:
                raise ValueError('There is no such playlist.')
            if (delete or name is not None) and key == LIKED:
                raise ValueError('This playlist cannot be renamed or deleted.')
            if delete:
                self.playlists.remove(playlist)
            if name is not None:
                playlist['name'] = _text(name)[:120] or playlist['name']
            if add:
                playlist['ids'] += [one for one in add if self.track(one)]
            if remove is not None:
                if not isinstance(remove, int) or isinstance(remove, bool) or not 0 <= remove < len(playlist['ids']):
                    raise ValueError('There is no such song in the playlist.')
                if song is not None and playlist['ids'][remove] != song:   # changed in another window
                    raise ValueError('This playlist has changed. Reload the page.')
                del playlist['ids'][remove]
            self.save()
            return playlist

    # --- what was listened to: only on this computer ---------------------------------------------

    def played(self, key, source=''):
        self.track(key)
        source = source if isinstance(source, str) and SOURCE.fullmatch(source) else ''
        with self.lock:
            self.plays[key] = self.plays.get(key, 0) + 1
            self.recent = [[key, source], *(one for one in self.recent if one != [key, source])][:200]
            self.save_history()

    def forget_history(self):
        with self.lock:
            self.plays, self.recent = {}, []
            self.save_history()

    def history(self):
        return {'plays': self.plays, 'recent': self.recent}

    def save_history(self):
        _save(self.history_file, self.history())

    # --- lyrics --------------------------------------------------------------------------------

    def lyrics(self, key, online=False):
        """{'lines': [...], 'from': 'file' | 'tags' | 'lrclib' | ''}: next to the file, in its tags, then online."""
        song = self.track(key)
        path = Path(song['path'])
        for suffix in ('.lrc', '.txt'):
            beside = path.with_suffix(suffix)
            if beside.is_file() and not beside.is_symlink() and beside.stat().st_size < 200_000:
                return {'lines': parse_lyrics(_decode(beside.read_bytes())), 'from': 'file'}
        try:
            from tinytag import TinyTag
            other = TinyTag.get(str(path), duration=False).other
            text = '\n'.join(other.get('lyrics') or other.get('uslt') or [])
        except Exception:
            text = ''
        if text.strip():
            return {'lines': parse_lyrics(text), 'from': 'tags'}
        if online and song['artist']:
            if key not in self._online:
                self._online[key] = online_lyrics(song)
            if self._online[key]:
                return {'lines': parse_lyrics(self._online[key]), 'from': 'lrclib'}
        return {'lines': [], 'from': ''}


def _decode(data):
    """Old .lrc files in Ukrainian or Russian are often in the Windows encoding."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', 'replace')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1251', 'replace')


def online_lyrics(song):
    """The text from LRCLIB (free, no key), or '' when it has none. Sends title, artist and length only."""
    import requests
    answer = requests.get(LRCLIB, timeout=8, params={
        'track_name': song['title'], 'artist_name': song['artist'], 'duration': round(song['seconds'])},
        headers={'User-Agent': f'DoriePlay v{version.VERSION} (https://dorieplay.com)'})   # LRCLIB asks for this
    if answer.status_code == 404:
        return ''
    if not answer.ok:
        raise ValueError(f'The lyrics site did not answer ({answer.status_code}). Try again later.')
    found = answer.json()
    return found.get('syncedLyrics') or found.get('plainLyrics') or ''
