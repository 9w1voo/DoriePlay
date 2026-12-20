"""The user's own music files as a target: a playlist from a service is matched with the songs in the music
folders (library.py) and becomes a playlist of the built-in player. Nothing is downloaded: a song that is not
among the files stays "not found". Never a source, so it owns no links."""
import library

NAME, LABEL = 'files', 'My files'
NEEDS_KEY = False


def owns(url):
    return False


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
