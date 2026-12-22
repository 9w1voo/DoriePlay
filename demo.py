"""Invented playlist and fake services for `python server.py --demo`.

Nothing here talks to the network: the web interface can be tried without keys, and tests use it too.
The songs and artists are made up; each one shows a different situation of the review screen.
"""
import struct
import time
import wave
import zlib

from platforms import audius, files, jellyfin, soundcloud, spotify, subsonic, youtube

PLAYLIST = 'Демо: вечірній мікс'
# title, artists, seconds, what the search finds
SONGS = [
    ('Нічне місто', ['Оля Верес'], 214, 'exact'),
    ('Paper Lanterns', ['The Harbour Lights'], 197, 'exact'),
    ('Тепла зима (feat. Марко Лис)', ['Данило Рай', 'Марко Лис'], 231, 'exact'),
    ('Glass Garden - 2019 Remaster', ['Mira Solen'], 262, 'remaster'),
    ('Перший сніг', ['Гурт «Вітряки»'], 188, 'two_cuts'),
    ('Slow Orbit', ['Kite Theory', 'June Abara', 'Lo Marek'], 305, 'lead_only'),
    ('Кава і дощ', ['Соломія Грай'], 176, 'live_only'),
    ('Half Past Never', ['The Harbour Lights'], 243, 'two_cuts'),
    ('Маяк', ['Оля Верес'], 201, 'exact'),
    ('Tin Roof Radio', ['Old Station Band'], 219, 'cover_only'),
    ('Сьома ранку', ['Данило Рай'], 164, 'missing'),
    ('Copper Wires', ['Mira Solen'], 228, 'exact'),
]
KINDS = {title: kind for title, _, _, kind in SONGS}


class Fake:
    """Stands in for one service: reads the demo playlist, 'finds' songs, keeps playlists in memory."""

    def __init__(self, real, delay=0.25):
        self.NAME, self.LABEL, self.owns = real.NAME, real.LABEL, real.owns
        self.NEEDS_KEY = getattr(real, 'NEEDS_KEY', True)
        self.OWN_SERVER = getattr(real, 'OWN_SERVER', False)
        self.KEEP_ANSWERS = getattr(real, 'KEEP_ANSWERS', True)
        self.delay, self.playlists = delay, {}

    def playlist_key(self, url):
        return url.strip()

    def item_url(self, item_id):
        return ''

    def playlist_url(self, playlist_id):
        return ''

    def read_playlist(self, url):
        time.sleep(self.delay)
        return PLAYLIST, [{'title': title, 'artists': artists, 'duration_ms': seconds * 1000,
                           'source_id': f'demo-source-{number}'}
                          for number, (title, artists, seconds, _) in enumerate(SONGS)]

    def search(self, track):
        time.sleep(self.delay)
        title, artists, seconds = track['title'], track['artists'], track['duration_ms'] // 1000
        lead, plain = (artists or ['Unknown'])[0], title.split(' (feat')[0].split(' - ')[0]   # a pasted line may have no artist

        def hit(suffix, name, artist, length, topic=False):
            return {'id': f"demo-{self.NAME}-{track['source_id'][12:]}-{suffix}", 'title': name,
                    'artist': artist, 'seconds': length, 'topic': topic, 'url': ''}

        return {
            'exact': [hit('a', plain, lead, seconds), hit('b', f'{plain} (Live)', lead, seconds + 41),
                      hit('c', f'{plain} (Karaoke)', 'Sing Along Studio', seconds)],
            'remaster': [hit('a', f'{plain} (Remastered 2019)', lead, seconds),
                         hit('b', f'{plain} (Acoustic)', lead, seconds - 20)],
            'two_cuts': [hit('a', plain, f'{lead} - Topic', seconds, topic=True),
                         hit('b', f'{lead} - {plain} (Official Video)', lead, seconds + 9),
                         hit('c', f'{plain} (Sped Up)', 'nightdrive edits', seconds - 30)],
            'lead_only': [hit('a', f'{lead} - {plain} (Official Audio)', lead, seconds),
                          hit('b', f'{plain} (Remix)', 'DJ Parallel', seconds + 15)],
            'live_only': [hit('a', f'{plain} (Live)', lead, seconds + 25),
                          hit('b', f'{plain} — огляд альбому', 'Музичний канал', 600)],
            'cover_only': [hit('a', f'{plain} (Cover)', 'Evening Covers', seconds + 2),
                           hit('b', plain, 'Tin Roof Tribute', seconds + 4)],
            'missing': [],
        }[KINDS.get(title, 'exact')]

    def create_playlist(self, name):
        playlist_id = f'demo-playlist-{len(self.playlists) + 1}'
        self.playlists[playlist_id] = []
        return playlist_id

    def playlist_counts(self, playlist_id):
        counts = {}
        for item in self.playlists.get(playlist_id, []):
            counts[item] = counts.get(item, 0) + 1
        return counts

    def unavailable(self, ids):   # every demo video "exists"
        time.sleep(self.delay)
        return set()

    def add_items(self, playlist_id, items):
        for item, label in items:
            time.sleep(self.delay / 2)
            self.playlists.setdefault(playlist_id, []).append(item)
            print('Added:', label)
        return []


