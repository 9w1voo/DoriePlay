"""Copying songs to an MP3 player that the computer sees as a disk (USB stick, SD card, most simple players).

Not possible this way: iPod and iPhone (their own database), phones and players that only speak MTP.
Files go to <player>/Music/<playlist>/01 - Artist - Title.mp3, in the order of the playlist, because simple players
play by file name or by the order of writing. Songs on the player are never deleted or overwritten; our own .m3u8 list is.
"""
import errno
import os
import plistlib
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

VOLUMES = Path('/Volumes')
FFMPEG_PLACES = ('/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg')   # an app opened from Finder has a short PATH
ORDER = re.compile(r'^\d{2,4} - ')
SPARE = 4 * 1024 * 1024   # bytes left free, so the player can still write its own files
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)   # Windows: no console window for ffmpeg


class Stopped(Exception):
    """The user pressed Stop."""


def ffmpeg():
    return shutil.which('ffmpeg') or next((place for place in FFMPEG_PLACES if Path(place).exists()), None)


def describe(mount, name=None):
    """What the page shows about a disk, or None when it went away."""
    try:
        usage = shutil.disk_usage(mount)
    except OSError:
        return None
    return {'id': str(mount), 'name': name or Path(mount).name, 'free': usage.free, 'total': usage.total,
            'writable': os.access(mount, os.W_OK)}


def devices():
    """Removable and external disks."""
    found = _windows() if sys.platform == 'win32' else _mac() if sys.platform == 'darwin' else _linux()
    return [disk for disk in found if disk]


def _mac():
    found = []
    for mount in sorted(VOLUMES.iterdir()) if VOLUMES.is_dir() else []:
        if mount.is_symlink():   # the startup disk
            continue
        try:
            answer = subprocess.run(['diskutil', 'info', '-plist', str(mount)], capture_output=True, timeout=10)
            info = plistlib.loads(answer.stdout)
        except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
            continue   # a network share, or a disk just being pulled out
        if not isinstance(info, dict) or not info.get('RemovableMediaOrExternalDevice'):
            continue
        disk = describe(mount)
        if disk and (disk['writable'] or info.get('BusProtocol') != 'Disk Image'):   # an opened installer is no player
            found.append(disk)
    return found


def _windows():
    import ctypes
    import string
    kernel32 = ctypes.windll.kernel32
    letters = kernel32.GetLogicalDrives()
    drives = [f'{letter}:\\' for place, letter in enumerate(string.ascii_uppercase) if letters >> place & 1]
    found = []
    for drive in drives:
        if kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) != 2:   # DRIVE_REMOVABLE
            continue
        name = ctypes.create_unicode_buffer(261)
        kernel32.GetVolumeInformationW(ctypes.c_wchar_p(drive), name, 261, None, None, None, None, 0)
        found.append(describe(drive, f'{name.value} ({drive[:2]})'.strip()))
    return found


def _linux():
    user = os.environ.get('USER', '')
    return [describe(mount) for place in (Path('/media') / user, Path('/run/media') / user) if user and place.is_dir()
            for mount in sorted(place.iterdir())]


def _nfc(text):
    """A Mac reads names from a FAT disk with separate accents (й as и + ˘): the same name, other letters."""
    return unicodedata.normalize('NFC', text)


