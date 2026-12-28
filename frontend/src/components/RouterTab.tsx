import { useCallback, useEffect, useRef, useState, type ReactElement } from "react";
import { RefreshCw } from "lucide-react";
import configService from "../services/configService";
import { ResourceCards } from "./ResourceCards";
import { useAgentItemsChanged } from "../hooks/useAgentItemsChanged";
import type { SessionChatConfig, SessionResources } from "../services/sessionService";
import { syncShellTool, type ResourceSelection } from "../utils/resourceSelection";

type SaveState = "idle" | "saved";

interface RouterTabProps {
  target: SessionChatConfig["target"];
  resources: SessionResources;
  onResourcesChange: (resources: SessionResources) => void;
  configSaveError: string | null;
}

/**
 * Sidebar "Recursos" tab: resources available to this session's selected target.
 *
 * @param props - Session target, resources, and their change handler.
 * @returns The session resource panel.
 */
export function RouterTab({
  target,
  resources,
  onResourcesChange,
  configSaveError,
}: RouterTabProps): ReactElement {
  const [selection, setSelection] = useState<ResourceSelection>(() =>
    syncShellTool({
      ...resources,
      templates: (resources as unknown as { templates?: string[] }).templates ?? [],
      mcp: resources.mcp ?? [],
      toolArgs: {},
    }),
  );
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [toolsKey, setToolsKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    setSelection(syncShellTool({ ...resources, templates: (resources as unknown as { templates?: string[] }).templates ?? [], mcp: resources.mcp ?? [], toolArgs: {} }));
  }, [resources]);

  const change = useCallback((next: ResourceSelection) => {
    setSelection(next);
    onResourcesChange({
      agentes: next.agentes,
      tools: next.tools,
      skills: next.skills,
      rag: next.rag,
      templates: next.templates ?? [],
      mcp: next.mcp ?? [],
    } as unknown as SessionResources);
    setSaveState("saved");
  }, [onResourcesChange]);

  /**
   * Reload everything the dropdowns offer (tools registry on the backend,
   * then agentes, tools, skills, RAG and MCP servers) without a page refresh.
   */
  const refreshAll = useCallback(async (): Promise<void> => {
    setRefreshing(true);
    setRefreshError("");
    try {
      // Rebuild the tools registry on the backend (external + native + MCP).
      await configService.refresh();
      if (!mounted.current) return;
      // ResourceCards fetches its options on mount: remount it to refetch.
      setToolsKey((k) => k + 1);
    } catch (err: unknown) {
      if (!mounted.current) return;
      setRefreshError(err instanceof Error ? err.message : "No se pudo actualizar.");
    } finally {
      if (mounted.current) setRefreshing(false);
    }
  }, []);

  // Refresh on any agent item change (same as before: no kind filter).
  useAgentItemsChanged(null, refreshAll);

  return (
    <div className="space-y-4 p-3">
      <div>
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-app-text">Recursos</h3>
          <button
            type="button"
            onClick={refreshAll}
            disabled={refreshing}
            className="flex items-center gap-1.5 rounded-lg border border-app-border px-2 py-1 text-[11px] text-app-text-secondary hover:bg-app-bg-tertiary disabled:opacity-50"
            title="Recargar herramientas, skills, agentes, RAG y MCP"
          >
            <RefreshCw size={12} className={refreshing ? "animate-spin" : ""} />
            <span>Actualizar</span>
          </button>
        </div>
        <p className="text-xs text-app-text-secondary mt-0.5">
          Qué puede usar el destino seleccionado en esta sesión.
        </p>
        {refreshError && (
          <p className="text-xs text-red-500 mt-1">No se pudo actualizar: {refreshError}</p>
        )}
      </div>

      <ResourceCards
        key={toolsKey}
        kinds={["agentes", "tools", "skills", "rag", "templates", "mcp"]}
        selection={selection}
        onChange={change}
        idPrefix="session-resources"
        hideToolArgs
        showOptionalLabel={false}
        currentAgentName={target.type === "agent" ? target.name : null}
        intro="Una selección explícita limita los recursos del destino. Si queda vacía, el agente directo usa su YAML; Router usa sus recursos base."
      />
      <p className="text-[11px] text-app-text-secondary" aria-live="polite">
        {saveState === "saved" && !configSaveError && "La configuración pertenece a esta sesión."}
      </p>
      {configSaveError && (
        <p className="text-xs text-red-500" role="alert">
          No se pudo guardar la configuración de esta sesión: {configSaveError}
        </p>
      )}
    </div>
  );
}

export default RouterTab;
