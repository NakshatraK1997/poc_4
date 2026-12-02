import type { ProcessData } from '@/lib/api'

export const NODE_W = 220
export const NODE_H = 96
const GAP_X = 70
const GAP_Y = 80

/** Simple layered (top-to-bottom) layout. Back edges (loops) are ignored when ranking. */
export function layoutProcess(p: ProcessData): Record<string, { x: number; y: number }> {
  const ids = p.steps.map((s) => s.id)
  const order = new Map(ids.map((id, i) => [id, i]))
  const out = new Map<string, string[]>(ids.map((id) => [id, []]))
  for (const c of p.connections) out.get(c.source)?.push(c.target)

  // DFS from the start (then any unvisited step) to find back edges.
  const state = new Map<string, 1 | 2>()
  const back = new Set<string>()
  const visit = (id: string) => {
    state.set(id, 1)
    for (const t of out.get(id) ?? []) {
      if (state.get(t) === 1) back.add(`${id}>${t}`)
      else if (!state.has(t)) visit(t)
    }
    state.set(id, 2)
  }
  for (const id of [p.start_step_id, ...ids]) if (!state.has(id)) visit(id)

  // Longest-path ranking over the remaining DAG.
  const rank = new Map<string, number>(ids.map((id) => [id, 0]))
  const dag = p.connections.filter((c) => !back.has(`${c.source}>${c.target}`))
  for (let i = 0; i < ids.length; i++) {
    let changed = false
    for (const c of dag) {
      const r = (rank.get(c.source) ?? 0) + 1
      if (r > (rank.get(c.target) ?? 0)) {
        rank.set(c.target, r)
        changed = true
      }
    }
    if (!changed) break
  }

  const layers = new Map<number, string[]>()
  for (const id of ids) {
    const r = rank.get(id) ?? 0
    layers.set(r, [...(layers.get(r) ?? []), id])
  }
  const widest = Math.max(...[...layers.values()].map((l) => l.length))
  const pos: Record<string, { x: number; y: number }> = {}
  for (const [r, layer] of layers) {
    layer.sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0))
    const offset = ((widest - layer.length) * (NODE_W + GAP_X)) / 2
    layer.forEach((id, i) => {
      pos[id] = { x: offset + i * (NODE_W + GAP_X), y: r * (NODE_H + GAP_Y) }
    })
  }
  return pos
}
