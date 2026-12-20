import { useGSAP } from '@gsap/react'
import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import 'lenis/dist/lenis.css'
import { type LenisRef, ReactLenis, useLenis } from 'lenis/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { copy, DOWNLOADS, GITHUB, PRIVACY, SERVICES } from './copy'
import { Mascot } from './Mascot'
import type { Pose } from './poses'
import './site.css'

gsap.registerPlugin(ScrollTrigger, useGSAP)

// Lenis moves on GSAP's clock (one driver), and ScrollTrigger reads Lenis's scroll.
function SmoothScroll() {
  const ref = useRef<LenisRef>(null)
  useEffect(() => {
    const update = (time: number) => ref.current?.lenis?.raf(time * 1000)
    gsap.ticker.add(update)
    gsap.ticker.lagSmoothing(0)
    return () => gsap.ticker.remove(update)
  }, [])
  return (
    <ReactLenis root options={{ autoRaf: false, anchors: true }} ref={ref}>
      <ScrollTriggerSync />
    </ReactLenis>
  )
}

function ScrollTriggerSync() {
  useLenis(ScrollTrigger.update)
  return null
}

// Small icons on an 8 x 8 grid, drawn as squares like the mascot: [x, y, width] per run.
const ICONS = {
  tick: [[7, 1, 1], [6, 2, 2], [0, 3, 1], [5, 3, 2], [0, 4, 2], [4, 4, 2], [1, 5, 4], [2, 6, 2]],
  cross: [[0, 1, 2], [6, 1, 2], [1, 2, 2], [5, 2, 2], [2, 3, 4], [2, 4, 4], [1, 5, 2], [5, 5, 2], [0, 6, 2], [6, 6, 2]],
}
const Icon = ({ name }: { name: keyof typeof ICONS }) => (
  <svg className="icon" viewBox="0 0 8 8" shapeRendering="crispEdges" aria-hidden="true">
    {ICONS[name].map(([x, y, w]) => <rect key={`${x}-${y}`} x={x} y={y} width={w} height={1} fill="currentColor" />)}
  </svg>
)

// Platforms with a download become buttons; the rest are one quiet line.
function Platforms() {
  const ready = DOWNLOADS.filter((d) => d.href)
  const soon = DOWNLOADS.filter((d) => !d.href).map((d) => d.name)
  return (
    <>
      {ready.length > 0 && (
        <ul className="downloads">
          {ready.map(({ name, href }) => <li key={name}><a className="btn" href={href}>{name}</a></li>)}
        </ul>
      )}
      {soon.length > 0 && <p className="soon">{copy.soon} {new Intl.ListFormat('en').format(soon)}. {copy.today[0]} <a href={GITHUB}>{copy.today[1]}</a>.</p>}
    </>
  )
}

type Pick = 'good' | 'bad' | null

// Level 2 is the product in one click: two finds for one song, and the first one is the wrong cut.
function PickArt({ pick, onPick }: { pick: Pick; onPick: (pick: Pick) => void }) {
  const d = copy.demo
  const finds = [
    { kind: 'bad', title: `${d.song} ${d.bad[0]}`, note: copy.pick.top, time: d.bad[1] },
    { kind: 'good', title: d.song, note: d.artist, time: d.good },
  ] as const
  return (
    <div className="card">
      <p className="label">{copy.pick.from}</p>
      <p className="row"><span>{d.song}<small>{d.artist}</small></span><b>{d.good}</b></p>
      <p className="label" aria-live="polite">{pick ? copy.pick[pick] : copy.pick.ask}</p>
      {finds.map(({ kind, title, note, time }) => (
        <button type="button" className={`row find ${kind}`} key={kind} aria-pressed={pick === kind} onClick={() => onPick(kind)}>
          <i className="check">{pick === kind && <Icon name={kind === 'good' ? 'tick' : 'cross'} />}</i>
          <span>{title}<small>{note}</small></span>
          <b>{time}</b>
        </button>
      ))}
    </div>
  )
}

function PasteArt() {
  return (
    <div className="card">
      <p className="field">{copy.demo.link}</p>
      <p className="chips">{SERVICES.map((s, i) => <span key={s} className={i === 2 ? 'on' : ''}>{s}</span>)}</p>
    </div>
  )
}

function DoneArt() {
  return (
    <div className="card">
      <p className="list-name">{copy.demo.name}</p>
      {copy.demo.list.map((song) => <p className="row" key={song}><i className="check on"><Icon name="tick" /></i><span>{song}</span></p>)}
    </div>
  )
}

function Stop({ tag, title, children }: { tag?: string; title: string; children: ReactNode }) {
  return (
    <section className="stop">
      {tag && <p className="tag">{tag}</p>}
      <h2>{title}</h2>
      {children}
    </section>
  )
}

function Chat() {
  const dialog = useRef<HTMLDialogElement>(null)
  const lenis = useLenis()
  return (
    <>
      <button className="ask" type="button" onClick={() => { dialog.current?.showModal(); lenis?.stop() }}>
        <Mascot pose="stand" />{copy.chat.open}
      </button>
      {/* a click on the backdrop lands on the dialog itself */}
      <dialog className="chat" ref={dialog} data-lenis-prevent onClose={() => lenis?.start()} onClick={(e) => e.target === dialog.current && dialog.current.close()}>
        <div className="chat-body">
          <form method="dialog" className="chat-head">
            <h2>{copy.chat.title}</h2>
            <button aria-label={copy.chat.close}><Icon name="cross" /></button>
          </form>
          {copy.chat.faq.map(([question, answer]) => (
            <details name="faq" key={question}>
              <summary>{question}</summary>
              <p>{answer}</p>
            </details>
          ))}
          <p className="chat-end">{copy.chat.end} <a href={PRIVACY}>{copy.nav.privacy}</a> · <a href={GITHUB}>{copy.nav.github}</a></p>
        </div>
      </dialog>
    </>
  )
}

