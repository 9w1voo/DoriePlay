import { useEffect, useMemo, useState } from 'react'
import { PAL, POSES, type Pose, SIZE } from './poses'

// One frame -> runs of equal colour, one rect per run.
function rects(frame: string) {
  const out: { x: number; y: number; w: number; fill: string }[] = []
  frame.split('|').forEach((row, y) => {
    for (let x = 0; x < row.length; ) {
      let end = x + 1
      while (end < row.length && row[end] === row[x]) end += 1
      if (PAL[row[x]]) out.push({ x, y, w: end - x, fill: PAL[row[x]] })
      x = end
    }
  })
  return out
}

// The frame is picked by the clock, as in web/mascot.js, so a change of pose never waits for a timer to run out.
function frameAt(ms: readonly number[], now: number) {
  let left = now % ms.reduce((a, b) => a + b, 0)
  return Math.max(0, ms.findIndex((m) => (left -= m) < 0))
}

export function Mascot({ pose, className = '' }: { pose: Pose; className?: string }) {
  const { ms, hop, frames } = POSES[pose]
  const [index, setIndex] = useState(0)
  useEffect(() => {
    setIndex(0)
    if (ms.length < 2 || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const id = setInterval(() => setIndex(frameAt(ms, performance.now())), 50)
    return () => clearInterval(id)
  }, [ms])
  const drawn = useMemo(() => frames.map(rects), [frames])
  return (
    <svg className={`mascot ${hop ? 'hop' : ''} ${className}`} viewBox={`0 0 ${SIZE[0]} ${SIZE[1]}`} shapeRendering="crispEdges" aria-hidden="true">
      {(drawn[index] ?? drawn[0]).map((r) => (
        // 1.03: a hair of overlap, so no seam shows between rows at any zoom
        <rect key={`${r.x}-${r.y}`} x={r.x} y={r.y} width={r.w} height={1.03} fill={r.fill} />
      ))}
    </svg>
  )
}
