"""The user's own music files. As a target a playlist from a service is matched with the songs in the music
folders (library.py) and becomes a playlist of the built-in player; nothing is downloaded: a song that is not
among the files stays "not found". As a source a playlist of the player goes to a service: such a playlist has
no web link, the page picks it from my_playlists() and names it files:playlist:<id>."""
import library

NAME, LABEL = 'files', 'My files'
NEEDS_KEY = False
KEEP_ANSWERS = False   # the files are searched here and change every day
LINK = 'files:playlist:'


def owns(url):
    return url.strip().startswith(LINK)


def my_playlists():
    """[{'name', 'songs', 'link'}] for the page's list to choose from."""
    return [{'name': one['name'], 'songs': len(one['ids']), 'link': LINK + one['id']}
            for one in library.get().playlists if one['ids']]


def playlist_key(url):
    return url.strip()


def read_playlist(url):
    songs, playlist = library.get(), library.get().playlist(url.strip()[len(LINK):])
    if not playlist:
        raise ValueError('There is no such playlist in Music any more.')
    found = [(key, songs.tracks[key]) for key in playlist['ids'] if key in songs.tracks]
    return playlist['name'], [{'title': song['title'], 'artists': [song['artist']] if song['artist'] else [],
                               'duration_ms': round(song['seconds'] * 1000), 'source_id': key,
                               **({'isrc': song['isrc']} if song['isrc'] else {})} for key, song in found]


def item_url(item_id):
    return ''


def playlist_url(playlist_id):
    return f'#/music/list/{playlist_id}'   # a place in our own page


def search(track):
    if not library.get().tracks:
        raise ValueError('There are no songs in your music yet. Open Music and add a folder with your files first.')
    return library.get().search(track)


def create_playlist(name):
    return library.get().create(name or 'Playlist')['id']


def _ids(playlist_id):
    playlist = library.get().playlist(playlist_id)
    if not playlist:
        raise ValueError('This playlist was deleted from Music. Paste the playlist link again to make a new one.')
    return playlist['ids']


def playlist_counts(playlist_id):
    ids = _ids(playlist_id)
    return {key: ids.count(key) for key in set(ids)}


def add_items(playlist_id, items):
    skipped = []
    for item, label in items:
        try:
            library.get().edit(playlist_id, add=[item])
            print('Added:', label)
        except ValueError as error:   # the file was moved or deleted after the search
            skipped.append((label, str(error)))
    return skipped