// The mascot's pose at each stop of the path, in page order: three levels, the services, the data.
const POSES: Pose[] = [...copy.levels.map((level) => level.pose), 'point_right', 'thumbs_up']

export function App() {
  const root = useRef<HTMLDivElement>(null)
  const [active, setActive] = useState(0)
  const [pick, setPick] = useState<Pick>(null)
  // at level 2 he answers the visitor's pick; everywhere else the scroll decides
  const pose: Pose = active === 1 && pick ? (pick === 'good' ? 'thumbs_up' : 'shrug') : POSES[active]

  useGSAP(() => {
    // A stop is the current one from the moment its top is at 40% of the screen: its heading is then reaching
    // the walker's feet (60%).
    gsap.utils.toArray<HTMLElement>('.stop').forEach((el, index) => ScrollTrigger.create({
      trigger: el,
      start: 'top 40%',
      end: 'bottom 40%',
      onToggle: (self) => self.isActive && setActive(index),
    }))
    // One mascot at a time: he appears when the hero's mascot has left and goes before the last one comes.
    ScrollTrigger.create({ trigger: '.stage', start: 'top 15%', end: 'bottom 85%', toggleClass: { targets: '.walker, .hud', className: 'on' } })
    // phones: "Ask me" waits until the first screen is gone; beside the three services it read as a fourth one
    const ask = root.current!.querySelector('.ask')!
    ScrollTrigger.create({ trigger: '.hero', start: 'bottom 70%', onEnter: () => ask.classList.add('on'), onLeaveBack: () => ask.classList.remove('on') })
    gsap.matchMedia().add('(prefers-reduced-motion: no-preference)', () => {
      gsap.fromTo('.trail', { scaleY: 0 }, { scaleY: 1, ease: 'none', scrollTrigger: { trigger: '.stage', start: 'top 60%', end: 'bottom 60%', scrub: true } })
    })
    document.fonts.ready.then(() => ScrollTrigger.refresh())
  }, { scope: root })

  return (
    <div ref={root}>
      <SmoothScroll />
      <header className="wrap top">
        <a className="brand" href="./"><img src="logo.svg" alt="" width="40" height="40" />Dorie Play</a>
        <nav>
          <a href="#how">{copy.nav.how}</a>
          <a href={PRIVACY}>{copy.nav.privacy}</a>
          <a href={GITHUB}>{copy.nav.github}</a>
        </nav>
      </header>

      <main>
        <section className="wrap hero">
          <div>
            <h1>{copy.hero.title[0]}<em>{copy.hero.title[1]}</em></h1>
            <p className="sub">{copy.hero.sub}</p>
            <a className="btn" href="#how">{copy.hero.how}</a>
            <Platforms />
          </div>
          <div className="scene">
            <p className="bubble">{copy.hero.hello}</p>
            <span className="box">{SERVICES[0]}</span>
            <Mascot pose="wave" />
            <span className="box b2">{SERVICES[1]}</span>
            <i className="path" />
            <span className="box b3">{SERVICES[2]}</span>
          </div>
        </section>

        <div className="wrap stage" id="how">
          {/* phones: he rides in a bar on top; wide screens: he walks the path on the left */}
          <div className="hud" aria-hidden="true">
            <Mascot pose={pose} />
            <span className="pips">{POSES.map((_, index) => <i key={index} className={index <= active ? 'on' : ''} />)}</span>
          </div>
          <div className="rail" aria-hidden="true">
            <i className="trail" />
            <div className="walker"><Mascot pose={pose} /></div>
          </div>
          <div>
            {copy.levels.map((level, index) => (
              <Stop key={level.tag} tag={`${copy.level} ${index + 1} · ${level.tag}`} title={level.title}>
                <p className="text">{level.text}</p>
                {[<PasteArt />, <PickArt pick={pick} onPick={setPick} />, <DoneArt />][index]}
              </Stop>
            ))}
            <Stop title={copy.works.title}>
              <p className="text">{copy.works.text} {copy.works.more}</p>
              <p className="boxes side">{SERVICES.map((s, i) => <span key={s} className={`box b${i + 1}`}>{s}</span>)}</p>
            </Stop>
            <Stop title={copy.data.title}>
              <p className="text">{copy.data.text}</p>
              <p className="text">{copy.data.more} <a href={PRIVACY}>{copy.data.link}</a></p>
              <div className="card">{copy.data.points.map((point) => <p className="row" key={point}><i className="check on"><Icon name="tick" /></i><span>{point}</span></p>)}</div>
            </Stop>
          </div>
        </div>

        <section className="wrap final">
          <Mascot pose="celebrate" />
          <h2>{copy.final.title}</h2>
          <p className="text">{copy.final.text}</p>
          <Platforms />
        </section>
      </main>

      <footer className="wrap">
        <p>{copy.footer}</p>
        <p><a href={PRIVACY}>{copy.nav.privacy}</a> · <a href={GITHUB}>{copy.nav.github}</a></p>
      </footer>
      <Chat />
    </div>
  )
}
