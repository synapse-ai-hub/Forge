import { useEffect, useRef, useState, type ReactElement } from "react";
import { ChevronDown, ChevronRight, Lock, X } from "lucide-react";
import configService, { type McpServerStatus, type ToolInfo } from "../services/configService";
import type { ResourceKind, ResourceSelection } from "../utils/resourceSelection";
import { lockedSkillsForTools, lockedToolsForSkills, syncRagTool, syncShellTool, syncTaskTool } from "../utils/resourceSelection";

interface Option {
  name: string;
  description?: string;
}

interface ParamSchema {
  type?: string;
  description?: string;
}

interface ParamInputProps {
  name: string;
  schema: ParamSchema;
  required: boolean;
  value: unknown;
  onChange: (value: unknown) => void;
}

/**
 * Input for one argument of a tool, according to the type of its parameter.
 *
 * @param props - Name, schema and value of the parameter, and how to change it.
 * @returns The labelled input.
 */
function ParamInput({ name, schema, required, value, onChange }: ParamInputProps): ReactElement {
  const kind = schema.type ?? "string";
  const [text, setText] = useState(value === undefined ? "" : typeof value === "string" ? value : JSON.stringify(value));
  const base =
    "w-full border border-app-border rounded-lg px-2 py-1 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-app-primary-light";

  /**
   * Keep the typed text and tell the parent the value it means (nothing when the field is empty).
   *
   * @param next - Text of the field.
   */
  const change = (next: string): void => {
    setText(next);
    if (next.trim() === "") return onChange(undefined);
    if (kind === "integer" || kind === "number") {
      const parsed = Number(next);
      return onChange(Number.isNaN(parsed) ? undefined : parsed);
    }
    if (kind === "object" || kind === "array") {
      try {
        return onChange(JSON.parse(next));
      } catch {
        return onChange(undefined);
      }
    }
    return onChange(next);
  };

  return (
    <label className="block">
      <span className="text-[11px] font-medium text-app-text">
        {name} <span className="font-normal text-app-text-secondary">({kind}, {required ? "obligatorio" : "opcional"})</span>
      </span>
      {kind === "boolean" ? (
        <select
          value={value === undefined ? "" : String(value)}
          onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value === "true")}
          className={base}
        >
          <option value="">(sin indicar)</option>
          <option value="true">true</option>
          <option value="false">false</option>
        </select>
      ) : (
        <input
          type={kind === "integer" || kind === "number" ? "number" : "text"}
          value={text}
          onChange={(e) => change(e.target.value)}
          placeholder={kind === "object" || kind === "array" ? "JSON" : "(sin indicar)"}
          className={base}
        />
      )}
      {schema.description && (
        <span className="block text-[11px] text-app-text-secondary mt-0.5">{schema.description}</span>
      )}
    </label>
  );
}

interface ToolCardProps {
  tool: ToolInfo | undefined;
  name: string;
  args: Record<string, unknown>;
  onArgs: (args: Record<string, unknown>) => void;
  onRemove: () => void;
}

/**
 * Card of a picked tool: its description and its parameters, to fill the arguments.
 *
 * @param props - The tool (when it is known), the arguments filled and how to change or remove them.
 * @returns The collapsible card.
 */
