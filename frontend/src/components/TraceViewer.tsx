import React from 'react';

export interface TraceNode {
  id: string;
  type: 'usuario' | 'razonamiento' | 'llamada_a_tool' | 'tool_result' | 'error' | 'reintento' | 'workflow' | 'resumen';
  label: string;
  status: 'success' | 'error' | 'retry' | 'unknown';
  timestamp: number | string;
  source: string;
  details?: Record<string, any>;
  x?: number;
  y?: number;
}

export interface TraceEdge {
  from: string;
  to: string;
  durationMs?: number;
}

interface TraceViewerProps {
  nodes: TraceNode[];
  edges: TraceEdge[];
  onNodeClick: (node: TraceNode) => void;
}

const TraceViewer: React.FC<TraceViewerProps> = ({ nodes, edges, onNodeClick }) => {
  const nodeWidth = 320;
  const nodeHeight = 65;
  const verticalSpacing = 95;
  const horizontalGap = 24;
  const paddingX = 20;
  const startY = 20;
  const containerPadding = 32;

  const containerRef = React.useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = React.useState(0);

  React.useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    // Store the content-box width (clientWidth minus padding), the
    // same measure ResizeObserver reports as contentRect.width.
    setContainerWidth(element.clientWidth - containerPadding);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width) setContainerWidth(width);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [nodes]);

  type PositionedNode = TraceNode & { x: number; y: number; centerX: number };

  /**
   * Lay nodes out in rows grouped by (turn, step), wrapping parallels.
   *
   * Nodes of one step that carry different substeps ran in parallel.
   * They are placed side by side only up to the number of columns
   * that fit the measured diagram width; any remaining siblings wrap
   * onto the next row (flex-wrap style), so 20 parallel results take
   * 10 rows of 2 instead of one 6400px row. Growth is vertical only
   * and the diagram container scrolls vertically. Parts of a single
   * assistant row share a substep and stay stacked in their own rows.
   * Nodes without a step (user, summaries) are singleton rows.
   */
  const calculatePositions = (allNodes: TraceNode[], measuredWidth: number) => {
    // measuredWidth is the container content-box width. The SVG width
    // is derived from it and never exceeds it (except on screens
    // narrower than one node), so the diagram never scrolls sideways.
    const viewportWidth = measuredWidth > 0 ? measuredWidth : 900;
    const fitColumns = Math.max(
      1,
      Math.floor(
        (viewportWidth - paddingX * 2 + horizontalGap) / (nodeWidth + horizontalGap),
      ),
    );
    const totalWidth =
      paddingX * 2 + fitColumns * nodeWidth + (fitColumns - 1) * horizontalGap;

    const rowOf = new Map<string, number>();
    const laneOf = new Map<string, number>();
    const rowColumns = new Map<number, number>();

    const groups: TraceNode[][] = [];
    const groupByKey = new Map<string, TraceNode[]>();
    allNodes.forEach((node) => {
      const details = node.details ?? {};
      const key =
        details.step !== null && details.step !== undefined
          ? `step-${details.turn_number ?? ''}-${details.step}`
          : `single-${node.id}`;
      let group = groupByKey.get(key);
      if (!group) {
        group = [];
        groupByKey.set(key, group);
        groups.push(group);
      }
      group.push(node);
    });

    const placeRow = (rowNodes: TraceNode[], row: number) => {
      rowNodes.forEach((node, lane) => {
        rowOf.set(node.id, row);
        laneOf.set(node.id, lane);
      });
      rowColumns.set(row, rowNodes.length);
    };

    const placeWrapped = (siblings: TraceNode[], startRow: number) => {
      let row = startRow;
      for (let i = 0; i < siblings.length; i += fitColumns) {
        placeRow(siblings.slice(i, i + fitColumns), row);
        row += 1;
      }
      return row;
    };

    let nextRow = 0;
    groups.forEach((group) => {
      const isWorkflow = group.some((node) => node.source === 'workflow_runs');
      if (isWorkflow) {
        const lanes: TraceNode[][] = [];
        const laneBySubstep = new Map<string, number>();
        group.forEach((node) => {
          const substep = String(node.details?.substep ?? '');
          if (!laneBySubstep.has(substep)) {
            laneBySubstep.set(substep, lanes.length);
            lanes.push([]);
          }
          lanes[laneBySubstep.get(substep) ?? 0].push(node);
        });
        for (let bandStart = 0; bandStart < lanes.length; bandStart += fitColumns) {
          const band = lanes.slice(bandStart, bandStart + fitColumns);
          const bandHeight = Math.max(1, ...band.map((lane) => lane.length));
          band.forEach((laneNodes, lane) => {
            laneNodes.forEach((node, within) => {
              rowOf.set(node.id, nextRow + within);
              laneOf.set(node.id, lane);
            });
          });
          for (let row = 0; row < bandHeight; row += 1) {
            rowColumns.set(nextRow + row, band.length);
          }
          nextRow += bandHeight;
        }
        return;
      }

      if (group.length === 1) {
        placeRow(group, nextRow);
        nextRow += 1;
        return;
      }

      const firstSubstep = group[0].details?.substep;
      const pre = group.filter((node) => node.details?.substep === firstSubstep);
      const results = group.filter((node) => node.details?.substep !== firstSubstep);

      let index = 0;
      while (index < pre.length) {
        if (pre[index].type === 'llamada_a_tool') {
          let end = index;
          while (end < pre.length && pre[end].type === 'llamada_a_tool') {
            end += 1;
          }
          nextRow = placeWrapped(pre.slice(index, end), nextRow);
          index = end;
        } else {
          placeRow([pre[index]], nextRow);
          nextRow += 1;
          index += 1;
        }
      }

      if (results.length > 0) {
        nextRow = placeWrapped(results, nextRow);
      }
    });

    const totalHeight = nextRow * verticalSpacing + 100;

    const nodeMap = new Map<string, PositionedNode>();
    allNodes.forEach((node) => {
      const row = rowOf.get(node.id) ?? 0;
      const lane = laneOf.get(node.id) ?? 0;
      const columns = rowColumns.get(row) ?? 1;
      const rowWidth = columns * nodeWidth + (columns - 1) * horizontalGap;
      const x = (totalWidth - rowWidth) / 2 + lane * (nodeWidth + horizontalGap);
      nodeMap.set(node.id, {
        ...node,
        x,
        y: startY + row * verticalSpacing,
        centerX: x + nodeWidth / 2,
      });
    });

    return { nodeMap, totalWidth, totalHeight };
  };

  const { nodeMap, totalWidth, totalHeight } = React.useMemo(
    () => calculatePositions(nodes ?? [], containerWidth),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [nodes, containerWidth],
  );

  const getNodeStyle = (node: TraceNode) => {
    let fill = '#ffffff';
    let stroke = '#333333';
    let rx = 6;
    let ry = 6;

    switch (node.type) {
      case 'usuario':
        fill = '#e7f1ff';
        stroke = '#007bff';
        break;
      case 'razonamiento':
        fill = '#f8f9fa';
        stroke = '#495057';
        break;
      case 'llamada_a_tool':
      case 'tool_result':
        fill = '#e2e3e5';
        stroke = '#383d41';
        break;
      case 'error':
        fill = '#f8d7da';
        stroke = '#dc3545';
        break;
      case 'reintento':
        fill = '#fff3cd';
        stroke = '#ffc107';
        break;
      case 'resumen':
        fill = '#f3e8ff';
        stroke = '#7c3aed';
        break;
      default:
        fill = '#f8f9fa';
        stroke = '#6c757d';
        break;
    }

    return { fill, stroke, rx, ry };
  };

  const renderEdge = (edge: TraceEdge) => {
    const fromNode = nodeMap.get(edge.from);
    const toNode = nodeMap.get(edge.to);

    if (!fromNode || !toNode) return null;

    return (
      <line
        key={`${edge.from}-${edge.to}`}
        x1={fromNode.centerX}
        y1={fromNode.y + nodeHeight}
        x2={toNode.centerX}
        y2={toNode.y}
        stroke="#495057"
        strokeWidth="2"
        markerEnd="url(#arrowhead)"
        className="flow-edge"
      />
    );
  };

  if (!nodes || nodes.length === 0) {
    return (
      <div className="flex items-center justify-center h-full text-gray-500 font-medium text-sm p-8 bg-gray-50 rounded border border-dashed border-gray-300 w-full">
        Elija una sesión para verificar su traza
      </div>
    );
  }

  return (
    <div ref={containerRef} className="trace-viewer-container overflow-auto w-full h-full min-w-0 min-h-0 p-4 bg-gray-50 rounded">
      <svg width={totalWidth} height={totalHeight} viewBox={`0 0 ${totalWidth} ${totalHeight}`} className="bg-white shadow rounded border block mx-auto">
        <defs>
          <marker id="arrowhead" markerWidth="10" markerHeight="7" refX="7" refY="3.5" orient="auto">
            <polygon points="0 0, 10 3.5, 0 7" fill="#495057" />
          </marker>
        </defs>

        {edges.map(renderEdge)}

        {nodes.map((node) => {
          const positioned = nodeMap.get(node.id);
          const x = positioned?.x ?? paddingX;
          const y = positioned?.y ?? 50;
          const nodeCenterX = positioned?.centerX ?? x + nodeWidth / 2;
          const { fill, stroke, rx, ry } = getNodeStyle(node);

          const isUser = node.type === 'usuario';
          const tokens = node.details?.total_tokens;
          const time = node.details?.total_time;
          const label =
            node.type === 'tool_result' && node.details?.tool_name
              ? node.label.replace('[Tool]', `[${node.details.tool_name}]`)
              : node.label;

          return (
            <g key={node.id} onClick={() => onNodeClick(node)} className="cursor-pointer hover:opacity-90 transition-opacity">
              {isUser ? (
                <ellipse
                  cx={nodeCenterX}
                  cy={y + nodeHeight / 2}
                  rx={nodeWidth / 2}
                  ry={nodeHeight / 2}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth="2"
                />
              ) : (
                <rect
                  x={x}
                  y={y}
                  width={nodeWidth}
                  height={nodeHeight}
                  rx={rx}
                  ry={ry}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth="2"
                />
              )}
              <text
                x={nodeCenterX}
                y={y + 24}
                textAnchor="middle"
                fontSize="13"
                fontWeight="600"
                fill="#212529"
              >
                {label}
              </text>
              {(tokens !== undefined || time !== undefined) && (
                <text
                  x={nodeCenterX}
                  y={y + 44}
                  textAnchor="middle"
                  fontSize="10"
                  fill="#6c757d"
                >
                  {tokens !== undefined ? `Tokens: ${tokens}` : ''} {time !== undefined ? `| Latencia: ${time}s` : ''}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
};

export default TraceViewer;