def safe_name(text, limit=110):
    """A name FAT allows: no <>:"/\\|?* or control characters, no dot or space at the end, not too long."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', ' ', _nfc(text))
    name = ' '.join(name.split())[:limit].strip(' .')
    if re.fullmatch(r'(?i)con|prn|aux|nul|com\d|lpt\d', name):
        name += '_'
    return name or 'Music'


def export(songs, root, name, convert=False, progress=None, stopped=lambda: False):
    """Copy library records to the player; {'added', 'already', 'skipped': [[label, reason]], 'folder'}."""
    root, encoder = Path(root), ffmpeg() if convert else None
    if convert and not encoder:
        raise ValueError('Converting needs ffmpeg, and it is not installed on this computer.')
    folder = root / 'Music' / safe_name(name)
    result = {'added': 0, 'already': 0, 'skipped': [], 'folder': str(folder.relative_to(root))}
    wide, used, jobs = max(2, len(str(len(songs)))), set(), []
    for number, song in enumerate(songs, 1):
        source = Path(song['path'])
        mp3 = bool(encoder) and source.suffix.lower() != '.mp3'
        label = ' - '.join(filter(None, (song['artist'], song['title'])))
        tail, copy = safe_name(label), 2
        while tail.casefold() in used:   # two recordings with the same name
            tail, copy = f'{safe_name(label)} ({copy})', copy + 1
        used.add(tail.casefold())
        jobs.append((song, source, mp3, f'{number:0{wide}} - ', tail + ('.mp3' if mp3 else source.suffix.lower())))
    partial = None
    try:
        if not folder.resolve().is_relative_to(root.resolve()):
            raise ValueError('The Music folder on this player is a link to another place. Nothing was copied.')
        folder.mkdir(parents=True, exist_ok=True)
        there = {_nfc(ORDER.sub('', file.name)).casefold(): file for file in folder.iterdir()
                 if file.is_file() and not file.name.startswith('.') and ORDER.match(file.name)}
        need = sum(song['seconds'] * 32_000 if mp3 else song['size'] for song, _, mp3, _, tail in jobs
                   if tail.casefold() not in there)   # 32 kB/s: 256 kbit/s, a little more than -q:a 2 gives
        free = shutil.disk_usage(root).free - SPARE
        if need > free:
            raise ValueError(f'Not enough space: {need / 1e6:.0f} MB needed, {max(0, free) / 1e6:.0f} MB free.')
        written = []
        for done, (song, source, mp3, prefix, tail) in enumerate(jobs, 1):
            if stopped():
                raise Stopped
            label, target = f"{song['artist']} - {song['title']}", folder / (prefix + tail)
            earlier = there.get(tail.casefold())
            if earlier and earlier.with_name(_nfc(earlier.name)).exists():
                earlier = earlier.with_name(_nfc(earlier.name))   # FAT32 on a Mac cannot rename by the name it lists
            if earlier:   # copied before; only its place in the playlist may have changed
                if _nfc(earlier.name) != target.name and not target.exists():
                    earlier = earlier.rename(target)
                result['already'] += 1
                written.append((song, _nfc(earlier.name)))
            elif not source.is_file():
                result['skipped'].append([label, 'the file is not on this computer any more'])
            else:
                partial = folder / f'.{done}.part'
                problem = _convert(encoder, source, partial) if mp3 else _copy(source, partial)
                if problem:
                    partial.unlink(missing_ok=True)
                    result['skipped'].append([label, problem])
                else:
                    partial.rename(target)   # a name without .part always means a whole file
                    result['added'] += 1
                    written.append((song, target.name))
                    print(f'Copied: {label}')
                partial = None
            if progress:
                progress(done, len(jobs))
        playlist = ['#EXTM3U'] + [line for song, file in written for line in
                                  (f"#EXTINF:{round(song['seconds'])},{song['artist']} - {song['title']}", file)]
        with open(folder / f'{safe_name(name)}.m3u8', 'w', encoding='utf-8') as file:
            file.write('\n'.join(playlist) + '\n')
            _to_disk(file)
    except Stopped:
        raise ValueError('Stopped. What was copied stays on the player; the same copy continues next time.') from None
    except OSError as error:
        if partial and root.exists():
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
        if not root.exists():
            raise ValueError('The player was disconnected. Connect it and start again: '
                             'the songs already copied are skipped.') from error
        if error.errno == errno.ENOSPC:
            raise ValueError('The player is full. What was copied stays there.') from error
        raise ValueError(f'The player refused to write ({error.strerror or error}).') from error
    return result


def _to_disk(file):
    """People pull the cable out as soon as the page says "done"."""
    file.flush()
    os.fsync(file.fileno())


def _copy(source, target):
    """Only the bytes: extended attributes would leave a ._ file beside every song, and players list those."""
    try:
        reader = open(source, 'rb')
    except OSError as error:
        return f'the file cannot be read ({error.strerror})'
    with reader, open(target, 'wb') as writer:
        shutil.copyfileobj(reader, writer, 1024 * 1024)
        _to_disk(writer)
    return None


def _convert(encoder, source, target):
    answer = subprocess.run([encoder, '-nostdin', '-v', 'error', '-y', '-i', str(source), '-map', '0:a:0',
                             '-map_metadata', '0', '-id3v2_version', '3', '-codec:a', 'libmp3lame', '-q:a', '2',
                             '-f', 'mp3', str(target)], capture_output=True, creationflags=NO_WINDOW)
    if answer.returncode:
        if not target.parent.is_dir() or shutil.disk_usage(target.parent).free < SPARE:
            raise OSError(errno.ENOSPC, 'No space left')   # the disk is the problem, not this song
        return 'ffmpeg could not convert it'
    with open(target, 'rb+') as file:
        _to_disk(file)
    return None
