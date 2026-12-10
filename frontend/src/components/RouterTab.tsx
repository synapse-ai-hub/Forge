import { useCallback, useEffect, useMemo, useRef, useState, type ReactElement } from "react";
import { RefreshCw } from "lucide-react";
import configService, { type AgentInfo, type McpServerStatus } from "../services/configService";
import { ResourceCards } from "./ResourceCards";
import type { SessionChatConfig, SessionResources } from "../services/sessionService";
import type { ResourceSelection } from "../utils/resourceSelection";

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
  const [selection, setSelection] = useState<ResourceSelection>({
    ...resources,
    toolArgs: {},
  });
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [servers, setServers] = useState<McpServerStatus[]>([]);
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [agentLoadError, setAgentLoadError] = useState("");
  const [toggling, setToggling] = useState<string | null>(null);
  const [toggleError, setToggleError] = useState("");
  const [toolsKey, setToolsKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    configService
      .getMcp()
      .then((data) => setServers(data.servers))
      .catch(() => undefined);
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    setSelection({ ...resources, toolArgs: {} });
  }, [resources]);

  useEffect(() => {
    if (target.type !== "agent" || !target.name) {
      setAgents([]);
      setAgentLoadError("");
      return;
    }

    let active = true;
    setAgents([]);
    setAgentLoadError("");
    configService
      .getAgents()
      .then((data) => {
        if (active) setAgents(data);
      })
      .catch((err: unknown) => {
        if (active) {
          setAgentLoadError(
            err instanceof Error ? err.message : "No se pudieron cargar los permisos del agente.",
          );
        }
      });
    return () => {
      active = false;
    };
  }, [target.name, target.type, toolsKey]);

  const selectedAgent = agents.find((agent) => agent.name === target.name);
  const hasExplicitResourceSelection = Object.values(resources).some(
    (selected) => selected.length > 0,
  );
  const permittedMcpTools =
    target.type === "agent" && !hasExplicitResourceSelection
      ? selectedAgent?.resources.tools ?? []
      : resources.tools;
  const serverGroups = useMemo(() => {
    const permitted = servers.filter((server) =>
      permittedMcpTools.some((tool) => tool.startsWith(`${server.label}_`)),
    );
    const other = servers.filter((server) => !permitted.includes(server));
    return [
      {
        title: `Permitidos para ${target.type === "agent" ? target.name || "Agente" : "Router"}`,
        servers: permitted,
      },
      { title: "Otros servidores MCP", servers: other },
    ].filter((group) => group.servers.length > 0);
  }, [permittedMcpTools, servers, target.name, target.type]);

  const change = useCallback((next: ResourceSelection) => {
    setSelection(next);
    onResourcesChange({
      agentes: next.agentes,
      tools: next.tools,
      skills: next.skills,
      rag: next.rag,
    });
    setSaveState("saved");
  }, [onResourcesChange]);

  const toggleServer = useCallback(
    async (label: string, enabled: boolean) => {
      setToggling(label);
      setToggleError("");
      try {
        await configService.setMcpEnabled(label, enabled);
        const data = await configService.getMcp();
        if (!mounted.current) return;
        setServers(data.servers);
        // The tools dropdown lists what exists: refetch it after the toggle.
        setToolsKey((k) => k + 1);
      } catch (err: unknown) {
        if (!mounted.current) return;
        setToggleError(err instanceof Error ? err.message : "No se pudo cambiar el servidor.");
      } finally {
        if (mounted.current) setToggling(null);
      }
    },
    []
  );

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
      const mcp = await configService.getMcp();
      if (!mounted.current) return;
      setServers(mcp.servers);
      // ResourceCards fetches its options on mount: remount it to refetch.
      setToolsKey((k) => k + 1);
    } catch (err: unknown) {
      if (!mounted.current) return;
      setRefreshError(err instanceof Error ? err.message : "No se pudo actualizar.");
    } finally {
      if (mounted.current) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    const onCreated = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (!kind) return;
        refreshAll().catch(() => {});
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onCreated);
    return () => window.removeEventListener("agent-items-changed", onCreated);
  }, [refreshAll]);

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
        kinds={["agentes", "tools", "skills", "rag"]}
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

      <div className="space-y-1.5">
        <h4 className="text-xs font-semibold text-app-text">Servidores MCP</h4>
        <p className="text-[11px] text-app-text-secondary">
          El interruptor habilita o deshabilita cada servidor globalmente; los permisos del destino limitan qué tools puede usar.
        </p>
        {agentLoadError && (
          <p className="text-[11px] text-red-500" role="alert">
            No se pudieron cargar los permisos MCP del agente: {agentLoadError}
          </p>
        )}
        {toggleError && (
          <p className="text-[11px] text-red-500" aria-live="polite">
            Error: {toggleError}
          </p>
        )}
        {servers.length === 0 && (
          <p className="text-[11px] text-app-text-secondary">No hay servidores MCP configurados.</p>
        )}
        {servers.length > 0 && (
          <div className="max-h-64 space-y-3 overflow-y-auto pr-1">
            {serverGroups.map((group) => (
              <section key={group.title} className="space-y-1.5">
                <h5 className="text-[11px] font-semibold text-app-text-secondary">
                  {group.title}
                </h5>
                {group.servers.map((server) => {
                  const allowedTools = permittedMcpTools.filter((tool) =>
                    tool.startsWith(`${server.label}_`),
                  );
                  return (
                    <label
                      key={server.label}
                      className="flex items-center justify-between gap-2 rounded-lg border border-app-border px-2 py-1.5"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-xs font-medium text-app-text">
                          {server.label}
                        </span>
                        <span className="block text-[11px] text-app-text-secondary">
                          {server.status}
                          {allowedTools.length > 0 && ` · ${allowedTools.length} tools permitidas`}
                        </span>
                      </span>
                      <input
                        type="checkbox"
                        checked={server.status !== "disabled"}
                        disabled={toggling === server.label}
                        onChange={(e) => toggleServer(server.label, e.target.checked)}
                        aria-label={`${server.label} activado`}
                      />
                    </label>
                  );
                })}
              </section>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export default RouterTab;