def platforms_for_demo(delay=0.25):
    """{name: fake} for every real service, in the order of the page: the demo must never reach a real one."""
    return {real.NAME: Fake(real, delay) for real in (spotify, youtube, soundcloud, audius, subsonic, jellyfin)}


# --- The player: invented music files, so the demo has something to play ------------------------------

ALBUMS = {'Оля Верес': ('Нічні вікна', (0x7F77DD, 0xF0997B)), 'The Harbour Lights': ('Half Past', (0xED93B1, 0x3C3489)),
          'Mira Solen': ('Glass Garden', (0xF0997B, 0x1B1530))}
NOTES = (0, 3, 7, 10, 12, 10, 7, 3)   # a minor seventh chord, up and down
RATE = 11025
WORDS = {'Paper Lanterns': ['Paper lanterns on the pier', 'one for every quiet year', '', 'Hold the string and let it go',
                            'watch the harbour lights below', '', 'Paper lanterns, paper moon', 'we are coming home soon'],
         'Нічне місто': ['Нічне місто вмикає вікна', 'хтось не спить і варить чай', '', 'Я рахую жовті вогні',
                         'аж поки не скінчиться край']}


def _tune(number):
    """Eight seconds of a small 8-bit melody with a bass under it; every song gets its own key and speed."""
    step, out = RATE // (5 + number % 3), bytearray()
    for place in range(8 * RATE // step):
        note = 196 * 2 ** ((number * 5 % 12 + NOTES[(place * (1 + number % 3)) % 8]) / 12)
        low = 98 * 2 ** ((number * 5 % 12 + (0, 0, 5, 7)[place // 8 % 4]) / 12)
        for i in range(step):
            fade = 1 - i / step
            out.append(int(128 + (24 if i * note * 2 // RATE % 2 else -24) * fade + (18 if i * low * 2 // RATE % 2 else -18)))
    return bytes(out)


def _cover(colours):
    """A 12 x 12 pixel picture as a PNG file, each pixel 20 times larger."""
    rows = [[colours[(x // 2 + y // 3 + x * y // 9) % 2] for x in range(12)] for y in range(12)]
    data = b''.join(b'\0' + b''.join(colour.to_bytes(3, 'big') * 20 for colour in row) for row in rows for _ in range(20))

    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 240, 240, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(data)) + chunk(b'IEND', b''))


def make_history(music):
    """Invented listening, so that Home is not empty: some artists and albums more often than others."""
    for number, (key, song) in enumerate(sorted(music.tracks.items(), key=lambda one: one[1]['title'])):
        source = f"album/{song['album']}\n{song['artist']}" if number % 3 == 0 and song['album'] else f"artist/{song['artist']}"
        for _ in range(1 + number * 5 % 7):
            music.played(key, source)


def make_music(folder):
    """WAV files with tags for most of the demo playlist; the rest are the songs that are "not in your files"."""
    for number, (title, artists, seconds, kind) in enumerate(SONGS):
        if kind in ('cover_only', 'missing', 'lead_only'):
            continue
        artist = artists[0]
        album, colours = ALBUMS.get(artist, ('', None))
        place = folder / (album or 'Singles')
        place.mkdir(parents=True, exist_ok=True)
        if colours:
            (place / 'cover.png').write_bytes(_cover(colours))
        name = f'{title} (Live)' if kind == 'live_only' else title
        path, tune = place / f'{artist} - {name}.wav', _tune(number)
        with wave.open(str(path), 'wb') as file:
            file.setparams((1, 1, RATE, 0, 'NONE', ''))
            size = seconds * RATE // 2 * 2   # an odd length would need a filler byte before the tags
            file.writeframes((tune * (size // len(tune) + 1))[:size])
        tags = b''.join(key + struct.pack('<I', len(data)) + data + b'\0' * (len(data) % 2) for key, data in (
            (b'INAM', name.encode() + b'\0'), (b'IART', artist.encode() + b'\0'), (b'IPRD', album.encode() + b'\0')))
        with open(path, 'r+b') as file:   # wave writes no tags: a LIST block at the end, and the new length at byte 4
            file.seek(0, 2)
            file.write(b'LIST' + struct.pack('<I', len(tags) + 4) + b'INFO' + tags)
            length = file.tell()
            file.seek(4)
            file.write(struct.pack('<I', length - 8))
        if title in WORDS:
            path.with_suffix('.lrc').write_text('\n'.join(
                f'[{at // 60:02}:{at % 60:02}.00]{line}' for at, line in zip(range(4, 999, 5), WORDS[title])), encoding='utf-8')
