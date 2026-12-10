import { useState, useEffect, useCallback } from "react";
import { Wrench, Puzzle, Brain, Server, Globe, Database, Trash2, RefreshCw, Workflow, Play, Square, Loader2, KeyRound } from "lucide-react";
import configService, { type SkillInfo, type ToolInfo, type AgentInfo, type McpServerStatus } from "../services/configService";
import workflowService, { type WorkflowItem } from "../services/workflowService";
import { CredentialsModal } from "./CredentialsModal";

type AgentTab = "tools" | "skills" | "agents" | "mcp" | "rag" | "workflows";

export function AgentInfoTab() {
  const [tab, setTab] = useState<AgentTab>("tools");
  const [mcpServers, setMcpServers] = useState<McpServerStatus[]>([]);
  const [mcpLoading, setMcpLoading] = useState(true);
  const [mcpError, setMcpError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [credentialsOpen, setCredentialsOpen] = useState(false);
  // Versiones para forzar remontaje de cada panel cuando llega
  // CustomEvent('agent-items-changed') con otro tab activo.
  const [toolsVersion, setToolsVersion] = useState<number>(0);
  const [skillsVersion, setSkillsVersion] = useState<number>(0);
  const [agentsVersion, setAgentsVersion] = useState<number>(0);
  const [ragVersion, setRagVersion] = useState<number>(0);

  const loadMcp = useCallback(async () => {
    try {
      setMcpLoading(true);
      setMcpError(null);
      const data = await configService.getMcp();
      setMcpServers(data.servers);
      setMcpError(data.error);
    } catch (err) {
      console.error("Error cargando MCP:", err);
      setMcpError(err instanceof Error ? err.message : "Error al cargar los servidores MCP.");
    } finally {
      setMcpLoading(false);
    }
  }, []);

  useEffect(() => { loadMcp(); }, [loadMcp]);

  useEffect(() => {
    const onMcpChanged = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (kind !== "mcp") return;
        loadMcp().catch(() => {});
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onMcpChanged);
    return () => window.removeEventListener("agent-items-changed", onMcpChanged);
  }, [loadMcp]);

  // Listeners a nivel AgentInfoTab (siempre montado): cada uno filtra por su
  // kind y fuerza el remontaje del panel correspondiente (su `load` existente
  // corre al montar). El kind `mcp` lo maneja el listener de arriba junto a
  // `loadMcp`; el de tools solo recarga tools con kind=`tool`.
  useEffect(() => {
    const onToolsChanged = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (kind !== "tool") return;
        setToolsVersion((v: number): number => v + 1);
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onToolsChanged);
    return () => window.removeEventListener("agent-items-changed", onToolsChanged);
  }, []);

  useEffect(() => {
    const onSkillsChanged = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (kind !== "skill") return;
        setSkillsVersion((v: number): number => v + 1);
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onSkillsChanged);
    return () => window.removeEventListener("agent-items-changed", onSkillsChanged);
  }, []);

  useEffect(() => {
    const onAgentsChanged = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (kind !== "agent") return;
        setAgentsVersion((v: number): number => v + 1);
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onAgentsChanged);
    return () => window.removeEventListener("agent-items-changed", onAgentsChanged);
  }, []);

  useEffect(() => {
    const onRagChanged = (event: Event): void => {
      try {
        const kind = (event as CustomEvent).detail?.kind as string | null;
        if (kind !== "rag") return;
        setRagVersion((v: number): number => v + 1);
      } catch {
        return;
      }
    };
    window.addEventListener("agent-items-changed", onRagChanged);
    return () => window.removeEventListener("agent-items-changed", onRagChanged);
  }, []);

  const refreshAll = async () => {
    setRefreshing(true);
    try {
      // Refresh tools registry on backend (external + native + MCP)
      await configService.refresh();
      // Reload MCP server status
      await loadMcp();
      // Force reload of all panels (tools, skills, agents, RAG) via focus event
      window.dispatchEvent(new Event("focus"));
    } catch (err) {
      console.error("Error refrescando:", err);
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Sidebar nav — vertical tabs one below the other */}
      <nav className="flex flex-col py-2 border-b border-app-border bg-app-bg-secondary">
        {([
          { key: "tools" as AgentTab, label: "Tools", icon: <Wrench size={14} /> },
          { key: "skills" as AgentTab, label: "Skills", icon: <Puzzle size={14} /> },
          { key: "agents" as AgentTab, label: "Agentes", icon: <Brain size={14} /> },
          { key: "mcp" as AgentTab, label: "MCP", icon: <Server size={14} /> },
          { key: "rag" as AgentTab, label: "RAG", icon: <Database size={14} /> },
          { key: "workflows" as AgentTab, label: "Workflows", icon: <Workflow size={14} /> },
        ]).map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setTab(item.key)}
            className={`flex items-center gap-2 px-3 py-2.5 text-xs font-medium transition-colors border-l-2 ${
              tab === item.key
                ? "border-app-primary text-app-primary bg-app-primary/10"
                : "border-transparent text-app-text-secondary hover:text-app-text hover:bg-app-bg-tertiary"
            }`}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        ))}
        <button
          type="button"
          onClick={() => setCredentialsOpen(true)}
          className="flex items-center gap-2 border-l-2 border-transparent px-3 py-2.5 text-xs font-medium text-app-text-secondary transition-colors hover:bg-app-bg-tertiary hover:text-app-text"
        >
          <KeyRound size={14} />
          <span>Credenciales</span>
        </button>
        {/* Refresh button at bottom of nav */}
        <button
          type="button"
          onClick={refreshAll}
          disabled={refreshing}
          className="flex items-center justify-center gap-2 px-3 py-2.5 text-xs font-medium transition-colors border-t border-app-border mt-2 hover:bg-app-bg-tertiary disabled:opacity-50"
          title="Refrescar todo (tools, skills, agentes, MCP, RAG)"
        >
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
          <span>Actualizar</span>
        </button>
      </nav>

      {/* Content — below the nav tabs (same as Sidebar layout) */}
      <div className="flex-1 overflow-y-auto p-3">
        {tab === "tools" && <ToolsPanel key={`tools-${toolsVersion}`} onRefresh={refreshAll} />}
        {tab === "skills" && <SkillsPanel key={`skills-${skillsVersion}`} onRefresh={refreshAll} />}
        {tab === "agents" && <AgentsPanel key={`agents-${agentsVersion}`} onRefresh={refreshAll} />}
        {tab === "mcp" && <McpPanel servers={mcpServers} loading={mcpLoading} error={mcpError} onRefresh={loadMcp} />}
        {tab === "rag" && <RagPanel key={`rag-${ragVersion}`} onRefresh={refreshAll} />}
        {tab === "workflows" && <WorkflowsPanel />}
      </div>
      <CredentialsModal open={credentialsOpen} onOpenChange={setCredentialsOpen} />
    </div>
  );
}

