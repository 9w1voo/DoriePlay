"""Playlists in files: the way in and out for services that let no program in (Apple Music, Amazon Music, Deezer,
TIDAL, Qobuz, Yandex Music...).

  read(name, data)      what services, players and transfer tools export -> [{'name', 'songs', 'text'}], the text in the
                        format of platforms/text.py, so the user sees it in the song field and can change it
  to_csv(name, tracks)  a playlist as a CSV file with the columns of Free Your Music's sample (read 22 Dec 2026)

Read: CSV / TSV, plain text, M3U / M3U8, XSPF, JSPF, the Music app's library or playlist XML, Spotify's data files.
Standard library only; nothing in a file is ever opened, downloaded or run.
"""
import csv
import io
import json
import plistlib
import re
from pathlib import PurePosixPath, PureWindowsPath
from xml.etree import ElementTree
from xml.parsers.expat import ExpatError

from matching import normalize
from platforms import text

UNKNOWN = ('There are no playlists in this file, or it is in a format Dorie Play does not know. '
           'It reads CSV, TXT, M3U, XSPF, JSPF, the Music app’s XML and Spotify’s data files.')
ONLY_IDS = 'This file holds only video ids, no song names. Paste the link of the playlist on YouTube instead.'
# Column names as services and transfer tools write them, also in the languages of the page (the Music app translates its own).
COLUMNS = {   # in the order of preference: beside "Title" a "Track" column holds numbers
    'title': ['title', 'track name', 'track title', 'song', 'song name', 'song title', 'назва', 'название', 'песня', 'пісня',
              'titel', 'naam', 'nombre', 'título', 'titulo', 'canción', 'name', 'track', 'трек', 'nummer'],
    'artist': ['artist', 'artists', 'artist name', 'artist name(s)', 'artist names', 'artist name 1', 'artist(s) name', 'performer',
               'creator', 'виконавець', 'артист', 'исполнитель', 'artiest', 'artista'],
    'isrc': ['isrc', 'isrc code'],
    'length': ['duration', 'length', 'time', 'track duration', 'duration (ms)', 'track duration (ms)', 'duration ms',
               'total time', 'час', 'время', 'длительность', 'тривалість', 'tijd', 'duur', 'duración', 'tiempo'],
    'playlist': ['playlist', 'playlist name', 'плейлист', 'плейліст', 'lista'],
}


def decode(data):
    """Text of a file: with a mark (UTF-8, UTF-16: the Music app's text export), UTF-8, else an old Windows code page."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', 'replace')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:   # several letters above ASCII in a row are Cyrillic, a single one is "Beyoncé"
        return data.decode('cp1251' if re.search(rb'[\xc0-\xff]{3}', data) else 'cp1252', 'replace')


def read(name, data):
    title, content = PureWindowsPath(name).stem or 'Song list', decode(data)
    start = content.lstrip()[:200].casefold()
    try:
        if start.startswith(('{', '[')):
            lists = _json(json.loads(content), title)
        elif start.startswith('<'):
            lists = _apple(data) if '<plist' in content[:1000] else _xspf(data, title)
        elif start.startswith('#extm3u') or name.casefold().endswith(('.m3u', '.m3u8')):
            lists = _m3u(content, title)
        else:
            lists = _table(content) or _plain(name, content, title)
    except (ValueError, ExpatError, ElementTree.ParseError, plistlib.InvalidFileException, csv.Error, RecursionError) as error:
        raise ValueError(str(error) if str(error) == ONLY_IDS else UNKNOWN) from error
    found = []
    for list_name, tracks in lists:
        lines = [line for line in map(text.line, tracks) if line]
        if lines:
            list_name = ' '.join(str(list_name or '').split()) or title
            found.append({'name': list_name, 'songs': len(lines), 'text': '\n'.join([f'# {list_name}', *lines])})
    if not found:
        raise ValueError(UNKNOWN)
    return found


def _track(title, artist='', ms=0, isrc=''):
    return {'title': str(title or ''), 'artists': [str(artist or '')], 'duration_ms': ms, 'isrc': str(isrc or '')}


def _number(value):
    """A length in a data file, 0 when it is missing or not a number."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1e9 else 0


def _dicts(value):
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


def _json(data, title):
    """JSPF ({"playlist": {...}}) or Spotify's data export. Spotify does not document its export, so it is read leniently:
    Playlist1.json playlists[].items[].track {trackName, artistName}, YourLibrary.json tracks[] {artist, track}."""
    data = data if isinstance(data, dict) else {}
    if isinstance(data.get('playlist'), dict):
        playlist = data['playlist']
        return [(playlist.get('title') or title,
                 [_track(one.get('title'), one.get('creator'), _number(one.get('duration'))) for one in _dicts(playlist.get('track'))])]

    def song(one):
        track = one.get('track')
        return _track(one.get('trackName') or (track if isinstance(track, str) else '') or one.get('name'),
                      one.get('artistName') or one.get('artist'))
    lists = [(one.get('name'), [song(item['track']) for item in _dicts(one.get('items')) if isinstance(item.get('track'), dict)])
             for one in _dicts(data.get('playlists'))]
    return [('Liked Songs', [song(one) for one in _dicts(data.get('tracks'))]), *lists]


