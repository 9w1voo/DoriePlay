"""Audius through its open API. Reading public playlists and searching need no key and no sign-in; making a playlist needs
the user's own free API key and a sign-in (OAuth 2.0 with PKCE, no secret).

API facts used here (api.audius.co/v1 OpenAPI file and docs.audius.co "Log in with Audius", 22 Dec 2026):
  GET /resolve?url=<audius.co link>      302 to the playlist; GET /playlists/{id}/tracks; GET /tracks/search?query=
  GET /oauth/authorize, POST /oauth/token (JSON), POST /oauth/revoke; client_id = the API key; scope "write"
  POST /playlists?user_id=, PUT /playlists/{id}?user_id=   the PUT replaces the whole list of songs
Audius's API terms (section 2) allow keeping its data only for the session: no search cache, and a plan loses the song details
after a clean transfer (dorieplay.SESSION_ONLY). NOT TRIED yet with a real key: sign-in and everything that writes.
"""
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlencode, urljoin, urlparse

import paths
from matching import gather, parse_video, queries

from . import signin

NAME, LABEL = 'audius', 'Audius'
API = 'https://api.audius.co/v1'
SITE = 'https://audius.co'
ROOT = paths.data_folder()
CLIENT_FILE = ROOT / 'audius-client.json'
TOKEN_FILE = ROOT / '.audius-token.json'
DEFAULT_REDIRECT = 'http://127.0.0.1:8894/callback'
PLAYLIST = re.compile(r'(?:https?://)?(?:www\.)?audius\.co(/[^/?#]+/(?:playlist|album)/[^/?#]+)', re.IGNORECASE)
_client = None    # the page resets it when a new key is saved; here it is the saved sign-in
_made = set()     # playlists created in this run: the API may not show them for some seconds
_counted = {}     # playlist id -> the songs playlist_counts() saw, on which the list of missing songs is based


def owns(url):
    return bool(re.match(r'(https?://)?(www\.)?audius\.co/|audius:playlist:', url.strip(), re.IGNORECASE))


def playlist_key(url):
    match = PLAYLIST.search(url)
    return match[1].casefold() if match else url.strip()


def item_url(track_id):
    return ''


def client_id():
    try:
        return json.loads(CLIENT_FILE.read_text(encoding='utf-8')).get('client_id') or None
    except (OSError, ValueError, AttributeError):
        return None


# --- Calls ----------------------------------------------------------------------------------------

def _request(method, path, token=None, **options):
    import requests
    for attempt in range(5):
        answer = requests.request(method, path if path.startswith('https://') else API + path, timeout=60, allow_redirects=False,
                                  headers={'Authorization': f'Bearer {token}'} if token else {}, **options)
        if answer.status_code == 429 or answer.status_code == 503:
            time.sleep(min(30, 2 ** (attempt + 1)))
            continue
        return answer
    raise RuntimeError('Audius is busy right now. Try again in a few minutes; the search continues where it stopped.')


def _data(answer, what):
    try:
        body = answer.json()
    except ValueError:
        body = None
    if not answer.ok or not isinstance(body, dict):
        raise RuntimeError(f'Audius could not {what} ({answer.status_code}).')
    return body


def _get(path, what, token=None, **params):
    return _data(_request('GET', path, token, params={'app_name': 'DoriePlay', **params}), what).get('data')


def _authorized(method, path, what, body=None):
    """A call in the user's name; an expired sign-in is renewed once."""
    for force in (False, True):
        saved = _sign_in(force)
        answer = _request(method, path, saved['access_token'], json=body, params={'user_id': saved['user_id']})
        if answer.status_code != 401:
            break
    return _data(answer, what)


# --- Sign-in --------------------------------------------------------------------------------------

def _token(fields):
    answer = _request('POST', '/oauth/token', json=fields)
    try:
        body = answer.json()
    except ValueError:
        body = None
    if not answer.ok or not isinstance(body, dict) or not isinstance(body.get('access_token'), str):
        reason = body.get('error_description') or body.get('error') if isinstance(body, dict) else ''
        raise PermissionError(f'Audius sign-in failed: {str(reason or answer.status_code)[:200]}')
    return body


