"""A pasted list of songs as the source: one song per line, "Artist - Title", optionally numbered
("12. ...") and with the length ("3:45") and the recording's code ("[GBUM71029604]", its ISRC) at the end; a first
line "# Name" names the playlist. songfile.py writes such lines for a playlist file. For playlists a service will not let us read,
e.g. Spotify without the user's own key. Source side only: it is never a target, so it is not in
PLATFORMS; platforms.detect() returns it for text that is not a link."""
import hashlib
import re

from matching import normalize, parse_video

NAME, LABEL = 'text', 'Song list'
NUMBER = re.compile(r'^\d{1,4}[.)]\s+')
LENGTH = re.compile(r'\s*[(\[]?\b(\d{1,2}):([0-5]\d)[)\]]?$')
ISRC = re.compile(r'\s*\[([A-Z]{2}[A-Z0-9]{3}\d{7})\]$')
LINK = re.compile(r'://|^spotify:|^(www\.|open\.)', re.IGNORECASE)


def owns(text):
    """One line counts as a song only when it cannot be a link (links contain "/")."""
    return bool(text.strip()) and '/' not in text


def lines(text):
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]


def line(track):
    """A song as one line that read_playlist reads back; '' without a title."""
    title = ' '.join((track.get('title') or '').replace('://', ' ').split())
    # the first " - " divides the artist from the title, so the artist's own dash loses its spaces
    artist = re.sub(r'\s+[-–—]+\s+', '-', ' '.join(', '.join(a for a in track.get('artists') or [] if a).replace('://', ' ').split()))
    if not title:
        return ''
    seconds, isrc = round((track.get('duration_ms') or 0) / 1000), (track.get('isrc') or '').upper().replace('-', '')
    return ((f'{artist} - {title}' if artist else title).lstrip('# ')
            + (f' {seconds // 60}:{seconds % 60:02}' if 0 < seconds < 6000 else '')
            + (f' [{isrc}]' if ISRC.fullmatch(f'[{isrc}]') else ''))


def read_playlist(text):
    tracks = []
    for number, line in enumerate(lines(text), 1):
        if LINK.search(line):
            # Cmd+C on songs in the Spotify app gives links; turning them into names needs the service's key.
            raise ValueError(f'Line {number} is a link. Paste song names ("Artist - Title"), one per line.')
        line = NUMBER.sub('', line)
        isrc = ISRC.search(line)
        if isrc:
            line = line[:isrc.start()]
        length = LENGTH.search(line)
        if length and re.search(r'[-–—]$', line[:length.start()].rstrip()):   # "JAY-Z - 4:44" is a title
            length = None
        if length:
            line = line[:length.start()]
        artists, title = parse_video(line, '')
        tracks.append({'title': title, 'artists': [a for a in artists if a],
                       'duration_ms': (int(length[1]) * 60 + int(length[2])) * 1000 if length else 0,
                       'source_id': 'line-' + hashlib.sha1(normalize(line).encode()).hexdigest()[:12],
                       'source_title': line, **({'isrc': isrc[1]} if isrc else {})})
    first = text.strip().splitlines()[0].strip() if text.strip() else ''
    return (first.lstrip('#').strip() if first.startswith('#') else '') or 'Song list', tracks


def playlist_key(text):
    """The same list pasted again (other spacing, empty lines) resumes the same plan."""
    return '\n'.join(lines(text))
