"""Each platform module provides:
  NAME, LABEL, owns(url), item_url(id), playlist_url(id)
  read_playlist(url) -> (name, tracks)            source side
  search(track) -> candidates                      target side (see matching.py for shapes)
  create_playlist(name) -> id
  playlist_counts(id) -> {item_id: count}
  add_items(id, [(item_id, label), ...]) -> [(label, reason)] for items the platform refused
  playlist_key(url) -> stable id of a playlist link (resume works when the link is copied again)
  item_id(text)     optional: id from an item link pasted into "match_id"
  MAX_PLAYLIST_TRACKS  optional: playlist size limit, checked before a playlist is created
  my_playlists()    optional: [{'name', 'songs', 'link'}] to choose from on the page, where playlists have no web link
  account()         optional: song ids are valid only for this server and user; a plan remembers it
  KEEP_ANSWERS      optional, False: search answers are never saved (dorieplay.cached_search)
Adding a platform = adding a module here and to PLATFORMS. Source-only modules (text, deezer) are not in
PLATFORMS: they only need NAME, LABEL, owns, read_playlist and playlist_key, and detect() knows them.
subsonic and jellyfin are objects, not modules: they share ownserver.OwnServer.
Services that let no program in go through a file instead: songfile.py. TIDAL's API could do both directions, but its
developer guidelines (III, read 22 Dec 2026) forbid "enabling the transfer of data to another service" without written approval.
"""
from . import audius, deezer, files, soundcloud, spotify, text, youtube
from .jellyfin import server as jellyfin
from .subsonic import server as subsonic

PLATFORMS = {module.NAME: module for module in (spotify, youtube, soundcloud, audius, subsonic, jellyfin, files)}


def get(name):
    if name not in PLATFORMS:
        raise ValueError(f'Unknown platform {name!r}. Available: {", ".join(PLATFORMS)}.')
    return PLATFORMS[name]


def detect(url):
    if '\n' in url.strip():   # several lines: a pasted list of songs (platforms/text.py), whatever line 1 is
        return text
    for module in (*PLATFORMS.values(), deezer, text):
        if module.owns(url):
            return module
    raise ValueError('Cannot tell the service from this link. Use a playlist link from Spotify, YouTube, SoundCloud, Audius, '
                     'Deezer or your own connected server, or a list of songs.')
