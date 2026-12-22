"""Navidrome and every other server with the Subsonic API: Airsonic, Gonic, Funkwhale, Nextcloud Music, Ampache...

API facts used here (opensubsonic.netlify.app and the demo server demo.navidrome.org, 22 Dec 2026):
  GET <address>/rest/<method>.view with u, t = md5(password + s), s = salt, v, c, f=json
  the answer is {"subsonic-response": {"status": "ok" | "failed", "error": {"code", "message"}, ...}}
  getPlaylists, getPlaylist, search3, createPlaylist (returns the playlist since 1.14.0), updatePlaylist
Saved: the salt and the md5, not the password. They open this server only, but they do open it: file mode 0600.
"""
import hashlib
import secrets

from matching import gather, queries

from .ownserver import OwnServer, Refused


class Subsonic(OwnServer):
    NAME, LABEL = 'subsonic', 'Navidrome'
    PLAYLIST = r'(?:playlist[:/]|playlist\.view\?id=)([\w-]+)'   # Navidrome's page: /app/#/playlist/<id>/show

    def sign_in(self, address, user, password):
        salt = secrets.token_hex(8)
        data = {'salt': salt, 'token': hashlib.md5((password + salt).encode()).hexdigest()}   # the API's own rule
        answer = self.call('ping', saved={'address': address, 'user': user, **data})
        return {**data, 'type': str(answer.get('type') or '')}

    def call(self, method, saved=None, **params):
        saved = saved or self.signed()
        answer = self.data(self.send('GET', f"{saved['address']}/rest/{method}.view", params={
            'u': saved['user'], 't': saved['token'], 's': saved['salt'], 'v': '1.13.0', 'c': 'DoriePlay', 'f': 'json', **params}))
        answer = answer.get('subsonic-response')
        if not isinstance(answer, dict):
            raise RuntimeError('There is something at this address, but it does not answer like a Navidrome or Subsonic server.')
        if answer.get('status') == 'ok':
            return answer
        error = answer.get('error') if isinstance(answer.get('error'), dict) else {}
        if error.get('code') == 40:
            raise PermissionError('Wrong user name or password.')
        if error.get('code') in (41, 42):
            raise PermissionError('This server does not accept this kind of sign-in for this user (Subsonic token).')
        raise Refused(f"Your server says: {str(error.get('message') or 'error')[:200]}")

    def my_playlists(self):
        found = (self.call('getPlaylists').get('playlists') or {}).get('playlist') or []
        return [{'name': str(one.get('name') or ''), 'songs': one.get('songCount') or 0, 'link': f"subsonic:playlist:{one['id']}"}
                for one in found if one.get('id')]

    def playlist_url(self, playlist_id):
        saved = self.signed()
        return f"{saved['address']}/app/#/playlist/{playlist_id}/show" if saved.get('type') == 'navidrome' else saved['address']

    @staticmethod
    def song(item):
        """Title, artists, seconds, ISRC; `artists` and `isrc` lists are OpenSubsonic's additions."""
        isrc = item.get('isrc')
        isrc = isrc[0] if isinstance(isrc, list) and isrc else isrc
        artists = [one['name'] for one in item.get('artists') or [] if isinstance(one, dict) and one.get('name')]
        return (str(item.get('title') or ''), artists or [str(item['artist'])] if item.get('artist') or artists else [],
                int(item.get('duration') or 0), isrc if isinstance(isrc, str) and isrc else None)

    def entries(self, playlist_id):
        playlist = self.call('getPlaylist', id=playlist_id).get('playlist') or {}
        return playlist, [one for one in playlist.get('entry') or [] if one.get('id')]

    def playlist_ids(self, playlist_id):
        return [str(one['id']) for one in self.entries(playlist_id)[1]]

    def read_playlist(self, url):
        playlist, entries = self.entries(self.playlist_id(url))
        tracks = []
        for item in entries:
            title, artists, seconds, isrc = self.song(item)
            if title:
                tracks.append({'title': title, 'artists': artists, 'duration_ms': seconds * 1000, 'source_id': str(item['id']),
                               **({'isrc': isrc} if isrc else {})})
        return str(playlist.get('name') or 'Playlist'), tracks

    def search(self, track):
        def fetch(text):
            found = self.call('search3', query=text, songCount=20, albumCount=0, artistCount=0).get('searchResult3') or {}
            candidates = []
            for item in found.get('song') or []:
                title, artists, seconds, isrc = self.song(item)
                candidates.append({'id': str(item['id']), 'title': title, 'artist': ', '.join(artists), 'seconds': seconds,
                                   'topic': False, 'url': '', 'isrc': isrc})
            return candidates
        return gather(track, queries(track), fetch)

    def create_playlist(self, name):
        before = {one['link'] for one in self.my_playlists()}
        made = self.call('createPlaylist', name=name or 'Playlist').get('playlist')
        if made and made.get('id'):
            return str(made['id'])
        # Before 1.14.0 the answer is empty. Only a single new one is taken: songs must never go into another playlist.
        new = [one['link'] for one in self.my_playlists() if one['link'] not in before]
        if len(new) != 1:
            raise RuntimeError('Your server did not say which playlist it created. Look for it there.')
        return self.playlist_id(new[0])

    def add(self, playlist_id, ids):
        self.call('updatePlaylist', playlistId=playlist_id, songIdToAdd=ids)


server = Subsonic()
