"""Playlist files (songfile.py): every format other programs write, and our own CSV read back.

Run from the project folder:  python -m unittest discover tests
"""
import json
import plistlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import songfile  # noqa: E402
from platforms import text  # noqa: E402


class Read(unittest.TestCase):
    def songs(self, name, data, number=0):
        """[(artists, title, seconds, isrc)] after the way through the song field."""
        data = data if isinstance(data, bytes) else data.encode()
        found = songfile.read(name, data)[number]
        tracks = text.read_playlist(found['text'])[1]
        self.assertEqual(found['songs'], len(tracks))
        return [(', '.join(t['artists']), t['title'], t['duration_ms'] // 1000, t.get('isrc')) for t in tracks]

    def test_csv_of_transfer_tools(self):
        sample = ('Playlist,Position,Title,Artists,Album,Duration,ISRC\nRoad trip,1,Bohemian Rhapsody,Queen,Opera,5:55,GBUM71029604\n'
                  'Evening,1,Маяк,Оля Верес,,3:21,\nRoad trip,2,Dreams,Fleetwood Mac,Rumours,4:14,\n')
        self.assertEqual([one['name'] for one in songfile.read('x.csv', sample.encode())], ['Road trip', 'Evening'])
        self.assertEqual(self.songs('x.csv', sample), [('Queen', 'Bohemian Rhapsody', 355, 'GBUM71029604'), ('Fleetwood Mac', 'Dreams', 254, None)])
        self.assertEqual(self.songs('e.csv', '\ufeff"Track Name";"Artist Name(s)";"Duration (ms)"\n"4:44";"JAY-Z";284000\n'), [('JAY-Z', '4:44', 284, None)])
        self.assertEqual(self.songs('t.txt', 'Назва\tВиконавець\tЧас\r\nМаяк\tОля Верес\t3:21\r\n'.encode('utf-16')), [('Оля Верес', 'Маяк', 201, None)])

    def test_columns_and_lines_other_programs_write_differently(self):
        self.assertEqual(self.songs('n.csv', 'Track,Title,Artist,Time\n1,Dreams,Fleetwood Mac,254\n'), [('Fleetwood Mac', 'Dreams', 254, None)])
        self.assertEqual((songfile._length('10800', 'time'), songfile._length('200000', 'time')), (10_800_000, 200_000))   # a 3-hour mix; ms
        self.assertEqual(self.songs('i.txt', 'Name\tArtist\rDreams\tFleetwood Mac\r'.encode('utf-16')), [('Fleetwood Mac', 'Dreams', 0, None)])
        self.assertEqual(self.songs('a.m3u', '50 Cent - In Da Club.mp3\n01 - A - B.mp3\n1-07 C - D.mp3\n12. E - F.mp3\n'
                                    'https://media.example/rest/stream?id=1&t=TOKEN\n#EXTINF:9,G - H\nhttps://media.example/rest/stream?t=TOKEN\n'),
                         [('50 Cent', 'In Da Club', 0, None), ('A', 'B', 0, None), ('C', 'D', 0, None), ('E', 'F', 0, None), ('G', 'H', 9, None)])

    def test_m3u_also_the_way_itunes_writes_it(self):
        self.assertEqual(self.songs('a.m3u8', '#EXTM3U\n#PLAYLIST:Mine\n#EXTINF:245,Song One - The Band\n/m/The Band/01 Song One.m4a\n'
                                    '#EXTINF:100,Artist - Title\nfoo.mp3\nLoose - File.mp3\n'),
                         [('The Band', 'Song One', 245, None), ('Artist', 'Title', 100, None), ('Loose', 'File', 0, None)])
        self.assertEqual(self.songs('old.m3u', '#EXTINF:10,Кино - Группа крови\r\nC:\\m\\a.mp3\r\n'.encode('cp1251')), [('Кино', 'Группа крови', 10, None)])

    def test_xspf_jspf_and_the_music_apps_xml(self):
        xspf = ('<?xml version="1.0"?><playlist version="1" xmlns="http://xspf.org/ns/0/"><title>T</title><trackList><track>'
                '<title>A &amp; B</title><creator>C</creator><duration>61000</duration></track></trackList></playlist>')
        self.assertEqual(self.songs('x.xspf', xspf), [('C', 'A & B', 61, None)])
        self.assertEqual(self.songs('x.jspf', json.dumps({'playlist': {'title': 'J', 'track': [{'title': 'S', 'creator': 'C', 'duration': 5000}]}})),
                         [('C', 'S', 5, None)])
        library = {'Tracks': {'7': {'Track ID': 7, 'Name': 'One', 'Artist': 'A', 'Total Time': 200000},
                              '8': {'Track ID': 8, 'Name': 'Talk', 'Artist': 'B', 'Podcast': True}},
                   'Playlists': [{'Name': 'Library', 'Master': True, 'Playlist Items': [{'Track ID': 7}]},
                                 {'Name': 'Mine', 'Playlist Items': [{'Track ID': 7}, {'Track ID': 8}, {'Track ID': 9}]}]}
        self.assertEqual([one['name'] for one in songfile.read('Library.xml', plistlib.dumps(library))], ['Mine'])
        self.assertEqual(self.songs('Library.xml', plistlib.dumps(library)), [('A', 'One', 200, None)])

    def test_spotify_data_files(self):
        lists = {'playlists': [{'name': 'Road', 'items': [{'track': {'trackName': 'S', 'artistName': '#1 Dads'}}, {'track': None}]},
                               {'name': 'Empty', 'items': []}]}
        self.assertEqual(self.songs('Playlist1.json', json.dumps(lists)), [('1 Dads', 'S', 0, None)])   # "#" would hide the line
        self.assertEqual(self.songs('YourLibrary.json', json.dumps({'tracks': [{'artist': 'A', 'track': 'B'}]})), [('A', 'B', 0, None)])

    def test_files_that_are_no_playlists_say_so(self):
        for name, data in (('a.csv', b'foo,bar\n1,2\n'), ('a.png', b'\x89PNG\r\n\x1a\n\0\0'), ('a.txt', b''), ('a.json', b'{"playlists": 5, "tracks": {"a": 1}}'),
                           ('a.json', b'{"playlist": {"track": "x"}}'), ('a.json', b'[' * 100000), ('a.xml', b'<html><body>x</body></html>'),
                           ('a.xml', b'<plist><dict><key>Tracks</key><array/></dict></plist>'), ('a.xml', b'<plist'), ('letter.txt', b'Dear Ann\nHow are you\n'),
                           ('a.xspf', b'<!DOCTYPE p [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "' + b'&a;' * 50 + b'">]><playlist><title>&b;</title></playlist>')):
            with self.assertRaisesRegex(ValueError, 'no playlists in this file', msg=(name, data[:40])):
                songfile.read(name, data)
        with self.assertRaisesRegex(ValueError, 'only video ids'):
            songfile.read('t.csv', b'Video ID,Playlist Video Creation Timestamp\nabc,2020\n')

    def test_our_own_file_comes_back_the_same(self):
        tracks = [{'title': 'Say, "Hi"', 'artists': ['A', 'Б'], 'duration_ms': 201400, 'isrc': 'USUM71703861'},
                  {'title': '=1+1', 'artists': [], 'duration_ms': 0}]
        written = songfile.to_csv('Моя, перша', tracks)
        self.assertEqual(written.splitlines()[0], 'Playlist,Position,Title,Artists,Album,Duration,ISRC')
        self.assertEqual(songfile.read('x.csv', written.encode())[0]['name'], 'Моя, перша')
        self.assertEqual(self.songs('x.csv', written), [('A, Б', 'Say, "Hi"', 201, 'USUM71703861'), ('', '=1+1', 0, None)])


if __name__ == '__main__':
    unittest.main()
