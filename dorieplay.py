"""Dorie Play: move playlists between music platforms.

  plan    read a playlist and search each song on the other platform (changes nothing)
  review  list songs that need a decision, with links to every candidate
  apply   create a playlist from the approved matches (private where the service allows it; Spotify makes it public)
"""
import argparse
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

import paths
import platforms
import songbase
from matching import is_confident, normalize, rank

CACHE = paths.data_folder() / '.search-cache.json'
SETTINGS = paths.data_folder() / 'settings.json'   # the page's switches, e.g. {"songbase": false}
CACHE_DAYS = 30   # YouTube's API policy: stored API data is refreshed or deleted within 30 days
KEEP = 10         # candidates kept per song in the plan (best first)
_settings_lock = threading.Lock()
SONGBASE = 'https://base.dorieplay.com'   # the song base everyone uses unless switched off
SESSION_ONLY = {'soundcloud': 'SoundCloud', 'audius': 'Audius'}   # their terms: song details only for the session (clear_details)


def save(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, None):
        try:
            return temp.replace(path)
        except PermissionError:   # Windows: someone is reading the file (the page, an antivirus) for a moment
            if wait is None:
                raise
            time.sleep(wait)


def settings():
    """The page's saved switches; {} when there are none or the file is broken."""
    try:
        found = json.loads(SETTINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def save_settings(changes):
    with _settings_lock:   # two switches pressed together: neither may undo the other
        merged = {**settings(), **changes}
        save(SETTINGS, merged)
        return merged


def songbase_url():
    """DORIEPLAY_SONGBASE when it is set ('' = off), else the live base unless the page switched it off."""
    if 'DORIEPLAY_SONGBASE' in os.environ:
        return os.environ['DORIEPLAY_SONGBASE']
    return SONGBASE if settings().get('songbase', True) else ''


def load(path):
    """Read a plan; plans made by the Spotify → YouTube-only version are converted on the fly."""
    try:
        plan = json.loads(Path(path).read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        raise ValueError(f'{path} is not valid JSON: line {error.lineno}, column {error.colno} ({error.msg}). '
                         'Typical causes: curly quotes “ ” from TextEdit, a missing comma or quote. '
                         'Fix that line in VS Code or nano.') from error
    if not isinstance(plan, dict) or not isinstance(plan.get('tracks'), list):
        raise ValueError(f'{path} is not a Dorie Play plan (no "tracks" list).')
    if 'from' not in plan:
        plan['from'], plan['to'] = 'spotify', 'youtube'
        if 'youtube_playlist_id' in plan:
            plan['target_playlist_id'] = plan.pop('youtube_playlist_id')
        for track in plan.get('tracks', []):
            track['source_id'] = track.pop('spotify_id', track.get('source_id'))
            track['match_id'] = track.pop('video_id', track.get('match_id'))
            converted = []
            for c in track.get('candidates', []):
                video_id, channel = c.pop('video_id', None), c.pop('channel', '')
                converted.append({**c, 'id': video_id, 'artist': channel, 'topic': channel.endswith(' - Topic'),
                                  'url': platforms.youtube.item_url(video_id)})
            track['candidates'] = converted
    return plan


# What a track of a SESSION_ONLY service tells about itself.
SOURCE_FIELDS = ('title', 'artists', 'source_title', 'isrc', 'uploader', 'source_url')


def describe(track):
    if not track.get('title'):
        return track.get('source_id') or '?'
    return f"{', '.join(track.get('artists') or [])} — {track.get('title')}"


def kept_from(plan):
    """The name of the plan's SESSION_ONLY service ('SoundCloud'), or None."""
    return next((SESSION_ONLY[name] for name in (plan.get('to'), plan.get('from')) if name in SESSION_ONLY), None)


def clear_details(plan):
    """After a clean transfer a plan that involves a SESSION_ONLY service keeps its ids only (changes and returns the
    plan). The mark is called soundcloud_cleared in every saved plan: SoundCloud was the first such service."""
    if plan.get('to') in SESSION_ONLY:
        for track in plan['tracks']:
            value = str(track.get('match_id') or '').strip()
            for candidate in track.get('candidates') or []:
                if value and value in (candidate.get('id'), candidate.get('url')):
                    track['match_id'] = candidate['id']
                    break
            keep = bool(track.get('approved') and track.get('match_id'))
            track['candidates'] = [{'id': track['match_id']}] if keep else []
    if plan.get('from') in SESSION_ONLY:
        for track in plan['tracks']:
            for key in SOURCE_FIELDS:
                track.pop(key, None)
    plan['soundcloud_cleared'] = True
    return plan


def same_playlist(source, a, b):
    """The same playlist even when the link was copied again (Spotify adds a new ?si=... each time)."""
    key = getattr(source, 'playlist_key', lambda url: url)
    return key(a or '') == key(b or '')


def chosen_id(track, target):
    """match_id as the user typed it: an id, or (forgivingly) a link to a candidate."""
    value = str(track['match_id']).strip()
    for candidate in track.get('candidates') or []:
        if value in (candidate.get('id'), candidate.get('url')):
            return candidate['id']
    if hasattr(target, 'item_id'):
        value = target.item_id(value)
    if '://' in value:
        raise ValueError(f'"match_id" of "{describe(track)}" is a link the program cannot read. '
                         'Put the "id" of the chosen candidate there instead.')
    return value


def cache_key(target_name, track):
    """'<target>|<sha256>': the hash hides the song, the prefix lets server.py count YouTube searches."""
    rest = '|'.join([normalize(' '.join(track['artists']) + ' ' + track['title']),
                     str((track.get('duration_ms') or 0) // 1000), track.get('isrc') or ''])
    return f'{target_name}|' + hashlib.sha256(rest.encode()).hexdigest()


def read_cache():
    """The saved answers: expired ones, those of SESSION_ONLY services and bad entries dropped, old readable keys turned
    into hashed ones. The file is written back at once if anything changed (never created if absent)."""
    now = time.time()
    try:
        raw = json.loads(CACHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    cache = {}
    for key, value in raw.items():
        if not isinstance(value, dict) or '|' not in key:
            continue
        at = value.get('at', 0)
        if not isinstance(at, (int, float)) or now - at >= CACHE_DAYS * 86400:
            continue
        name, rest = key.split('|', 1)
        if name in SESSION_ONLY:
            continue
        if not re.fullmatch('[0-9a-f]{64}', rest):
            key = f'{name}|' + hashlib.sha256(rest.encode()).hexdigest()
        if key in cache and cache[key].get('at', 0) >= at:
            continue
        cache[key] = value
    if cache != raw:
        save(CACHE, cache)
    return cache


def cached_search(target, track, use_cache=True):
    """target.search(track), remembered on disk: planning the same song again (a new plan, --force,
    a re-run after a scoring change) does not spend the daily YouTube searches a second time.
    Some answers are never kept: SoundCloud's and Audius's terms forbid it, the user's own files and servers change."""
    cache = read_cache()
    if target.NAME in SESSION_ONLY or not getattr(target, 'KEEP_ANSWERS', True):
        return target.search(track)
    key = cache_key(target.NAME, track)
    if use_cache and key in cache:
        return cache[key]['candidates']
    cache[key] = {'at': time.time(), 'candidates': target.search(track)}
    save(CACHE, cache)   # shortcut: the whole file is rewritten per song; fine for thousands of songs
    return cache[key]['candidates']


def start_plan(args, source, target, name, tracks):
    """New plan, or resume an interrupted one; refuse to overwrite a reviewed or applied one."""
    path = Path(args.plan)
    accounts = {key: one.account() for key, one in (('account', target), ('source_account', source)) if hasattr(one, 'account')}
    fresh = {'name': name, 'source': args.playlist, 'from': source.NAME, 'to': target.NAME, 'tracks': [],
             **accounts}
    if not path.exists() or args.force:
        return fresh
    plan = load(path)
    done = [t['source_id'] for t in plan.get('tracks', [])]
    if plan.get('target_playlist_id'):
        raise ValueError(f'{path} was already applied. Use --plan other.json or --force to start over.')
    # Songs already searched that match the start of the playlist prove it is the same one, whatever
    # form the link has (on.soundcloud.com/XyZ vs soundcloud.com/user/sets/name). The link itself
    # only decides for a plan that has no songs yet.
    same_link = same_playlist(source, plan.get('source'), args.playlist)
    if (plan.get('from') != source.NAME or plan.get('to') != target.NAME or any(plan.get(key) != accounts.get(key) for key in ('account', 'source_account'))
            or done != [t['source_id'] for t in tracks[:len(done)]]
            or not (done or same_link)):
        raise ValueError(f'{path} belongs to another transfer or the playlist changed. '
                         'Use --plan other.json or --force to start over.')
    if plan.get('soundcloud_cleared'):
        raise ValueError(f'{path} lost its {kept_from(plan)} details. Use --plan other.json or --force to start over.')
    if len(done) == len(tracks):
        raise ValueError(f'{path} is already complete. Use --force to search again (your edits will be lost).')
    print(f'Resuming {path}: {len(done)} of {len(tracks)} songs already searched.')
    return plan


def make_plan(args, progress=None):
    """progress(done, total) is called after the playlist is read and after every song (web UI)."""
    source = platforms.detect(args.playlist)
    target = platforms.get(args.to) if args.to else next(p for p in platforms.PLATFORMS.values() if p is not source)
    if target is source:
        raise ValueError('Source and target are the same platform.')
    name, tracks = source.read_playlist(args.playlist)
    if not tracks:
        raise ValueError('The playlist has no songs that can be transferred.')
    print(f'{source.LABEL} → {target.LABEL}: "{name}", {len(tracks)} songs')
    plan = start_plan(args, source, target, name, tracks)
    save(args.plan, plan)
    if progress:
        progress(len(plan['tracks']), len(tracks))
    for track in tracks[len(plan['tracks']):]:
        # A song the song base is sure about costs no YouTube search (100 a day for the whole app). Its
        # candidates are never mixed with YouTube's (policy III.C.5): either the base's or YouTube's.
        candidates = []
        if target.NAME == 'youtube':
            # Read for every song: switching the base off on the page stops it in a running search too.
            found = songbase.lookup(track, url=songbase_url())
            # Discogs links go stale (11 of 17 base picks for Ivan's songs were dead, 14 Nov 2026); the check
            # costs 1 quota unit from the shared 10,000, not one of the 100 searches.
            gone = target.unavailable([c['id'] for c in found]) if found else set()
            candidates = songbase.confident(track, [c for c in found if c['id'] not in gone])[:KEEP]
        if candidates:
            print('   (found in the song base, no YouTube search)')
        else:
            candidates = rank(track, cached_search(target, track, not args.no_cache))[:KEEP]
        best = candidates[0] if candidates else None
        confident = is_confident(candidates)
        plan['tracks'].append({**track, 'approved': confident, 'match_id': best['id'] if best else None,
                               'candidates': candidates})
        save(args.plan, plan)
        print(f"{describe(track)}: {best['score'] if best else 'not found'} / {'approved' if confident else 'review'}")
        if progress:
            progress(len(plan['tracks']), len(tracks))
    approved = sum(t['approved'] for t in plan['tracks'])
    print(f'Plan saved: {args.plan}. {approved} of {len(plan["tracks"])} approved automatically.\n'
          f'Check the rest with: python dorieplay.py review --plan {args.plan}')


def search_again(path, progress=None):
    """Search once more for the songs nobody decided about (the user's own files: new ones may be there now)."""
    plan = load(path)
    target = platforms.get(plan['to'])
    left = [track for track in plan['tracks'] if not track.get('approved') and not track.get('decided')]
    for number, track in enumerate(left, 1):
        candidates = rank(track, cached_search(target, track))[:KEEP]
        track.update(candidates=candidates, approved=is_confident(candidates),
                     match_id=candidates[0]['id'] if candidates else None)
        if progress:
            progress(number, len(left))
    save(path, plan)


def review_plan(args):
    plan = load(args.plan)
    pending = [(i, t) for i, t in enumerate(plan['tracks'], 1) if not t.get('approved')]
    cleared = plan.get('soundcloud_cleared')
    print(f'{plan["name"]}: {len(plan["tracks"]) - len(pending)} approved, {len(pending)} need a decision.')
    for number, track in pending:
        print(f"\n#{number} {describe(track)} ({(track.get('duration_ms') or 0) // 1000}s)")
        if track.get('source_title'):
            print(f"   source: {track['source_title']}")
        for c in track.get('candidates') or []:
            mark = '*' if c.get('id') == track.get('match_id') else ' '
            score = f"{c['score']:.2f}" if c.get('score') is not None else '—'
            print(f"  {mark}{score} {c.get('seconds') or '—'}s [{c.get('artist') or '—'}] "
                  f"{c.get('title') or '—'}\n     {c.get('url') or '—'}")
        if not track.get('candidates') and not cleared:
            print('   nothing found')
    if cleared and pending:
        print('\n{0} details were removed after the transfer, as {0}’s rules require.'.format(kept_from(plan)))
    elif pending:
        print('\nTo take a song: in the plan file set its "match_id" to the chosen id and "approved" to true.')


def apply_plan(args):
    plan = load(args.plan)
    target = platforms.get(plan['to'])
    if plan.get('account') and plan['account'] != target.account():   # the same ids are other songs there
        raise ValueError(f'This plan was made for {plan["account"]}, and another server or user is connected now. '
                         'Connect that one again, or search the playlist once more.')
    approved = [t for t in plan['tracks'] if t.get('approved') and t.get('match_id')]
    if not approved:
        raise ValueError('No approved songs in plan.')
    # Everything that can be wrong in a hand-edited plan is checked before a playlist is created.
    chosen = [(chosen_id(track, target), describe(track)) for track in approved]
    limit = getattr(target, 'MAX_PLAYLIST_TRACKS', None)
    if limit and len(chosen) > limit:
        raise ValueError(f'{target.LABEL} playlists hold at most {limit} songs; the plan has {len(chosen)} approved.')
    created_now = not plan.get('target_playlist_id')
    if created_now:
        plan['target_playlist_id'] = target.create_playlist(plan['name'])
        save(args.plan, plan)
    playlist_id = plan['target_playlist_id']
    # Reconcile with what is already there, so a rerun after an error continues without duplicates.
    existing = {} if created_now else target.playlist_counts(playlist_id)
    seen, missing = {}, []
    for item, label in chosen:
        seen[item] = seen.get(item, 0) + 1
        if seen[item] > existing.get(item, 0):
            missing.append((item, label))
    # add_items returns the songs the platform refused, so one dead link does not block the rest.
    skipped = target.add_items(playlist_id, missing) or []
    undecided = 0
    kept = kept_from(plan)
    if not skipped and kept:
        undecided = sum(1 for t in plan['tracks']
                        if not t.get('approved') and not t.get('decided') and t.get('candidates'))
        clear_details(plan)
    save(args.plan, plan)
    print(f'{len(missing) - len(skipped)} added, {len(approved) - len(missing)} were already there.')
    if undecided and plan.get('to') in SESSION_ONLY:
        print(f'Songs that still needed a decision: {undecided}. Their {kept} details were removed with the rest, '
              f'as {kept}’s rules require, so they can no longer be chosen in this plan.')
    elif undecided:   # from SoundCloud: the target's candidates stay, only the SoundCloud names go
        print(f'Songs that still need a decision: {undecided}. Their {kept} titles were removed, '
              f'as {kept}’s rules require; their candidates are still in the plan.')
    if skipped:
        print(f'{len(skipped)} could not be added:')
        for label, reason in skipped:
            print(f'  {label}: {reason}')
        print('Choose another candidate for them in the plan file (or set "approved" to false) and run apply again.')
    url = target.playlist_url(playlist_id)
    print(url)
    return {'added': len(missing) - len(skipped), 'already': len(approved) - len(missing),
            'skipped': [list(entry) for entry in skipped], 'url': url}


def main():
    paths.ensure(paths.data_folder())
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    plan = commands.add_parser('plan', help='Search only; saves editable candidates')
    plan.add_argument('playlist', help='Playlist link: Spotify, YouTube, SoundCloud, Audius, Deezer, your own server')
    plan.add_argument('--to', choices=sorted(platforms.PLATFORMS), help='Target platform (default: the other one)')
    plan.add_argument('--plan', default='plan.json')
    plan.add_argument('--force', action='store_true', help='Overwrite an existing plan file')
    plan.add_argument('--no-cache', action='store_true',
                      help='Search again instead of reusing answers saved in the last 30 days')
    review = commands.add_parser('review', help='Show songs that need a decision')
    review.add_argument('--plan', default='plan.json')
    apply = commands.add_parser('apply', help='Create a playlist from approved matches')
    apply.add_argument('--plan', default='plan.json')
    args = parser.parse_args()
    try:
        {'plan': make_plan, 'review': review_plan, 'apply': apply_plan}[args.command](args)
    except KeyboardInterrupt:
        parser.exit(130, '\nStopped. Progress is saved in the plan file; the same command continues.\n')
    except Exception as error:
        note = '\nProgress is saved in the plan file; check it before retrying.' \
            if args.command != 'review' and Path(args.plan).exists() else ''
        parser.exit(1, f'{type(error).__name__}: {error}{note}\n')


if __name__ == '__main__':
    main()
