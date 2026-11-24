import { useEffect, useMemo } from 'react';
import {
  Background, Controls, Handle, Position, ReactFlow, useNodesState, type Edge, type Node, type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { cx } from './ui';

export interface DagTask {
  key: string; title: string; depends_on: string[]; required_capabilities: string[];
  state?: string; optional?: boolean; agent?: string | null;
}

const BORDER: Record<string, string> = {
  SUCCEEDED: 'border-ok', RUNNING: 'border-accent', READY: 'border-accent-dim', RETRYING: 'border-warn',
  FAILED: 'border-err', TIMED_OUT: 'border-err', BLOCKED: 'border-line-strong', CANCELLED: 'border-line-strong',
};

const NODE_W = 224;
const NODE_H = 76;

type TaskNodeData = DagTask & { selected: boolean } & Record<string, unknown>;

function TaskNode({ data }: NodeProps<Node<TaskNodeData>>) {
  const state = data.state;
  return (
    <div className={cx('w-56 rounded-md border-2 bg-elevated px-3 py-2 text-left shadow',
      BORDER[state ?? ''] ?? 'border-line-strong', data.optional && 'border-dashed',
      data.selected && 'ring-2 ring-accent/60', state === 'RUNNING' && 'animate-pulse')}>
      <Handle type="target" position={Position.Left} className="!bg-line-strong" />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-xs text-accent">{data.key}</span>
        {state && <span className="font-mono text-[10px] text-fg-2">{state}</span>}
      </div>
      <div className="mt-0.5 truncate text-xs text-fg" title={data.title}>{data.title}</div>
      <div className="mt-1 truncate text-[10px] text-muted" title={data.required_capabilities.join(', ')}>
        {data.agent ?? data.required_capabilities.join(', ')}{data.optional ? ' · optional' : ''}
      </div>
      <Handle type="source" position={Position.Right} className="!bg-line-strong" />
    </div>
  );
}

const nodeTypes = { task: TaskNode };

/** Columns = longest dependency chain to the task; rows = order within the column. */
function layout(tasks: DagTask[]): Map<string, { x: number; y: number }> {
  const byKey = new Map(tasks.map((t) => [t.key, t]));
  const depth = new Map<string, number>();
  const visit = (k: string, seen = new Set<string>()): number => {
    if (depth.has(k)) return depth.get(k)!;
    if (seen.has(k)) return 0; // cycle guard (plans are validated, but stay safe)
    seen.add(k);
    const deps = byKey.get(k)?.depends_on.filter((d) => byKey.has(d)) ?? [];
    const d = deps.length ? Math.max(...deps.map((x) => visit(x, seen))) + 1 : 0;
    depth.set(k, d);
    return d;
  };
  tasks.forEach((t) => visit(t.key));
  const rows = new Map<number, number>();
  const pos = new Map<string, { x: number; y: number }>();
  for (const t of tasks) {
    const d = depth.get(t.key) ?? 0;
    const r = rows.get(d) ?? 0;
    rows.set(d, r + 1);
    pos.set(t.key, { x: d * 280, y: r * 110 });
  }
  return pos;
}

export function Dag({ tasks, selected, onSelect, height = 420 }: {
  tasks: DagTask[]; selected?: string | null; onSelect?: (key: string) => void; height?: number;
}) {
  const { nextNodes, edges } = useMemo(() => {
    const pos = layout(tasks);
    const nextNodes: Node<TaskNodeData>[] = tasks.map((t) => ({
      id: t.key, type: 'task', position: pos.get(t.key)!, data: { ...t, selected: t.key === selected },
      draggable: false,
      // Known card size (w-56 ≈ 224 px): React Flow renders the node immediately instead of waiting
      // for a measurement, then refines it when its ResizeObserver reports.
      initialWidth: NODE_W, initialHeight: NODE_H,
    }));
    const edges: Edge[] = tasks.flatMap((t) => t.depends_on.map((d) => ({
      id: `${d}->${t.key}`, source: d, target: t.key, animated: t.state === 'RUNNING',
      style: { stroke: 'var(--color-line-strong)', strokeWidth: 1.5 },
    })));
    return { nextNodes, edges };
  }, [tasks, selected]);

  // Keep nodes in React Flow's state so its measurement changes are applied, and carry any measured
  // size over when task states refresh (only when one exists: never write `measured: undefined`).
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<TaskNodeData>>(nextNodes);
  useEffect(() => {
    setNodes((prev) => {
      const measured = new Map(prev.map((n) => [n.id, n.measured]));
      return nextNodes.map((n) => {
        const m = measured.get(n.id);
        return m ? { ...n, measured: m } : n;
      });
    });
  }, [nextNodes, setNodes]);

  return (
    <div style={{ height }} className="rounded-md border border-line bg-bg">
      <ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }}
        nodesConnectable={false} onNodeClick={(_, n) => onSelect?.(n.id)} proOptions={{ hideAttribution: true }}
        colorMode="dark" minZoom={0.3}>
        <Background gap={20} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