def _apple(data):
    """The Music app (and iTunes): File → Library → Export Library or Export Playlist → XML."""
    library = plistlib.loads(data)
    library = library if isinstance(library, dict) else {}
    songs = library.get('Tracks') if isinstance(library.get('Tracks'), dict) else {}
    songs = {str(key): one for key, one in songs.items()
             if isinstance(one, dict) and not (one.get('Podcast') or one.get('Movie') or one.get('TV Show') or one.get('Has Video'))}

    def tracks(playlist):
        found = (songs.get(str(item.get('Track ID'))) for item in _dicts(playlist.get('Playlist Items')))
        return [_track(one.get('Name'), one.get('Artist'), _number(one.get('Total Time'))) for one in found if one]
    playlists = _dicts(library.get('Playlists'))
    # "Library" and "Music" hold every song, a folder repeats the playlists inside it
    own = [one for one in playlists if not (one.get('Master') or one.get('Folder') or one.get('Distinguished Kind'))]
    return [(one.get('Name'), tracks(one)) for one in own or playlists]


def _xspf(data, title):
    root = ElementTree.fromstring(data)   # expat itself refuses entity bombs and never loads external entities

    def value(node, name):
        return (node.findtext(f'{{*}}{name}') or '').strip()
    if root.tag.rsplit('}', 1)[-1] != 'playlist':
        raise ValueError(UNKNOWN)
    return [(value(root, 'title') or title,
             [_track(value(one, 'title'), value(one, 'creator'), int(value(one, 'duration')) if value(one, 'duration').isdigit() else 0)
              for one in root.iterfind('.//{*}track')])]


def _m3u(content, title):
    """#EXTINF:215,Artist - Title and the file under it. iTunes writes "Title - Artist": then the file is named by the first half."""
    tracks, info = [], None
    for line in map(str.strip, content.splitlines()):
        if line.upper().startswith('#PLAYLIST:'):
            title = line[10:].strip() or title
        elif line.upper().startswith('#EXTINF:'):
            info = re.match(r'#EXTINF:\s*(-?\d+)?[^,]*,(.*)', line, re.IGNORECASE)
        elif line and not line.startswith('#'):
            path = PureWindowsPath(line) if '\\' in line else PurePosixPath(line)
            # a track number, but not the one in "50 Cent - In Da Club"
            stem = re.sub(r'^(?:\d-)?0\d*[\s._-]+|^\d-\d\d\s+|^\d{1,3}(?:[.)]\s*| - )', '', path.stem)
            if '://' in line:   # a stream: its address can hold a sign-in and must not end up in a search
                stem = ''
            shown = info[2].strip() if info and info[2].strip() else stem
            artist, dash, song = shown.partition(' - ')
            if not dash:
                artist, song = '', shown
            elif normalize(stem) == normalize(artist) != normalize(song):
                artist, song = song, artist
            tracks.append(_track(song, artist, max(0, int(info[1] or 0)) * 1000 if info else 0))
            info = None
    return [(title, tracks)]


def _length(value, header):
    """Milliseconds from "3:45", "1:02:03", seconds or milliseconds."""
    value = value.strip()
    if re.fullmatch(r'(\d+:)?\d{1,3}:\d{2}(\.\d+)?', value):
        seconds = 0
        for part in value.split('.')[0].split(':'):
            seconds = seconds * 60 + int(part)
        return seconds * 1000
    try:
        number = float(value)
    except ValueError:
        return 0
    return _number(number if 'ms' in header or number > 30_000 else number * 1000)


def _table(content):
    """CSV, TSV or a text export with column names in the first line; None when the first line is not that."""
    head = content.splitlines()[0] if content.strip() else ''
    delimiter = max(',;\t', key=head.count)
    rows = csv.reader(io.StringIO(content, newline=''), delimiter=delimiter)
    header = [' '.join(cell.casefold().replace('_', ' ').split()) for cell in next(rows, [])]
    at = {}
    for field, names in COLUMNS.items():
        at[field] = next((header.index(one) for one in names if one in header), None)
    if at['title'] is None:
        if 'video id' in header:   # Google Takeout
            raise ValueError(ONLY_IDS)
        return None
    if at['artist'] is None and len(header) < 2:
        return None   # one word such as "Name" in a plain list

    def cell(row, field):
        return row[at[field]].strip() if at[field] is not None and at[field] < len(row) else ''
    lists = {}
    for row in rows:
        lists.setdefault(cell(row, 'playlist'), []).append(_track(
            cell(row, 'title'), cell(row, 'artist').replace(';', ', '),
            _length(cell(row, 'length'), header[at['length']]) if at['length'] is not None else 0, cell(row, 'isrc')))
    return list(lists.items())


def _plain(name, content, title):
    """One song per line, "Artist - Title". Anything else in here would be a wall of nonsense songs, so it needs a dash."""
    first, *_ = [line.strip() for line in content.splitlines() if line.strip()] or ['']
    try:
        _, tracks = text.read_playlist(content)
    except ValueError:   # a list of links
        return []
    dashes = sum(' - ' in line or ' – ' in line or ' — ' in line for line in text.lines(content))
    if name.casefold().endswith('.csv') or '\0' in content or dashes * 2 < len(tracks):
        return []
    return [(first.lstrip('#').strip() if first.startswith('#') else title, tracks)]


def to_csv(name, tracks):
    """The file's text. Values go in as they are: a title that starts with "=" must reach the importer unchanged."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\r\n')
    writer.writerow(['Playlist', 'Position', 'Title', 'Artists', 'Album', 'Duration', 'ISRC'])
    for number, track in enumerate(tracks, 1):
        seconds = round((track.get('duration_ms') or 0) / 1000)
        writer.writerow([name, number, track['title'], ', '.join(track.get('artists') or []), '',   # plans know no albums
                         f'{seconds // 60}:{seconds % 60:02}' if seconds else '', track.get('isrc') or ''])
    return out.getvalue()