def _save(body, key, user_id=None):
    global _client
    me = user_id or (_get('/me', 'tell whose account this is', body['access_token']) or {}).get('id')
    if not me:
        raise PermissionError('Audius sign-in failed: no account came back.')
    data = {'client_id': key, 'access_token': body['access_token'], 'refresh_token': body.get('refresh_token'), 'user_id': me}
    TOKEN_FILE.touch(mode=0o600, exist_ok=True)
    TOKEN_FILE.chmod(0o600)
    TOKEN_FILE.write_text(json.dumps(data), encoding='utf-8')
    _client = data
    return data


def _sign_in(force=False):
    """{'access_token', 'user_id', ...}: the saved sign-in, a renewed one (force) or a new one in the browser."""
    global _client
    key = client_id()
    if not key:
        raise PermissionError('To make playlists on Audius add your free API key first: Services → Audius → Set up.')
    if _client is None:
        try:
            _client = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _client = None
    if isinstance(_client, dict) and _client.get('client_id') == key and _client.get('access_token'):
        if not force:
            return _client
        if _client.get('refresh_token'):
            try:
                return _save({'refresh_token': _client['refresh_token'], **_token(
                    {'grant_type': 'refresh_token', 'refresh_token': _client['refresh_token'], 'client_id': key})}, key, _client.get('user_id'))
            except PermissionError:
                pass   # too old: sign in again
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    # "query": the default puts the code behind "#", which a browser never sends to our local address
    url = f'{API}/oauth/authorize?' + urlencode({
        'response_type': 'code', 'scope': 'write', 'api_key': key, 'redirect_uri': DEFAULT_REDIRECT, 'state': state,
        'code_challenge': challenge, 'code_challenge_method': 'S256', 'response_mode': 'query', 'display': 'fullScreen'})
    code = signin.wait_for_code(LABEL, url, DEFAULT_REDIRECT, state, announce=False)
    saved = _save(_token({'grant_type': 'authorization_code', 'code': code, 'code_verifier': verifier, 'client_id': key,
                          'redirect_uri': DEFAULT_REDIRECT}), key)
    print('Signed in to Audius.')
    return saved


# --- Source ---------------------------------------------------------------------------------------

def _playlist(url):
    url = url.strip()
    if url.startswith('audius:playlist:'):
        found = _get('/playlists/' + url.rsplit(':', 1)[-1], 'open this playlist')
    else:
        match = PLAYLIST.search(url)
        if not match:
            raise ValueError('This Audius link is not a playlist or an album. Open the playlist on audius.co and copy its link.')
        answer = _request('GET', '/resolve', params={'url': SITE + match[1], 'app_name': 'DoriePlay'})
        place = urljoin(API + '/', answer.headers.get('Location') or '')
        if answer.status_code == 404 or not place.startswith(API + '/playlists/'):
            raise ValueError('Audius playlist not found, or it is private.')
        found = _get(place, 'open this playlist')
    found = found[0] if isinstance(found, list) and found else found
    if not isinstance(found, dict) or not found.get('id'):
        raise ValueError('Audius playlist not found, or it is private.')
    return found


def _uploader(item):
    return str((item.get('user') or {}).get('name') or '')


def read_playlist(url):
    playlist = _playlist(url)
    found = {str(item['id']): item for item in _get(f"/playlists/{playlist['id']}/tracks", 'read this playlist') or [] if item.get('id')}
    # That answer leaves out unlisted songs and songs for followers only (7 of 331 in a real playlist); asked for by id they come.
    order = [str(one.get('track_id')) for one in playlist.get('playlist_contents') or []] or list(found)
    hidden = [one for one in dict.fromkeys(order) if one not in found]
    for start in range(0, len(hidden), 50):
        found.update((str(item['id']), item) for item in _get('/tracks', 'read this playlist', id=hidden[start:start + 50]) or [] if item.get('id'))
    tracks, gone = [], 0
    for item in map(found.get, order):
        if not item or not item.get('title') or item.get('is_delete'):
            gone += 1
            continue
        artists, title = parse_video(item['title'], _uploader(item))
        tracks.append({'title': title, 'artists': artists, 'duration_ms': int(item.get('duration') or 0) * 1000,
                       'source_id': str(item['id']), 'source_title': item['title'],
                       **({'isrc': item['isrc']} if item.get('isrc') else {})})
    if gone:
        print(f'Songs that Audius no longer has: {gone}.')
    return playlist.get('playlist_name') or 'Audius playlist', tracks