function ToolCard({ tool, name, args, onArgs, onRemove }: ToolCardProps): ReactElement {
  const [open, setOpen] = useState(false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const properties = (tool?.parameters?.properties ?? {}) as Record<string, ParamSchema>;
  const required = tool?.parameters?.required ?? [];
  const filled = Object.keys(args).length;

  return (
    <div
      className="rounded-lg border border-app-primary/20 bg-app-primary/5"
      onMouseDown={(e) => {
        dragStartRef.current = { x: e.clientX, y: e.clientY };
      }}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a, button, input, select, textarea, label, audio, video, [contenteditable]")) return;
        // A drag that ends in a click (e.g. selecting text) must not
        // toggle: only a real click without movement closes/opens.
        const start = dragStartRef.current;
        if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
        if (window.getSelection && window.getSelection()?.toString()) return;
        setOpen(!open);
      }}
    >
      <div className="flex items-center gap-1.5 px-2 py-1">
        <button
          type="button"
          onClick={() => {
            if (window.getSelection && window.getSelection()?.toString()) return;
            setOpen(!open);
          }}
          className="flex flex-1 items-center gap-1.5 text-left text-xs font-medium text-app-text"
          aria-expanded={open}
        >
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          {name}
          {filled > 0 && (
            <span className="rounded-full bg-app-primary/15 px-1.5 text-[10px] text-app-primary">{filled}</span>
          )}
        </button>
        <button
          type="button"
          onClick={onRemove}
          className="rounded-full p-0.5 hover:bg-app-primary/15"
          aria-label={`Quitar ${name}`}
        >
          <X size={12} />
        </button>
      </div>
      {open && (
        <div className="space-y-2 border-t border-app-primary/10 px-3 py-2">
          {tool?.description && <p className="text-[11px] text-app-text-secondary">{tool.description}</p>}
          {Object.keys(properties).length === 0 ? (
            <p className="text-[11px] text-app-text-secondary">Esta tool no tiene parámetros.</p>
          ) : (
            Object.entries(properties).map(([param, schema]) => (
              <ParamInput
                key={param}
                name={param}
                schema={schema}
                required={required.includes(param)}
                value={args[param]}
                onChange={(value) => {
                  const next = { ...args };
                  if (value === undefined) delete next[param];
                  else next[param] = value;
                  onArgs(next);
                }}
              />
            ))
          )}
        </div>
      )}
    </div>
  );
}

interface PickerProps {
  id: string;
  label: string;
  showOptionalLabel: boolean;
  hint: string;
  options: Option[];
  picked: string[];
  loading: boolean;
  disabled: boolean;
  onChange: (names: string[]) => void;
  renderPicked?: (name: string) => ReactElement;
  /** Names shown as locked chips (no remove button); not part of the selection. */
  lockedPicked?: string[];
}

/**
 * Dropdown of the existing resources of one kind; what is picked stays as chips (or as cards).
 *
 * @param props - Label, options, what is picked and how to change it.
 * @returns The picker.
 */
function Picker({ id, label, showOptionalLabel, hint, options, picked, loading, disabled, onChange, renderPicked, lockedPicked = [] }: PickerProps): ReactElement {
  const available = options.filter((o) => !picked.includes(o.name) && !lockedPicked.includes(o.name));
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-gray-700 mb-1">
        {label}
        {showOptionalLabel && <span className="text-xs text-app-text-secondary"> (opcional)</span>}
      </label>
      <select
        id={id}
        value=""
        disabled={disabled || loading || available.length === 0}
        onChange={(e) => {
          if (e.target.value) onChange([...picked, e.target.value]);
        }}
        className="w-full border border-app-border rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary disabled:opacity-60"
      >
        <option value="">
          {loading
            ? "Cargando..."
            : options.length === 0
              ? "No hay disponibles"
              : available.length === 0
                ? "Ya seleccionaste todos"
                : "Agregar..."}
        </option>
        {available.map((o) => (
          <option key={o.name} value={o.name} title={o.description}>
            {o.name}
          </option>
        ))}
      </select>
      {(picked.length > 0 || lockedPicked.length > 0) && (
        <div className={renderPicked ? "mt-2 space-y-1.5" : "flex flex-wrap gap-1.5 mt-2"}>
          {picked.map((name) =>
            renderPicked ? (
              <div key={name}>{renderPicked(name)}</div>
            ) : (
              <span
                key={name}
                className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-0.5 text-xs text-app-text"
              >
                {name}
                <button
                  type="button"
                  onClick={() => onChange(picked.filter((s) => s !== name))}
                  className="rounded-full p-0.5 hover:bg-app-primary/15"
                  aria-label={`Quitar ${name}`}
                >
                  <X size={12} />
                </button>
              </span>
            ),
          )}
          {lockedPicked.map((name) => (
            <span
              key={`locked-${name}`}
              className="inline-flex items-center gap-1 rounded-full border border-app-border bg-app-bg px-2 py-0.5 text-xs text-app-text-secondary"
              title="Bloqueada: se activa automáticamente"
            >
              <Lock size={11} />
              {name}
            </span>
          ))}
        </div>
      )}
      <p className="text-xs text-app-text-secondary mt-1">{hint}</p>
    </div>
  );
}

