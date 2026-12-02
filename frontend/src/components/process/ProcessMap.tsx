import { useMemo } from 'react'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Clock, Flag, GitBranch, Play, User } from 'lucide-react'
import type { Level, ProcessData, ProcessStep, StepMode, StepType } from '@/lib/api'
import { layoutProcess, NODE_W } from '@/lib/layout'
import { cn } from '@/lib/utils'

type StepNode = Node<{ step: ProcessStep; flag?: Level; dimmed?: boolean; mode?: StepMode; ring?: string }, 'step'>

export const MODE_LABEL: Record<StepMode, string> = {
  human: 'Human',
  ai_assisted: 'AI-Assisted',
  automated: 'Automated',
  redesigned: 'Redesigned',
  approval_required: 'Approval Required',
}
export const MODE_BADGE: Record<StepMode, string> = {
  human: 'bg-slate-100 text-slate-700',
  ai_assisted: 'bg-violet-100 text-violet-800',
  automated: 'bg-sky-100 text-sky-800',
  redesigned: 'bg-amber-100 text-amber-800',
  approval_required: 'bg-rose-100 text-rose-800',
}

const FLAG_RING: Record<Level, string> = {
  high: 'ring-4 ring-red-500',
  medium: 'ring-4 ring-orange-400',
  low: 'ring-4 ring-yellow-300',
}

const STYLE: Record<StepType, string> = {
  start: 'border-emerald-400 bg-emerald-50',
  process: 'border-slate-300 bg-white',
  decision: 'border-amber-400 bg-amber-50',
  end: 'border-rose-400 bg-rose-50',
}
const ICON = { start: Play, process: null, decision: GitBranch, end: Flag }

function StepNodeView({ data, selected }: NodeProps<StepNode>) {
  const { step, flag, dimmed, mode, ring } = data
  const Icon = ICON[step.type]
  return (
    <div
      style={{ width: NODE_W }}
      className={cn(
        'rounded-lg border-2 px-3 py-2 text-left shadow-sm',
        STYLE[step.type],
        step.type === 'start' || step.type === 'end' ? 'rounded-full text-center' : '',
        ring ?? (flag && FLAG_RING[flag]),
        selected && !flag && !ring && 'ring-2 ring-indigo-500',
        dimmed && 'opacity-40',
      )}
    >
      <Handle type="target" position={Position.Top} className="!bg-slate-400" />
      <div className="flex items-center gap-1.5 text-sm font-medium text-slate-900">
        {Icon && <Icon className="h-3.5 w-3.5 shrink-0" />}
        <span className="line-clamp-2">{step.name}</span>
      </div>
      {(step.role || step.duration) && (
        <div className="mt-1 flex flex-wrap gap-x-3 text-xs text-slate-600">
          {step.role && (
            <span className="inline-flex items-center gap-1">
              <User className="h-3 w-3" />
              {step.role}
            </span>
          )}
          {step.duration && (
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3 w-3" />
              {step.duration}
            </span>
          )}
        </div>
      )}
      {mode && (
        <span className={cn('mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-medium', MODE_BADGE[mode])}>
          {MODE_LABEL[mode]}
        </span>
      )}
      <Handle type="source" position={Position.Bottom} className="!bg-slate-400" />
    </div>
  )
}

const nodeTypes = { step: StepNodeView }

export default function ProcessMap({
  process,
  selectedId,
  onSelect,
  flagged,
  focusIds,
  modes,
  rings,
  heightClass = 'h-[560px]',
}: {
  process: ProcessData
  selectedId: string | null
  onSelect: (id: string | null) => void
  /** step id -> highest severity of bottlenecks affecting it */
  flagged?: Record<string, Level>
  /** when set, steps not in this list are dimmed */
  focusIds?: string[] | null
  /** step id -> future-state mode, shown as a badge on the node */
  modes?: Record<string, StepMode>
  /** step id -> tailwind ring classes (overrides the severity ring) */
  rings?: Record<string, string>
  heightClass?: string
}) {
  const nodes = useMemo<StepNode[]>(() => {
    const pos = layoutProcess(process)
    return process.steps.map((step) => ({
      id: step.id,
      type: 'step',
      position: pos[step.id] ?? { x: 0, y: 0 },
      data: { step, flag: flagged?.[step.id], dimmed: !!focusIds?.length && !focusIds.includes(step.id), mode: modes?.[step.id], ring: rings?.[step.id] },
      selected: step.id === selectedId,
    }))
  }, [process, selectedId, flagged, focusIds, modes, rings])

  const edges = useMemo<Edge[]>(
    () =>
      process.connections.map((c, i) => ({
        id: `e${i}-${c.source}-${c.target}`,
        source: c.source,
        target: c.target,
        label: c.label ?? undefined,
        markerEnd: { type: MarkerType.ArrowClosed },
        style: { strokeWidth: 1.5 },
        labelBgPadding: [4, 2],
      })),
    [process],
  )

  return (
    <div className={cn(heightClass, 'rounded-lg border border-slate-200 bg-white')}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        nodesConnectable={false}
        nodesDraggable
        fitView
        fitViewOptions={{ padding: 0.2 }}
        minZoom={0.2}
        onNodeClick={(_, n) => onSelect(n.id)}
        onPaneClick={() => onSelect(null)}
      >
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable style={{ width: 110, height: 70 }} />
      </ReactFlow>
    </div>
  )
}