// ─── Delete button with confirmation ──────────────────────────────

function DeleteBtn({ label, onDelete }: { label: string; onDelete: () => Promise<void> }) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  if (confirming) {
    return (
      <div className="flex items-center gap-1">
        <button
          type="button"
          disabled={deleting}
          onClick={async () => {
            setDeleting(true);
            try {
              await onDelete();
              // Success — confirm stays visible but disabled briefly
              setTimeout(() => { setConfirming(false); setDeleting(false); }, 500);
            } catch {
              setDeleting(false);
              setConfirming(false);
            }
          }}
          className="text-xs bg-red-500 hover:bg-red-600 text-white px-2 py-0.5 rounded disabled:opacity-50"
        >
          {deleting ? "..." : "Sí"}
        </button>
        <button
          type="button"
          onClick={() => setConfirming(false)}
          className="text-xs bg-gray-200 hover:bg-gray-300 text-gray-700 px-2 py-0.5 rounded"
        >
          No
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => setConfirming(true)}
      className="text-app-text-secondary hover:text-red-500 transition-colors shrink-0"
      title={`Eliminar ${label}`}
    >
      <Trash2 size={14} />
    </button>
  );
}

// ─── Tools ────────────────────────────────────────────────────────

function ToolsPanel({ onRefresh }: { onRefresh: () => Promise<void> }) {
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const data = await configService.getTools();
      setTools(data);
    } catch (err) {
      console.error("Error cargando tools:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Also reload when window regains focus (e.g., tool created in another tab)
  useEffect(() => {
    const onFocus = () => { setLoading(true); load(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        Las herramientas son capacidades que el agente puede invocar para realizar acciones concretas
        (leer archivos, buscar en web, ejecutar comandos). Se activan según los permisos del agente.
      </p>
      {msg && <p className="text-xs text-green-600 mb-1">{msg}</p>}
      {tools.length === 0 ? (
        <p className="text-sm text-app-text-secondary">No hay herramientas disponibles.</p>
      ) : (
        tools.map((t) => (
          <div key={t.name} className="flex items-start justify-between rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <div className="min-w-0 flex-1">
              <span className="text-sm font-medium text-app-text break-words">{t.name}</span>
              {t.description && (
                <p className="text-xs text-app-text-secondary mt-0.5">{t.description}</p>
              )}
            </div>
            <DeleteBtn
              label={t.name}
              onDelete={async () => {
                await configService.deleteTool(t.name);
                setTools((prev) => prev.filter((x) => x.name !== t.name));
                setMsg(`Tool «${t.name}» eliminada.`);
                setTimeout(() => setMsg(""), 3000);
              }}
            />
          </div>
        ))
      )}
    </div>
  );
}

// ─── Skills ───────────────────────────────────────────────────────

function SkillsPanel({ onRefresh }: { onRefresh: () => Promise<void> }) {
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await configService.getSkills();
      setSkills(data);
    } catch (err) {
      console.error("Error cargando skills:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  // Cargar al montar y recargar cuando la ventana recupera el foco
  // (por si se creó/borró una skill en otra pestaña)
  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const onFocus = () => { setLoading(true); load(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        Las skills son módulos de conocimiento o comportamiento que el agente puede cargar
        (por ejemplo: documentación, protocols, patrones de análisis). Se cargan desde archivos SKILL.md.
      </p>
      {msg && <p className="text-xs text-green-600 mb-1">{msg}</p>}
      {skills.length === 0 ? (
        <p className="text-sm text-app-text-secondary">No hay skills instaladas.</p>
      ) : (
        skills.map((s) => (
          <div key={s.name} className="flex items-start justify-between rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <div className="min-w-0 flex-1">
              <span className="text-sm font-medium text-app-text break-words">{s.name}</span>
              {s.description && (
                <p className="text-xs text-app-text-secondary mt-0.5">{s.description}</p>
              )}
            </div>
            <DeleteBtn
              label={s.name}
              onDelete={async () => {
                await configService.deleteSkill(s.name);
                setSkills((prev) => prev.filter((x) => x.name !== s.name));
                setMsg(`Skill «${s.name}» eliminada.`);
                setTimeout(() => setMsg(""), 3000);
              }}
            />
          </div>
        ))
      )}
    </div>
  );
}

// ─── Agents ───────────────────────────────────────────────────────

function AgentsPanel({ onRefresh }: { onRefresh: () => Promise<void> }) {
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const data = await configService.getAgents();
      setAgents(data);
    } catch (err) {
      console.error("Error cargando agentes:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const onFocus = () => { setLoading(true); load(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        Los agentes son asistentes especializados que pueden ser delegados por el agente principal
        para tareas específicas. Cada agente tiene su propio system prompt, herramientas y parámetros.
      </p>
      {msg && <p className="text-xs text-green-600 mb-1">{msg}</p>}
      {agents.length === 0 ? (
        <p className="text-sm text-app-text-secondary">No hay agentes configurados.</p>
      ) : (
        agents.map((a) => (
          <div key={a.name} className="flex items-start justify-between rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <div className="min-w-0 flex-1">
              <span className="text-sm font-medium text-app-text break-words">{a.name}</span>
              {a.description && (
                <p className="text-xs text-app-text-secondary mt-0.5">{a.description}</p>
              )}
            </div>
            <DeleteBtn
              label={a.name}
              onDelete={async () => {
                await configService.deleteAgent(a.name);
                setAgents((prev) => prev.filter((x) => x.name !== a.name));
                setMsg(`Agente «${a.name}» eliminado.`);
                setTimeout(() => setMsg(""), 3000);
              }}
            />
          </div>
        ))
      )}
    </div>
  );
}

// ─── MCP ──────────────────────────────────────────────────────────

function McpPanel({ servers, loading, error, onRefresh }: { servers: McpServerStatus[]; loading: boolean; error: string | null; onRefresh: () => Promise<void> }) {
  const [msg, setMsg] = useState("");
  const [errMsg, setErrMsg] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const toggle = async (s: McpServerStatus) => {
    const enable = s.status === "disabled";
    setBusy(s.label);
    setErrMsg("");
    try {
      await configService.setMcpEnabled(s.label, enable);
      await onRefresh();
      setMsg(`Servidor MCP «${s.label}» ${enable ? "activado" : "desactivado"}.`);
      setTimeout(() => setMsg(""), 3000);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "No se pudo cambiar el estado del servidor.");
    } finally {
      setBusy(null);
    }
  };

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        Los servidores MCP (Model Context Protocol) proveen herramientas externas al agente.
        Cada servidor puede exponer múltiples herramientas. Desactivar servidores que no se usan
        ahorra tokens, ya que las descripciones de sus herramientas se inyectan en el contexto.
      </p>
      {msg && <p className="text-xs text-green-600 mb-1">{msg}</p>}
      {errMsg && <p className="text-xs text-red-600 mb-1">{errMsg}</p>}
      {error && <p className="text-xs text-red-600 mb-1">{error}</p>}
      {servers.length === 0 ? (
        <p className="text-sm text-app-text-secondary">
          {error ? "No se pudo leer la configuración MCP." : "No hay servidores MCP configurados."}
        </p>
      ) : (
        servers.map((s) => (
          <div key={s.label} className="flex items-start justify-between rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <div className="flex flex-col gap-1 min-w-0 flex-1">
              <div className="flex items-center gap-2">
                {s.status === "connected" ? (
                  <Globe size={14} className="shrink-0 text-green-600" />
                ) : (
                  <Database size={14} className="shrink-0 text-app-text-secondary" />
                )}
                <span className="text-sm font-medium text-app-text min-w-0 break-words">{s.label}</span>
              </div>
              <span className={`text-xs px-1.5 py-0.5 rounded font-medium self-start ${
                s.status === "connected"
                  ? "bg-green-100 text-green-700"
                  : s.status === "failed"
                  ? "bg-red-100 text-red-700"
                  : "bg-gray-100 text-gray-500"
              }`}>
                {s.status === "connected" ? "Conectado" : s.status === "failed" ? "Error" : s.status === "disabled" ? "Desactivado" : s.status}
                {s.transport && s.transport !== "stdio" ? ` · ${s.transport}` : ""}
              </span>
              {s.status === "failed" && s.error && (
                <span className="text-[11px] text-red-600 break-words">{s.error}</span>
              )}
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={s.status !== "disabled"}
              disabled={busy === s.label}
              onClick={() => toggle(s)}
              title={s.status === "disabled" ? "Activar servidor" : "Desactivar servidor"}
              className="mx-2 mt-0.5 shrink-0 disabled:opacity-50"
            >
              <span
                className={`relative inline-flex h-5 w-9 rounded-full border-2 border-transparent transition-colors ${
                  s.status !== "disabled" ? "bg-app-primary" : "bg-app-bg-tertiary"
                }`}
              >
                <span
                  className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
                    s.status !== "disabled" ? "translate-x-4" : "translate-x-0"
                  }`}
                />
              </span>
            </button>
            <DeleteBtn
              label={s.label}
              onDelete={async () => {
                await configService.deleteMcp(s.label);
                await onRefresh();
                setMsg(`Servidor MCP «${s.label}» eliminado.`);
                setTimeout(() => setMsg(""), 3000);
              }}
            />
          </div>
        ))
      )}
    </div>
  );
}

function RagPanel({ onRefresh }: { onRefresh: () => Promise<void> }) {
  const [collections, setCollections] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const data = await configService.listKnowledge();
      setCollections(data);
    } catch {
      setCollections([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const onFocus = () => { setLoading(true); load(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        RAG (Retrieval-Augmented Generation) permite al agente buscar información en colecciones
        de documentos propias. Las colecciones se indexan con embeddings y se consultan por similitud.
      </p>
      {msg && <p className="text-xs text-green-600 mb-1">{msg}</p>}
      {collections.length === 0 ? (
        <p className="text-sm text-app-text-secondary">No hay colecciones RAG.</p>
      ) : (
        collections.map((c) => (
          <div key={c} className="flex items-start justify-between rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <span className="text-sm font-medium text-app-text min-w-0 flex-1 break-words">{c}</span>
            <DeleteBtn
              label={c}
              onDelete={async () => {
                await configService.deleteKnowledge(c);
                setCollections((prev) => prev.filter((x) => x !== c));
                setMsg(`Colección «${c}» eliminada.`);
                setTimeout(() => setMsg(""), 3000);
              }}
            />
          </div>
        ))
      )}
    </div>
  );
}

export default AgentInfoTab;

// ─── Workflows ──────────────────────────────────────────────────

/** Format a local ISO timestamp as ``dd/mm HH:MM`` (empty when invalid). */
function formatRunDate(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function WorkflowsPanel() {
  const [items, setItems] = useState<WorkflowItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [inputValues, setInputValues] = useState<Record<string, Record<string, string>>>({});

  const load = useCallback(async () => {
    try {
      setItems(await workflowService.list());
    } catch (err) {
      console.error("Error cargando workflows:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    // The app forwards the backend "workflow_run" events (a run started,
    // retried or finished) as a window event; focus covers new/edited files.
    window.addEventListener("focus", load);
    window.addEventListener("workflow-run", load);
    return () => {
      window.removeEventListener("focus", load);
      window.removeEventListener("workflow-run", load);
    };
  }, [load]);

  // While a run is open, ask for its state from time to time: if the event
  // that closes it never arrives (connection lost), the card still updates.
  const anyRunning = items.some((w) => w.running);
  useEffect(() => {
    if (!anyRunning) return;
    const timer = window.setInterval(load, 5000);
    return () => window.clearInterval(timer);
  }, [anyRunning, load]);

  const play = async (item: WorkflowItem) => {
    const values = inputValues[item.name] || {};
    if (item.running || (item.inputs || []).some((input) => !(values[input] || "").trim())) {
      return;
    }
    setStarting(item.name);
    setErrors((prev) => ({ ...prev, [item.name]: "" }));
    try {
      await workflowService.run(item.name, values);
      await load();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [item.name]: err instanceof Error ? err.message : "No se pudo ejecutar el workflow.",
      }));
    } finally {
      setStarting(null);
    }
  };

  const remove = async (name: string) => {
    if (!window.confirm("¿Eliminar este workflow?")) return;
    setDeleting(name);
    setErrors((prev) => ({ ...prev, [name]: "" }));
    try {
      await workflowService.remove(name);
      await load();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [name]: err instanceof Error ? err.message : "No se pudo eliminar el workflow.",
      }));
    } finally {
      setDeleting(null);
    }
  };

  const stop = async (item: WorkflowItem) => {
    if (!item.run_id) return;
    try {
      await workflowService.cancel(item.run_id);
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [item.name]: err instanceof Error ? err.message : "No se pudo cancelar la ejecución.",
      }));
    }
    // Whatever the answer, show the real state (the run may have ended already).
    await load();
  };

  if (loading) return <p className="text-sm text-app-text-secondary">Cargando...</p>;

  return (
    <div className="space-y-1">
      <p className="text-[11px] text-app-text-secondary leading-snug mb-2">
        Ejecutá un workflow con el botón play: corre en segundo plano y el resultado llega como
        notificación. Mismo step corre en paralelo, distinto step es secuencial.
      </p>
      {items.length === 0 && (
        <p className="text-sm text-app-text-secondary">No hay workflows creados todavía.</p>
      )}
      {items.map((w) => {
        const last = w.last_run;
        const attempt = w.running && last?.attempt && last.attempt > 1 ? last.attempt : null;
        const missingInput = (w.inputs || []).some(
          (input) => !(inputValues[w.name]?.[input] || "").trim(),
        );
        return (
          <div key={w.name} className="group rounded-lg border border-app-primary-light bg-white px-3 py-2">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <span className="text-sm font-medium text-app-text break-words">{w.name}</span>
                {w.description && (
                  <p className="text-xs text-app-text-secondary mt-0.5 break-words">{w.description}</p>
                )}
                {(w.inputs || []).length > 0 && (
                  <div className="mt-2 space-y-2">
                    {w.inputs.map((input) => (
                      <label key={input} className="block text-xs text-app-text-secondary">
                        <span className="mb-1 block">{input}</span>
                        <input
                          type="text"
                          required
                          value={inputValues[w.name]?.[input] || ""}
                          onChange={(event) => setInputValues((previous) => ({
                            ...previous,
                            [w.name]: {
                              ...(previous[w.name] || {}),
                              [input]: event.target.value,
                            },
                          }))}
                          disabled={w.running || starting === w.name}
                          className="w-full rounded border border-app-border px-2 py-1 text-sm text-app-text disabled:opacity-60"
                          aria-label={`Argumento obligatorio ${input} de ${w.name}`}
                        />
                      </label>
                    ))}
                  </div>
                )}
                {w.running ? (
                  <p className="text-xs text-app-primary mt-0.5 flex items-center gap-1">
                    <Loader2 size={12} className="animate-spin" />
                    Ejecutando…{attempt ? ` (intento ${attempt} de 3)` : ""}
                  </p>
                ) : last ? (
                  <p
                    className={`text-xs mt-0.5 ${
                      last.status === "success"
                        ? "text-green-600"
                        : last.status === "error"
                          ? "text-red-500"
                          : "text-app-text-secondary"
                    }`}
                  >
                    {last.status === "success"
                      ? "Última ejecución: éxito"
                      : last.status === "error"
                        ? "Última ejecución: falló"
                        : "Última ejecución: cancelada"}
                    {last.finished_at ? ` · ${formatRunDate(last.finished_at)}` : ""}
                  </p>
                ) : null}
              </div>
              <div className="flex items-center gap-1 shrink-0">
                {w.running ? (
                  <button
                    type="button"
                    onClick={() => stop(w)}
                    className="action-btn action-btn--stop transition-all"
                    title="Cancelar ejecución"
                    aria-label={`Cancelar ${w.name}`}
                  >
                    <Square size={14} fill="currentColor" />
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      disabled={starting === w.name || missingInput}
                      onClick={() => play(w)}
                      className="action-btn opacity-0 group-hover:opacity-100 transition-all"
                      title="Ejecutar workflow"
                      aria-label={`Ejecutar ${w.name}`}
                    >
                      <Play size={14} fill="currentColor" />
                    </button>
                    <button
                      type="button"
                      onClick={() => remove(w.name)}
                      disabled={deleting === w.name}
                      className="shrink-0 rounded p-1 text-app-text-secondary opacity-0 group-hover:opacity-100 hover:bg-red-100 hover:text-app-error transition-all"
                      aria-label="Eliminar workflow"
                    >
                      {deleting === w.name ? (
                        <div
                          style={{ width: "14px", height: "14px", border: "2px solid #9ca3af", borderTop: "2px solid #C2413D", borderRadius: "50%", animation: "spin 1s linear infinite" }}
                        />
                      ) : (
                        <Trash2 size={14} />
                      )}
                    </button>
                  </>
                )}
              </div>
            </div>
            {errors[w.name] && <p className="text-xs text-red-500 mt-1 break-words">{errors[w.name]}</p>}
          </div>
        );
      })}
    </div>
  );
}