# --- Target ---------------------------------------------------------------------------------------

def search(track):
    def fetch(text):
        return [{'id': str(item['id']), 'title': item.get('title') or '', 'artist': _uploader(item),
                 'seconds': int(item.get('duration') or 0), 'topic': False,
                 'url': SITE + item['permalink'] if str(item.get('permalink') or '').startswith('/') else '', 'isrc': item.get('isrc')}
                for item in _get('/tracks/search', 'search', query=text, limit=10) or [] if item.get('id')]
    return gather(track, queries(track), fetch)


def create_playlist(name):
    made = _authorized('POST', '/playlists', 'create the playlist', {
        'playlist_name': name or 'Playlist', 'description': 'Transferred with Dorie Play', 'is_private': True, 'playlist_contents': []})
    playlist_id = made.get('playlist_id') or (made.get('data') or {}).get('playlist_id')
    if not playlist_id:
        raise RuntimeError('Audius did not say which playlist it created. Look for it in your Audius account.')
    _made.add(str(playlist_id))
    return str(playlist_id)


def _contents(playlist_id):
    """The songs in the playlist as Audius stores them, or None when that is not sure: an update writes over the whole list,
    so an answer without the songs must never pass for an empty playlist."""
    found = _authorized('GET', f'/playlists/{playlist_id}', 'open the playlist').get('data')
    found = found[0] if isinstance(found, list) and found else found
    contents = found.get('playlist_contents') if isinstance(found, dict) else None
    return contents if isinstance(contents, list) and (contents or found.get('track_count') == 0) else None


def playlist_url(playlist_id):
    try:
        found = _authorized('GET', f'/playlists/{playlist_id}', 'open the playlist').get('data')
        found = found[0] if isinstance(found, list) else found
        return SITE + found['permalink']
    except Exception:   # the transfer itself is done; a failed lookup of the link must not look like a failure
        return SITE


def playlist_counts(playlist_id):
    contents = _contents(playlist_id)
    if contents is None:
        raise RuntimeError('Audius does not show this playlist yet. Try again in a minute.')
    _counted[playlist_id] = contents
    counts = {}
    for one in contents:
        counts[str(one.get('track_id'))] = counts.get(str(one.get('track_id')), 0) + 1
    return counts


def add_items(playlist_id, items):
    """Audius replaces the whole list on update: the current songs plus the new ones are sent in one call. When the current
    list cannot be read nothing is sent, or the songs already there would be lost."""
    good = [(item, label) for item, label in items if re.fullmatch(r'\w+', item)]
    refused = [(label, f'"{item[:60]}" is not an Audius song id') for item, label in items if not re.fullmatch(r'\w+', item)]
    if not good:
        return refused
    if playlist_id in _made:   # empty for sure: just created here, and not written to yet
        current = []
        _made.discard(playlist_id)   # before the call: when its answer gets lost, the songs may be in all the same
    else:
        current = _contents(playlist_id)
        if current is None or current != _counted.pop(playlist_id, current):   # still changing: songs would be doubled or lost
            raise RuntimeError('Audius does not show this playlist yet. Try again in a minute.')
    now = int(time.time())
    _authorized('PUT', f'/playlists/{playlist_id}', 'save the songs', {
        'playlist_contents': current + [{'track_id': item, 'timestamp': now, 'metadata_timestamp': now} for item, _ in good]})
    for _, label in good:
        print('Added:', label)
    return refused


def disconnect():
    """Sign out here and ask Audius to end the access. True only when Audius confirmed."""
    global _client
    revoked = False
    try:
        saved = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
        answer = _request('POST', '/oauth/revoke', json={'token': saved.get('refresh_token') or saved['access_token'],
                                                        'client_id': saved['client_id']})
        revoked = answer.ok
    except Exception:
        revoked = False
    TOKEN_FILE.unlink(missing_ok=True)
    _client = None
    return revoked
