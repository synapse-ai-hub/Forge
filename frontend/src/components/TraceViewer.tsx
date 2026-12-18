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
  if (!nodes || nodes.length === 0) {
    return (
      <div className="flex items-center justify-center h-full text-gray-500 font-medium text-sm p-8 bg-gray-50 rounded border border-dashed border-gray-300 w-full">
        Elija una sesión para verificar su traza
      </div>
    );
  }

  const nodeWidth = 320;
  const nodeHeight = 65;
  const verticalSpacing = 95;
  const startY = 20;
  const centerX = 250;

  const calculatePositions = (nodes: TraceNode[]) => {
    const nodeMap = new Map<string, TraceNode & { x: number; y: number }>();
    nodes.forEach((node, index) => {
      const positionedNode = {
        ...node,
        x: centerX - nodeWidth / 2,
        y: startY + index * verticalSpacing,
      };
      nodeMap.set(node.id, positionedNode);
    });
    return nodeMap;
  };

  const nodeMap = React.useMemo(() => calculatePositions(nodes), [nodes]);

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

    const x = centerX;
    const y1 = fromNode.y + nodeHeight;
    const y2 = toNode.y;

    return (
      <line
        key={`${edge.from}-${edge.to}`}
        x1={x}
        y1={y1}
        x2={x}
        y2={y2}
        stroke="#495057"
        strokeWidth="2"
        markerEnd="url(#arrowhead)"
        className="flow-edge"
      />
    );
  };

  const totalHeight = nodes.length * verticalSpacing + 100;

  return (
    <div className="trace-viewer-container overflow-y-auto w-full h-full flex justify-center items-start p-4 bg-gray-50 rounded">
      <svg width="500" height={totalHeight} viewBox={`0 0 500 ${totalHeight}`} className="bg-white shadow rounded border">
        <defs>
          <marker id="arrowhead" markerWidth="10" markerHeight="7" refX="7" refY="3.5" orient="auto">
            <polygon points="0 0, 10 3.5, 0 7" fill="#495057" />
          </marker>
        </defs>

        {edges.map(renderEdge)}

        {nodes.map((node) => {
          const positioned = nodeMap.get(node.id) || node;
          const x = positioned.x ?? (centerX - nodeWidth / 2);
          const y = positioned.y ?? 50;
          const { fill, stroke, rx, ry } = getNodeStyle(node);
          
          const isUser = node.type === 'usuario';
          const tokens = node.details?.total_tokens;
          const time = node.details?.total_time;

          return (
            <g key={node.id} onClick={() => onNodeClick(node)} className="cursor-pointer hover:opacity-90 transition-opacity">
              {isUser ? (
                <ellipse
                  cx={centerX}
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
                x={centerX}
                y={y + 24}
                textAnchor="middle"
                fontSize="13"
                fontWeight="600"
                fill="#212529"
              >
                {node.label}
              </text>
              {(tokens !== undefined || time !== undefined) && (
                <text
                  x={centerX}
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
