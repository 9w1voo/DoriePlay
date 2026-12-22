"""What the user's own music servers share (subsonic.py, jellyfin.py): the address, the saved sign-in, careful calls
and adding songs. The server belongs to the user and holds the user's files, so as a target only songs that are
already on it can be found; nothing is ever uploaded or deleted.

A playlist is named <NAME>:playlist:<id> (the page picks it from my_playlists()); its address copied from the
server's own web page works too.
"""
import ipaddress
import json
import re
import socket
import sys
from urllib.parse import urlsplit

import paths


class Refused(ValueError):
    """The server answered this one call with "no" (for example an unknown song): the next call may work."""


def at_home(host):
    """Whether plain http may be used: this computer, the home network, a private VPN. Never over the internet,
    where anyone on the way could read the sign-in."""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return '.' not in host or host.endswith(('.local', '.lan', '.home', '.home.arpa', '.internal'))


def check_name(address):
    """A short name such as "nas" can lead out of the home: then the password must not travel over plain http."""
    parts = urlsplit(address)
    if parts.scheme != 'http':
        return
    try:
        found = [one[4][0] for one in socket.getaddrinfo(parts.hostname, parts.port or 80, type=socket.SOCK_STREAM)]
    except OSError:
        return   # no such name: the call itself says that the server does not answer
    if not any(map(at_home, found)):   # any: a computer at home may also have a public IPv6 address
        raise ValueError('This name leads to a server on the internet. It needs an https:// address: with http:// anyone '
                         'on the way could read your sign-in.')


def clean_address(text):
    """The server's base address from what was typed or copied from the browser."""
    text = text.strip()
    try:
        host = urlsplit(text if '://' in text else '//' + text).hostname or ''
        parts = urlsplit(text if '://' in text else ('http://' if at_home(host) else 'https://') + text)
        parts.port   # raises when it is not a number
    except ValueError:
        host = ''
    if not host or parts.scheme not in ('http', 'https') or parts.username is not None or re.search(r'[\\\s]', text):
        raise ValueError('This is not a server address. It looks like https://music.example.com or http://192.168.1.10:4533.')
    if parts.scheme == 'http' and not at_home(host):
        raise ValueError('Over the internet the server needs an https:// address: with http:// anyone on the way '
                         'could read your sign-in. Plain http:// works only inside your home network.')
    path = re.sub(r'/(app|web)(/.*)?$', '', parts.path)   # copied from the server's own page
    return f'{parts.scheme}://{parts.netloc}{path}'.rstrip('/')


