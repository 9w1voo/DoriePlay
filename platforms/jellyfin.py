"""Jellyfin, the user's own media server.

API facts used here (api.jellyfin.org, the stable OpenAPI file, and the demo server demo.jellyfin.org, 22 Dec 2026):
  POST /Users/AuthenticateByName {"Username", "Pw"} -> {"AccessToken", "User": {"Id"}}
  header Authorization: MediaBrowser Client="...", Device="...", DeviceId="...", Version="...", Token="..."
  GET  /Items?UserId=&IncludeItemTypes=Audio&Recursive=true&SearchTerm=   (looks in song titles only)
  GET  /Playlists/{id}/Items, POST /Playlists {"Name", "Ids", "UserId", "MediaType"} -> {"Id"}, POST /Playlists/{id}/Items?ids=
  lengths are in ticks of 100 ns
"""
import secrets

import version
from matching import core_title, gather

from .ownserver import OwnServer, Refused

PAGE = 500


class Jellyfin(OwnServer):
    NAME, LABEL = 'jellyfin', 'Jellyfin'
    PLAYLIST = r'(?:playlist:|[?&]id=)([0-9a-fA-F-]{32,36})'   # Jellyfin's page: /web/#/details?id=<id>&serverId=...

    def sign_in(self, address, user, password):
        device = secrets.token_hex(8)   # a new "device" in the server's list, which the user can remove there
        answer = self.data(self.send('POST', f'{address}/Users/AuthenticateByName', json={'Username': user, 'Pw': password},
                                     headers=self.headers(device)))
        token, user_id = answer.get('AccessToken'), (answer.get('User') or {}).get('Id')
        if not (isinstance(token, str) and token and isinstance(user_id, str) and user_id):
            raise PermissionError('Jellyfin did not finish the sign-in.')
        return {'device': device, 'token': token, 'user_id': user_id}

    @staticmethod
    def headers(device, token=''):
        return {'Authorization': f'MediaBrowser Client="Dorie Play", Device="Dorie Play", DeviceId="{device}", '
                                 f'Version="{version.VERSION}"' + (f', Token="{token}"' if token else '')}

    def call(self, method, path, **options):
        saved = self.signed()
        return self.send(method, saved['address'] + path, headers=self.headers(saved['device'], saved['token']), **options)

    def disconnect(self):
        """Also ends the session on the server; False when the server could not be asked."""
        try:
            self.call('POST', '/Sessions/Logout')
            ended = True
        except Exception:
            ended = False
        super().disconnect()
        return ended

    def items(self, path, **params):
        """All pages of a list."""
        found, user = [], self.signed()['user_id']
        while True:
            page = self.data(self.call('GET', path, params={'UserId': user, 'StartIndex': len(found), 'Limit': PAGE, **params}))
            new = [one for one in page.get('Items') or [] if isinstance(one, dict) and one.get('Id')]
            found += new
            if not new or len(found) >= (page.get('TotalRecordCount') or 0) or 'Limit' in params:
                return found

    def my_playlists(self):
        return [{'name': str(one.get('Name') or ''), 'songs': one.get('ChildCount') or 0, 'link': f"jellyfin:playlist:{one['Id']}"}
                for one in self.items('/Items', IncludeItemTypes='Playlist', Recursive='true', Fields='ChildCount')
                if one.get('MediaType') in ('Audio', 'Unknown', None)]

    def playlist_url(self, playlist_id):
        return f"{self.signed()['address']}/web/#/details?id={playlist_id}"

    def songs(self, playlist_id):
        return [one for one in self.items(f'/Playlists/{playlist_id}/Items') if one.get('Type') == 'Audio']

    def playlist_ids(self, playlist_id):
        return [one['Id'] for one in self.songs(playlist_id)]

    @staticmethod
    def song(item):
        artists = [str(one) for one in item.get('Artists') or [] if one] or [str(item['AlbumArtist'])] * bool(item.get('AlbumArtist'))
        return str(item.get('Name') or ''), artists, (item.get('RunTimeTicks') or 0) / 10_000_000

    def read_playlist(self, url):
        playlist_id = self.playlist_id(url)
        name = next((one.get('Name') for one in self.items('/Items', Ids=playlist_id)), None)
        tracks = []
        for item in self.songs(playlist_id):
            title, artists, seconds = self.song(item)
            if title:
                tracks.append({'title': title, 'artists': artists, 'duration_ms': round(seconds * 1000), 'source_id': item['Id']})
        return str(name or 'Playlist'), tracks

    def search(self, track):
        def fetch(text):
            candidates = []
            for item in self.items('/Items', IncludeItemTypes='Audio', Recursive='true', SearchTerm=text, Limit=50):
                title, artists, seconds = self.song(item)
                candidates.append({'id': item['Id'], 'title': title, 'artist': ', '.join(artists), 'seconds': round(seconds),
                                   'topic': False, 'url': ''})
            return candidates
        # titles only: with the artist in the text Jellyfin finds nothing
        return gather(track, list(dict.fromkeys([core_title(track['title'], trailing_feat=True), track['title']])), fetch)

    def create_playlist(self, name):
        made = self.data(self.call('POST', '/Playlists', json={'Name': name or 'Playlist', 'Ids': [], 'MediaType': 'Audio',
                                                               'UserId': self.signed()['user_id'], 'IsPublic': False}))
        if not made.get('Id'):
            raise RuntimeError('Your Jellyfin server did not create the playlist.')
        return made['Id']

    def add(self, playlist_id, ids):
        if any(',' in one for one in ids):   # typed by hand into the plan: it would add two songs
            raise Refused('This is not one song id.')
        self.call('POST', f'/Playlists/{playlist_id}/Items', params={'ids': ','.join(ids), 'userId': self.signed()['user_id']})


server = Jellyfin()
