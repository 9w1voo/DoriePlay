<img src="web/logo.svg" alt="Dorie Play logo" width="96">

# Dorie Play

Move your playlists between **Spotify**, **YouTube** (YouTube Music included), **SoundCloud**, **Audius** and your own
**Navidrome** or **Jellyfin** server — in any direction — and check every song before anything is transferred. Public
**Deezer** playlists can be moved out too. **Apple Music, TIDAL, Amazon Music, Qobuz** and the rest go through a
[playlist file](#other-services-through-a-file).

[Українською](README.uk.md)

Dorie Play runs on your own computer. It first only *searches*; you review the matches; only then
it creates a new playlist from the songs you approved (private on YouTube and SoundCloud; Spotify makes
playlists created by apps public, see below). Nothing is transferred blindly,
and nothing is sent to anyone except the music services themselves.

![Review screen: each song next to its match, with the ones that need a decision on top](docs/review.png)

![Start screen: paste a playlist link and choose where to transfer it](docs/start.png)

> Not affiliated with Spotify, YouTube, Google, SoundCloud, Deezer or any other service named here. The screenshots show the built-in demo with an invented playlist.

## Download

[**Mac**](https://dorieplay.com/mac.html#get) (Apple silicon, macOS 13 or newer) ·
[**Windows**](https://dorieplay.com/windows.html#get) (10 or 11, 64-bit)

The program opens in its own window and needs no Python. It is not signed by Apple or Microsoft yet, so the first start
takes an extra step; the download page shows it. Or run it from the code, as below.

## What you need (read this first)

Dorie Play runs on your own computer. Spotify and YouTube need **your own** free API keys; SoundCloud needs only your
SoundCloud account. Two small Dorie Play servers help: the song base, which saves YouTube searches (you can turn it off
under Services), and the SoundCloud sign-in server. Neither keeps logs.

| Service | What you need |
|---|---|
| Spotify | A free developer app (Client ID). The app owner needs Spotify Premium. Only playlists you own or collaborate on can be read. |
| YouTube | A Google Cloud project with YouTube Data API v3. About **100 searches a day**, so a long playlist going *to* YouTube takes several days (the program continues where it stopped). |
| SoundCloud | Nothing but your SoundCloud account: you sign in the first time you use it. |
| Audius | Nothing to read public playlists. To create playlists there: your own free API key. This part is new and has not been tried with a real key yet. |
| Navidrome, Jellyfin | Your own server: its address, your user name and password. Any other server with the Subsonic API (Airsonic, Gonic, Funkwhale, Nextcloud Music) should work the same way. Only songs that are already on the server can be found there. |
| Deezer | Nothing: public playlists are read without a key. Deezer is a source only, since it no longer gives out the keys needed to create playlists. |
| Apple Music, TIDAL, Amazon Music, Qobuz and others | A [playlist file](#other-services-through-a-file). |

You only need keys for the two services you transfer between. Python 3.10 or newer.

## Try it without keys

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python server.py --demo
```

The demo opens in your browser with an invented playlist and fake services, so you can click
through the whole flow.

## Use it

```sh
python server.py
```

The page opens at `http://127.0.0.1:8765` and is reachable only from your computer.

1. Paste a playlist link and choose where to transfer it. No access to the source playlist (for example,
   Spotify without your own key)? Paste the songs instead, one per line as `Artist - Title`; a length at the
   end (`3:45`) helps matching. Or press **Open a playlist file** (see below).
2. Wait for the search. Confident matches are approved automatically.
3. Review the songs that need a decision: listen, pick a candidate, or leave the song out.
4. Press **Create private playlist** (for Spotify: **Create playlist**) and confirm. Spotify ignores the
   "private" setting from apps: anyone with the link can open the new playlist. To hide it, open it in
   Spotify → ⋯ → **Make private**.

The interface is available in English, Ukrainian, Dutch, Russian and Spanish.

### Other services: through a file

Some services give programs like this one no access, or forbid moving playlists in their rules. A file works for all of
them. It holds only the list of songs, never the music.

- **From a service:** press **Open a playlist file**. Dorie Play reads CSV, TXT, M3U, XSPF and JSPF files, the XML of
  Apple's Music app (File → Library → Export Playlist) and Spotify's own data files (spotify.com → Account → Privacy →
  Download your data → Account data; choose `Playlist1.json`, or `YourLibrary.json` for liked songs). The file is read on
  your computer and is not sent anywhere.
- **To a service:** choose **File** as the target. Dorie Play saves the playlist as a CSV file in your Downloads. A
  transfer site such as [Tune My Music](https://www.tunemymusic.com/transfer) or
  [Free Your Music](https://freeyourmusic.com/import-playlist-from-file) can bring it to Apple Music, TIDAL, Amazon Music
  or Deezer. Those are separate services with their own rules, limits and prices.

### Music: play your own files

Open **Music** at the top of the page and choose the folder with your music (MP3, M4A, FLAC, WAV, OGG and others).

- **Home** shows the artists, albums and songs you played lately, and mixes made from your own files. The listening
  history stays on your computer, and you can clear it there.
- Queue, shuffle, repeat, albums, artists, your own playlists, a 10-band equalizer, and lyrics from the file or from an
  `.lrc` file next to it. **Look for lyrics online** (lrclib.net) is off until you switch it on.
- A playlist link from another service becomes a playlist of your own files: paste it under **Transfer** and choose
  **My files**. Songs you do not have are listed. Dorie Play does not download music from any service.
- **Copy to an MP3 player** writes the songs, in order, to a player that the computer sees as a disk (`Music/<playlist>/`
  and an `.m3u8` list). Songs on the player are never deleted or overwritten. Converting to MP3 needs
  [ffmpeg](https://ffmpeg.org). iPods, iPhones and players without disk mode are not supported.

Prefer the terminal? The same three steps:

```sh
python dorieplay.py plan 'PLAYLIST_LINK' --to youtube --plan my.json
python dorieplay.py review --plan my.json
python dorieplay.py apply --plan my.json
```

## Connecting the services

The easiest way: on the start page, under **Services**, press **Set up** next to a service, follow the
steps and paste the key there. The program checks that it looks right and saves it next to itself,
readable only by your user. The steps below do the same by hand.

**Spotify**

1. Create an app at https://developer.spotify.com/dashboard and tick *Web API*.
2. Add the redirect URI `http://127.0.0.1:8888/callback`.
3. Paste the Client ID on the start page, or set it before starting the program (no client secret is needed):

```sh
export SPOTIPY_CLIENT_ID='your_client_id'
```

**YouTube**

1. Create a project at https://console.cloud.google.com/ and enable *YouTube Data API v3*.
2. Google Auth Platform → Audience: External; add yourself as a test user.
3. Clients → Create client → *Desktop app* → download the JSON and save it as
   `google-client.json` in the program folder.

While the Google app is in *Testing*, Google asks you to sign in again about once a week.

**Audius** (only to create playlists there)

1. In the Audius settings (https://audius.co/settings) open Developer Apps and create an app.
2. Add the redirect address `http://127.0.0.1:8894/callback`.
3. Paste the API key, not the secret, on the start page.

**Navidrome, Jellyfin**: on the start page enter the server's address, your user name and password. The password goes only
to your server and is not saved; what stays on this computer is a sign-in for that server. A plain `http://` address works
only inside your home network, because anyone on the way could read the sign-in.

**SoundCloud** needs no key: Dorie Play's own SoundCloud app is used, and its secret stays on the sign-in server.

The first time a service is used, a sign-in page opens in your browser. Sign in on the same
computer that runs the program.

## Good to know

- Search answers are kept for 30 days in `.search-cache.json`, so planning the same songs again
  does not spend the daily YouTube limit. Add `--no-cache` to `dorieplay.py plan` to search again.
- Running the transfer twice adds only what is missing; it does not create duplicates.
- Songs a service refuses (for example a deleted video) are skipped and listed at the end.
- Matching is a heuristic (title, artist, length). Live versions, remixes, covers and sped-up edits
  are not approved automatically. Cyrillic names are transliterated, so "Иван Дорн" matches
  "Ivan Dorn".
- Spotify-generated playlists (Daily Mix, Discover Weekly) and YouTube Mixes cannot be read: copy
  the songs into a playlist of your own first.
- A SoundCloud playlist holds at most 500 tracks.

### Song base (optional, transfers to YouTube)

YouTube allows about 100 searches a day for the whole program. The song base answers many songs
without a search: it holds the YouTube videos that Discogs editors linked to releases (Discogs data
dump, CC0; 5.8 million videos in November 2026).

```sh
python songbase.py build discogs_20261101_masters.xml.gz   # monthly dump from https://data.discogs.com/
python songbase.py serve                                    # http://127.0.0.1:8771
DORIEPLAY_SONGBASE=http://127.0.0.1:8771 python server.py
```

Only the title, artists and length of each song are sent to the base. Many videos linked on Discogs have
been deleted or blocked since, so the base's videos are first checked with YouTube (1 quota unit, not a
search). A song is taken from the base only when one of its playable videos is a confident match; such
candidates are marked "from Discogs, not a YouTube search", and otherwise YouTube is searched as before.
The base server writes no logs.

## Your data

Keys, sign-in tokens, plans and the search cache stay in the program folder on your computer.
**Never publish** `google-client.json`, `soundcloud-client.json`, `spotify-client.json`, `audius-client.json`,
`.subsonic-server.json`, `.jellyfin-server.json`, any `*token*` file, your plans or your Spotify Client ID. The included `.gitignore` already excludes them.
See also the [privacy policy](https://dorieplay.com/privacy.html).

## Development

```sh
python -m unittest discover tests
```

The tests need no network and no keys. Adding a service means adding one module in `platforms/`
with the functions described in `platforms/__init__.py`.

## License

[PolyForm Noncommercial 1.0.0](LICENSE). In short: you may use, study and change Dorie Play for
personal and other non-commercial purposes, free of charge. Selling it, or using it in a paid
product or service, needs written permission from the author. The source is published so you can
see exactly what runs on your computer; this is "source-available", not an open-source licence.

Pull requests are not accepted at the moment; bug reports and ideas in Issues are welcome.