interface ResourceCardsProps {
  /** Which kinds of resource the cards offer. */
  kinds: ResourceKind[];
  selection: ResourceSelection;
  onChange: (selection: ResourceSelection) => void;
  /** Prefix of the ids of the dropdowns (there can be several forms in a page). */
  idPrefix: string;
  disabled?: boolean;
  /** Render picked tools as plain chips (no argument cards). */
  hideToolArgs?: boolean;
  /** Show the optional marker in each picker label. */
  showOptionalLabel?: boolean;
  /** Intro text; defaults to the creators one (picked = mandatory). */
  intro?: string;
  /** Name of the currently selected agent, to exclude it from the agentes picker. */
  currentAgentName?: string | null;
}

/**
 * Permission cards of the creators and of the scheduled tasks: agents, tools (with their parameters),
 * skills, RAG collections and MCP servers. What the user picks is mandatory for the creator, which may add others.
 *
 * @param props - Kinds to offer, what is picked and how to change it.
 * @returns The cards.
 */
export function ResourceCards({ kinds, selection, onChange, idPrefix, disabled = false, hideToolArgs = false, showOptionalLabel = true, intro, currentAgentName = null }: ResourceCardsProps): ReactElement {
  const [agentes, setAgentes] = useState<Option[]>([]);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [skills, setSkills] = useState<Option[]>([]);
  const [rag, setRag] = useState<Option[]>([]);
  const [templates, setTemplates] = useState<Option[]>([]);
  const [servers, setServers] = useState<McpServerStatus[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      kinds.includes("agentes") ? configService.getAgents().catch(() => []) : Promise.resolve([]),
      kinds.includes("tools") ? configService.getTools().catch(() => []) : Promise.resolve([]),
      kinds.includes("skills") ? configService.getSkills().catch(() => []) : Promise.resolve([]),
      kinds.includes("rag") ? configService.listKnowledge().catch(() => []) : Promise.resolve([]),
      kinds.includes("templates") ? configService.getTemplates().catch(() => []) : Promise.resolve([]),
      kinds.includes("mcp") ? configService.getMcp().catch(() => ({ servers: [], error: null })) : Promise.resolve({ servers: [], error: null }),
    ]).then(([a, t, s, k, tm, m]) => {
      if (cancelled) return;
      setAgentes(a as Option[]);
      setTools(t as ToolInfo[]);
      setSkills(s as Option[]);
      setRag((k as string[]).map((name) => ({ name })));
      setTemplates(tm as Option[]);
      setServers((m as { servers: McpServerStatus[] }).servers ?? []);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
    // The kinds a form offers do not change while it is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /**
   * Emit a selection keeping the `rag` and `task` tools coupled to the
   * collections and the subagents.
   *
   * The `rag` tool is never offered nor shown: picking a collection adds
   * it to the tools array silently, clearing the collections removes it.
   * The `task` tool behaves the same with the subagents: picking one adds
   * it silently, clearing them removes it. Forms without a collections
   * or subagents picker pass the selection through.
   */
  const emit = (next: ResourceSelection): void => {
    const withRag = kinds.includes("rag") ? syncRagTool(next) : next;
    const withShell = syncShellTool(withRag);
    onChange(kinds.includes("agentes") ? syncTaskTool(withShell) : withShell);
  };

  /**
   * MCP server labels: the fetched servers plus the picked ones (the picked
   * ones are known before the fetch lands). A tool belongs to a server when
   * its name starts with `<label>_`; MCP is all-or-nothing per server, so
   * its tools are never offered nor shown under Tools — only the server
   * itself, in the MCP picker. The model still receives every tool of a
   * picked server through the `mcp` selection.
   */
  const mcpLabels = [...new Set([...servers.map((s) => s.label), ...(selection.mcp ?? [])])];
  const isMcpTool = (name: string): boolean => mcpLabels.some((label) => name.startsWith(`${label}_`));
  /** Tools the user may pick: `rag` and `task` follow their pickers, they are not offered. */
  const toolOptions = tools.filter((t) => t.name !== "rag" && t.name !== "task" && !isMcpTool(t.name));
  /** Tools locked by the picked skills: shown as locked chips, not as removable cards. */
  const lockedTools = lockedToolsForSkills(selection.skills);
  /** Picked tools shown in the UI: `rag`, `task`, MCP and locked tools stay in the data but are not displayed as removable. */
  const pickedTools = selection.tools.filter(
    (t) => t !== "rag" && t !== "task" && !isMcpTool(t) && !lockedTools.includes(t),
  );
  /** MCP servers offered: every configured server (permitted ones arrive pre-picked via the seed). */
  const mcpOptions: Option[] = servers.map((s) => ({ name: s.label, description: `Estado: ${s.status}${s.error ? ` — ${s.error}` : ""}` }));

  return (
    <div className="space-y-3">
      <p className="text-xs text-app-text-secondary">
        {intro ??
          "Lo que elijas es obligatorio: el creador lo tiene que usar. Puede sumar otros si lo considera necesario, y si no elegís nada, decide él."}
      </p>
      {kinds.includes("agentes") && (
        <Picker
          id={`${idPrefix}-agentes`}
          label="Agentes"
          showOptionalLabel={showOptionalLabel}
          hint="Agentes existentes que tiene que usar. Al elegir uno se activa task automáticamente."
          options={agentes.filter((a) => a.name !== currentAgentName)}
          picked={selection.agentes}
          loading={loading}
          disabled={disabled}
          onChange={(names) => emit({ ...selection, agentes: names })}
        />
      )}
      {kinds.includes("tools") && (
        <Picker
          id={`${idPrefix}-tools`}
          label="Tools"
          showOptionalLabel={showOptionalLabel}
          hint="Tools existentes que tiene que usar. Abrí cada una para indicar sus argumentos."
          options={toolOptions}
          picked={pickedTools}
          lockedPicked={lockedTools}
          loading={loading}
          disabled={disabled}
          onChange={(names) => {
            const keptLocked = lockedTools.filter((n) => selection.tools.includes(n) && !names.includes(n));
            const tools = [...names, ...keptLocked];
            const toolArgs = { ...selection.toolArgs };
            for (const name of Object.keys(toolArgs)) if (!tools.includes(name)) delete toolArgs[name];
            emit({ ...selection, tools, toolArgs });
          }}
          renderPicked={hideToolArgs ? undefined : (name) => (
            <ToolCard
              tool={tools.find((t) => t.name === name)}
              name={name}
              args={selection.toolArgs[name] ?? {}}
              onArgs={(args) => emit({ ...selection, toolArgs: { ...selection.toolArgs, [name]: args } })}
              onRemove={() => {
                const toolArgs = { ...selection.toolArgs };
                delete toolArgs[name];
                emit({ ...selection, tools: selection.tools.filter((t) => t !== name), toolArgs });
              }}
            />
          )}
        />
      )}
      {kinds.includes("skills") && (
        <Picker
          id={`${idPrefix}-skills`}
          label="Skills"
          showOptionalLabel={showOptionalLabel}
          hint="Skills existentes que tiene que usar."
          options={skills}
          picked={selection.skills}
          loading={loading}
          disabled={disabled}
          onChange={(names) => emit({ ...selection, skills: names })}
          lockedPicked={lockedSkillsForTools(selection.tools).filter((n) => !selection.skills.includes(n))}
        />
      )}
      {kinds.includes("rag") && (
        <Picker
          id={`${idPrefix}-rag`}
          label="Colecciones RAG"
          showOptionalLabel={showOptionalLabel}
          hint="Colecciones existentes que tiene que consultar. Al elegir una se activa rag automáticamente."
          options={rag}
          picked={selection.rag}
          loading={loading}
          disabled={disabled}
          onChange={(names) => emit({ ...selection, rag: names })}
        />
      )}
      {kinds.includes("templates") && (
        <Picker
          id={`${idPrefix}-templates`}
          label="Templates"
          showOptionalLabel={showOptionalLabel}
          hint="Templates de documentos que puede usar para generar documentos."
          options={templates}
          picked={selection.templates ?? []}
          loading={loading}
          disabled={disabled}
          onChange={(names) => emit({ ...selection, templates: names })}
        />
      )}
      {kinds.includes("mcp") && (
        <Picker
          id={`${idPrefix}-mcp`}
          label="Servidores MCP"
          showOptionalLabel={showOptionalLabel}
          hint="Servidores MCP que tiene que usar. Elegir uno habilita todas sus tools."
          options={mcpOptions}
          picked={selection.mcp ?? []}
          loading={loading}
          disabled={disabled}
          onChange={(names) => emit({ ...selection, mcp: names })}
        />
      )}
    </div>
  );
}
