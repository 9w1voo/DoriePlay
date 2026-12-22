// Every text of the page lives here, so another language is one more object of the same shape.
// The page is live: every sentence here has to be true of the program today (facts checked 20 Dec 2026).
import type { Pose } from './poses'

export const GITHUB = 'https://github.com/9w1voo/DoriePlay'
export const PRIVACY = 'privacy.html'
export const SERVICES = ['Spotify', 'YouTube', 'SoundCloud']

// Each page starts the download by itself (#get) and shows the first start: the programs are not signed yet.
export const DOWNLOADS = [{ name: 'Mac', href: 'mac.html#get' }, { name: 'Windows', href: 'windows.html#get' }]

// said twice (the data stop and the chat), so both always agree with the privacy policy ("In short")
const RUNS = 'Dorie Play runs on your computer and talks to the music services directly.'
const SERVERS = 'Two small Dorie Play servers help find songs and sign in to SoundCloud. They keep no logs.'

export const copy = {
  nav: { how: 'How it works', privacy: 'Privacy', github: 'GitHub' },
  hero: {
    title: ['Move your playlist ', 'anywhere'],
    sub: 'Paste a link, check every match, get your playlist. Nothing is moved blindly.',
    // not the approved line of design/2026-11-16-mascot-copy.md ("Hi! I move playlists between music apps — and check
    // every song."): next to the title and the text under it that said the same thing a third time (Codex, 18 Dec 2026)
    hello: 'Hi! I catch the live cuts and covers that sneak into your playlist.',
  },
  get: 'Download for',
  needs: 'Free for personal use. For Macs with Apple silicon (M1 or newer) and for Windows 10 or 11.',
  level: 'Level',
  levels: [
    {
      pose: 'throw',
      tag: 'Paste',
      title: 'Paste a link',
      text: 'Drop in a playlist link and pick where it should go. You sign in on the service’s own page; Spotify and YouTube also need your own free key, and Spotify gives one only to Premium accounts.',
    },
    {
      pose: 'think',
      tag: 'Review',
      title: 'Review the matches',
      text: 'Song names can fool a search: remixes, live versions, covers. Sure matches are ticked for you; you only look at the doubtful ones.',
    },
    {
      pose: 'celebrate',
      tag: 'Done',
      title: 'Get your playlist',
      text: 'Only the songs you approved go in. Run the same transfer again and it adds only what is missing — no duplicates.',
    },
  ] satisfies { pose: Pose; tag: string; title: string; text: string }[],
  // The invented songs of the app's demo (demo.py) and the playlist of video 1, so all three show the same thing.
  demo: {
    link: 'deezer.com/playlist/road-trip',
    name: 'Road trip',
    song: 'Half Past Never',
    artist: 'The Harbour Lights',
    good: '4:03',
    bad: ['(Live)', '5:31'],
    list: ['Paper Lanterns', 'Half Past Never', 'Slow Orbit'],
  },
  // level 2: the visitor picks between two finds; 5:31 - 4:03 = 1:28
  pick: {
    from: 'In your playlist',
    ask: 'Found two. Which one is it?',
    top: 'Top search result',
    good: 'That’s it. Same song, same length.',
    bad: 'Close. That’s the live cut, 1:28 longer.',
  },
  works: {
    title: 'Works with',
    text: 'In any direction.',
    more: 'Also with your own Navidrome or Jellyfin server and with Audius. Public Deezer playlists can be moved in. Apple Music, TIDAL, Amazon Music and others go through a playlist file.',
  },
  data: {
    title: 'We keep no data about you',
    text: RUNS,
    more: SERVERS,
    points: ['No accounts', 'No analytics', 'No ads'],
    link: 'Read the privacy policy',
  },
  final: { title: 'Ready to move?' },
  footer: 'Dorie Play is independent and not affiliated with Spotify, YouTube, SoundCloud, Deezer or any other service named here.',
  chat: {
    open: 'Ask me',
    title: 'Got a question? Pick one.',
    close: 'Close',
    end: 'Didn’t find your question? The contact address is on the privacy page.',
    faq: [
      ['What does Dorie Play do?', 'It moves a playlist from one music app to another. First it finds every song, then you check the matches, then it makes the new playlist.'],
      ['Which apps does it work with?', 'Spotify, YouTube, SoundCloud and your own Navidrome or Jellyfin server, in any direction. Public Audius playlists can be read; creating playlists there is new and needs your own free key. You can also move public Deezer playlists and plain song lists into them. From Spotify it reads playlists you own or collaborate on. Mixes the services make for you can’t be read.'],
      ['What about Apple Music, TIDAL or Amazon Music?', 'They go through a file. Dorie Play opens playlist files from other apps and saves your playlist as a file. A transfer site, a separate service with its own rules and prices, can bring that file to them.'],
      ['Is it free?', 'Yes, for personal use.'],
      ['How do I get it?', 'Press Download for Mac or Download for Windows on this page. It works on Macs with Apple silicon (M1 or newer) and on Windows 10 or 11. Its demo needs no keys.'],
      ['Why does my computer warn me?', 'Dorie Play isn’t signed by Apple or Microsoft yet, so the first start takes an extra step. The download page shows it. The code is public on GitHub.'],
      ['Do I need keys?', 'For Spotify and YouTube, yes: your own free key. The program shows how to get each one. SoundCloud only asks you to sign in, and public Deezer playlists need nothing. Audius needs a free key only to create playlists, and your own server only your sign-in there.'],
      ['Do I need Spotify Premium?', 'To connect Spotify, yes: the key has to belong to a Premium account. Without one you can still paste the songs of a Spotify playlist as a list and move them somewhere else.'],
      ['Why check every song?', 'Song names can fool a search: remixes, live versions, covers. Sure matches are ticked for you; you only look at the doubtful ones.'],
      ['How long does it take?', 'Every song is searched one by one, so it depends on the playlist. A long one going to YouTube can take several days: YouTube allows about 100 searches a day, and Dorie Play continues where it stopped.'],
      ['Is my data safe?', `${RUNS} ${SERVERS} The song base gets a song’s title, artist and length — you can turn that off. More in the privacy policy.`],
      ['Will it make duplicates?', 'No, when you run the same transfer again: it adds only what is missing. Pasting the link again starts a new transfer and makes a new playlist.'],
      ['Is the new playlist private?', 'On YouTube and SoundCloud, yes. Dorie Play asks Audius for a private one too, but check it there: this part is new. Your own server decides that itself. Spotify makes app-made playlists public; hide it in Spotify: ⋯ → Make private.'],
      ['Some songs weren’t found. Why?', 'Some songs aren’t on the other app. Dorie Play shows them so you can add them by hand or skip them.'],
      ['Does it work on a phone?', 'No. Dorie Play runs on a computer.'],
      ['Is it made by Spotify or YouTube?', 'No. Dorie Play is independent and not affiliated with Spotify, YouTube, SoundCloud or Deezer.'],
      ['Something doesn’t work.', 'Write to us — the address is on the privacy page — or open an issue on GitHub.'],
    ],
  },
}