class OwnServer:
    NAME = LABEL = ''
    NEEDS_KEY = True
    OWN_SERVER = True        # the page asks for an address, a user name and a password instead of a key
    KEEP_ANSWERS = False     # the user's own files change every day, and another server has other ids
    BATCH = 50               # songs per call: their ids travel in the address

    def __init__(self):
        self.TOKEN_FILE = paths.data_folder() / f'.{self.NAME}-server.json'

    # --- the saved sign-in ---------------------------------------------------------------------

    def saved(self):
        """{'address', 'user', ...what sign_in returned} or None."""
        try:
            data = json.loads(self.TOKEN_FILE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and data.get('address') and data.get('user') else None

    def signed(self):
        saved = self.saved()
        if not saved:
            raise PermissionError(f'Connect your {self.LABEL} server first: Services → {self.LABEL} → Set up.')
        return saved

    def connect(self, address, user, password):
        """Sign in; the result goes to remember(). The password itself is never saved."""
        if not all(isinstance(one, str) and len(one) <= 500 for one in (address, user, password)) or not user.strip():
            raise ValueError('Fill in the address, the user name and the password.')
        address, user = clean_address(address), user.strip()
        check_name(address)
        try:
            return {'address': address, 'user': user, **self.sign_in(address, user, password)}
        except Refused as error:   # mostly another program at this address
            raise ValueError(f'{error} Check the address.') from None

    def remember(self, data):
        self.TOKEN_FILE.touch(mode=0o600, exist_ok=True)
        self.TOKEN_FILE.chmod(0o600)
        self.TOKEN_FILE.write_text(json.dumps(data), encoding='utf-8')

    def disconnect(self):
        self.TOKEN_FILE.unlink(missing_ok=True)
        return True

    def account(self):
        """Song ids mean something only on this server: a plan remembers which one it was made for."""
        saved = self.signed()
        return f"{saved['user']} @ {saved['address']}"

    def send(self, method, url, **options):
        """One call. Errors never show the address asked for: it can hold the sign-in."""
        import requests
        try:
            answer = requests.request(method, url, timeout=30, allow_redirects=False, **options)
        except requests.exceptions.SSLError:
            raise RuntimeError(f'The certificate of your {self.LABEL} server is not trusted by this computer.') from None
        except requests.RequestException:
            raise RuntimeError(f'Your {self.LABEL} server does not answer. Is it on, and is this computer in the same '
                               'network?' + (' On a Mac, also allow Dorie Play under System Settings → Privacy & Security → '
                                             'Local Network.' if sys.platform == 'darwin' else '')) from None
        if 300 <= answer.status_code < 400:   # not followed: the sign-in would go along to another place
            place = urlsplit(answer.headers.get('Location') or '')
            raise ValueError(f'Your {self.LABEL} server has moved to another address'
                             + (f' ({place.scheme}://{place.netloc})' if place.netloc else '') + '. Connect with that one.')
        if answer.status_code in (401, 403):
            raise PermissionError(f'Your {self.LABEL} server did not accept the sign-in. Check the user name and the password '
                                  f'under Services → {self.LABEL}.')
        if answer.status_code in (400, 404):
            raise Refused(f'Your {self.LABEL} server does not know this ({answer.status_code}).')
        if not answer.ok:
            raise RuntimeError(f'Your {self.LABEL} server answered with an error ({answer.status_code}).')
        return answer

    def data(self, answer):
        """The JSON object of an answer."""
        try:
            found = answer.json()
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise RuntimeError(f'There is something at this address, but it does not answer like a {self.LABEL} server.')
        return found

    # --- links ---------------------------------------------------------------------------------

    def owns(self, url):
        url, saved = url.strip(), self.saved()
        return url.startswith(f'{self.NAME}:playlist:') or bool(saved and (url + '/').startswith(saved['address'] + '/'))

    def playlist_id(self, url):
        match = re.search(self.PLAYLIST, url.strip())
        if not match:
            raise ValueError(f'This is not a playlist of your {self.LABEL} server. Open the playlist there and copy the address, '
                             'or choose it from the list.')
        return match[1]

    def playlist_key(self, url):
        match = re.search(self.PLAYLIST, url)
        return match[1] if match else url.strip()

    def item_url(self, item_id):
        return ''

    # --- adding --------------------------------------------------------------------------------

    def playlist_counts(self, playlist_id):
        ids = self.playlist_ids(playlist_id)
        return {key: ids.count(key) for key in set(ids)}

    def add_items(self, playlist_id, items):
        """Servers skip an unknown song without a word, so every batch is checked against the playlist."""
        refused = []
        have = self.playlist_counts(playlist_id)

        def missing(batch, now):
            """The songs of the batch that did not get in; `have` is what was there before it."""
            left, seen = [], dict(have)
            for item, label in batch:
                seen[item] = seen.get(item, 0) + 1
                if seen[item] > now.get(item, 0):
                    left.append((item, label))
            return left
        for start in range(0, len(items), self.BATCH):
            batch = items[start:start + self.BATCH]
            try:
                self.add(playlist_id, [item for item, _ in batch])
            except Refused:   # one bad song spoils the whole call: add the rest one by one
                for item, _ in missing(batch, self.playlist_counts(playlist_id)):
                    try:
                        self.add(playlist_id, [item])
                    except Refused:
                        pass
            now = self.playlist_counts(playlist_id)
            left = missing(batch, now)
            for entry in batch:
                if entry not in left:
                    print('Added:', entry[1])
            refused += [(label, 'the server did not add it: it may be gone from the server') for _, label in left]
            have = now
        return refused
