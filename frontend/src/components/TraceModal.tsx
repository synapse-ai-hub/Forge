import React, { useState, useCallback, useEffect } from 'react';
import TraceFilters, { FilterState } from './TraceFilters';
import TraceViewer, { TraceNode } from './TraceViewer';

/**
 * Decode a stored JSON value for display.
 *
 * Tool calls/results are persisted with JSON-escaped sequences (e.g. `\u00f3`);
 * parsing and re-stringifying renders the real characters and pretty-prints.
 * Non-JSON text is returned untouched.
 *
 * @param value - Stored value (JSON string, object or plain text).
 * @returns Display-ready string.
 */
function formatStoredJson(value: unknown): string {
  if (typeof value !== 'string') {
    try {
      return JSON.stringify(value, null, 2);
    } catch {
      return String(value);
    }
  }
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}

/**
 * TraceModal component serves as the container for displaying trace metrics and graphs in a dedicated modal.
 */
export function TraceModal({ onClose }: { onClose: () => void }) {
  const [filters, setFilters] = useState<FilterState>({ sessionId: null, creatorId: null, runId: null });
  const [graphData, setGraphData] = useState<any>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<TraceNode | null>(null);

  /**
   * Fetches the graph data from the backend API based on current filters.
   */
  const fetchGraphData = useCallback(async (currentFilters: FilterState) => {
    if (!currentFilters.sessionId && !currentFilters.creatorId && !currentFilters.runId) {
      setGraphData({ nodes: [], edges: [] });
      return;
    }

    setIsLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (currentFilters.sessionId) params.append('session_id', currentFilters.sessionId);
      if (currentFilters.creatorId) params.append('creator_id', currentFilters.creatorId);
      if (currentFilters.runId) params.append('run_id', currentFilters.runId);

      const response = await fetch(`/api/metrics/traces/graph?${params.toString()}`, {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
        },
      });

      if (!response.ok) {
        throw new Error(`HTTP error! Status: ${response.status}`);
      }

      const data = await response.json();
      
      if (data.status === 'success' && data.data) {
        setGraphData(data.data);
      } else {
        throw new Error(data.message || 'Failed to retrieve graph data.');
      }

    } catch (err: any) {
      console.error("Error fetching trace graph:", err);
      setError(err.message || "Could not connect to the trace service.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchGraphData(filters);
  }, [filters, fetchGraphData]);

  const handleFilterChange = useCallback((newFilters: FilterState) => {
    setFilters(newFilters);
  }, []);

  const handleNodeClick = useCallback((node: TraceNode) => {
    setSelectedNode(node);
  }, []);

  const hasFilter = Boolean(filters.sessionId || filters.creatorId || filters.runId);

  return (
    <div className="flex flex-col h-full min-h-0 gap-4 relative">
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] gap-4 flex-1 min-h-0 min-w-0 overflow-hidden">
        <div className="min-w-0 min-h-0 border-r pr-4">
          <TraceFilters onFilterChange={handleFilterChange} currentFilters={filters} />
        </div>

        <div className="min-w-0 min-h-0 relative flex flex-col overflow-hidden">
          {isLoading && <div className="absolute inset-0 bg-white/80 flex items-center justify-center z-10">Cargando grafo de trazas...</div>}
          {error && <div className="text-red-500 p-4 bg-red-50 rounded">Error: {error}</div>}
          
          {!hasFilter && !isLoading && (
            <div className="text-gray-500 font-medium text-base text-center p-8 bg-gray-50 rounded border border-dashed border-gray-300">
              Elija una sesión para verificar su traza
            </div>
          )}

          {hasFilter && graphData && (
            <div className="w-full flex-1 min-w-0 min-h-0 flex flex-col">
              <TraceViewer 
                nodes={graphData.nodes} 
                edges={graphData.edges} 
                onNodeClick={handleNodeClick} 
              />
            </div>
          )}
        </div>
      </div>

      {/* Node Detail Modal / Drawer */}
      {selectedNode && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl p-6 w-[600px] max-w-full relative flex flex-col gap-4 max-h-[90vh] overflow-y-auto">
            <button 
              onClick={() => setSelectedNode(null)} 
              className="absolute top-4 right-4 text-gray-500 hover:text-black text-lg font-bold"
            >
              &times;
            </button>
            <h3 className="font-bold text-lg text-gray-800 border-b pb-2">Detalle del Paso: {selectedNode.label}</h3>
            
            <div className="grid grid-cols-2 gap-3 text-xs text-gray-700 bg-gray-50 p-3 rounded">
              <div><strong>ID:</strong> {selectedNode.id}</div>
              <div><strong>Tipo:</strong> {selectedNode.type}</div>
              <div><strong>Estado:</strong> {selectedNode.status}</div>
              <div><strong>Fuente:</strong> {selectedNode.source}</div>
              <div><strong>Timestamp:</strong> {selectedNode.timestamp}</div>
              {selectedNode.details?.total_time !== undefined && (
                <div><strong>Tiempo / Latencia:</strong> {selectedNode.details.total_time}s</div>
              )}
              {selectedNode.details?.prompt_tokens !== undefined && (
                <div><strong>Entrada (Tokens):</strong> {selectedNode.details.prompt_tokens}</div>
              )}
              {selectedNode.details?.completion_tokens !== undefined && (
                <div><strong>Salida (Tokens):</strong> {selectedNode.details.completion_tokens}</div>
              )}
              {selectedNode.details?.cost_total !== undefined && (
                <div><strong>Costo Est. (USD):</strong> ${selectedNode.details.cost_total}</div>
              )}
            </div>

            {selectedNode.details?.message && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Mensaje:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{selectedNode.details.message}</pre>
              </div>
            )}

            {selectedNode.details?.content && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Contenido:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{selectedNode.details.content}</pre>
              </div>
            )}

            {selectedNode.details?.reasoning && selectedNode.details.reasoning !== 'no mostrado' && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Razonamiento:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{selectedNode.details.reasoning}</pre>
              </div>
            )}

            {selectedNode.details?.tool_name && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Tool:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto whitespace-pre-wrap">{selectedNode.details.tool_name}</pre>
              </div>
            )}

            {selectedNode.details?.tool_calls && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Llamadas a tools:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{formatStoredJson(selectedNode.details.tool_calls)}</pre>
              </div>
            )}

            {selectedNode.details?.tool_results && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Resultados de tools:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{formatStoredJson(selectedNode.details.tool_results)}</pre>
              </div>
            )}

            {selectedNode.details?.result && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Resultado:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{formatStoredJson(selectedNode.details.result)}</pre>
              </div>
            )}

            {selectedNode.details?.inputs && selectedNode.details.inputs !== '{}' && (
              <div className="flex flex-col gap-1 text-xs">
                <strong className="text-gray-800">Entradas:</strong>
                <pre className="bg-gray-100 p-3 rounded text-xs overflow-x-auto max-h-48 whitespace-pre-wrap">{formatStoredJson(selectedNode.details.inputs)}</pre>
              </div>
            )}

            {/* Multimedia Attachments (user nodes only; click opens the binary) */}
            {selectedNode.details?.attachments && selectedNode.details.attachments.length > 0 && (
              <div className="flex flex-col gap-2 text-xs border-t pt-2">
                <strong className="text-gray-800">Archivos Multimedia Adjuntos:</strong>
                <div className="flex flex-col gap-2">
                  {selectedNode.details.attachments.map((att: any) => {
                    const ownerId = filters.sessionId ?? filters.creatorId;
                    const attUrl = ownerId != null ? `/api/sessions/${encodeURIComponent(ownerId)}/attachments/by-id/${att.id}` : undefined;
                    return (
                      <div key={att.id} className="p-2 bg-blue-50 border border-blue-200 rounded flex flex-col gap-1">
                        <div className="flex justify-between">
                          <span><strong>Archivo:</strong> {attUrl ? (
                            <a href={attUrl} target="_blank" rel="noopener noreferrer" title={`Abrir ${att.filename}`} className="hover:underline cursor-pointer">{att.filename}</a>
                          ) : att.filename}</span>
                          <span className="text-gray-500">{att.mime_type} ({Math.round(att.file_size / 1024)} KB)</span>
                        </div>
                        {att.mime_type?.startsWith('image/') && attUrl && (
                          <a href={attUrl} target="_blank" rel="noopener noreferrer" title={`Abrir ${att.filename}`}>
                            <img src={attUrl} alt={att.filename} className="max-h-40 object-contain rounded mt-1 border cursor-pointer" />
                          </a>
                        )}
                        {att.mime_type?.startsWith('audio/') && attUrl && (
                          <audio controls src={attUrl} className="w-full mt-1" />
                        )}
                        {att.mime_type?.startsWith('video/') && attUrl && (
                          <video controls src={attUrl} className="max-h-40 w-full rounded mt-1" />
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {selectedNode.details?.error && (
              <div className="flex flex-col gap-1 text-xs text-red-600">
                <strong>Error:</strong>
                <pre className="bg-red-50 p-2 rounded text-xs whitespace-pre-wrap">{selectedNode.details.error}</pre>
              </div>
            )}

            <button
              onClick={() => setSelectedNode(null)}
              className="mt-2 w-full flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-white bg-app-primary hover:opacity-90 transition-opacity"
            >
              Cerrar
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default TraceModal;
