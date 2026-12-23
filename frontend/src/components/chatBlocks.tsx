import {
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useCallback,
  useMemo,
  useId,
} from "react";
import {
  Brain,
  User,
  Copy,
  ThumbsUp,
  ThumbsDown,
  Trash2,
  ChevronDown,
  Loader2,
  Paperclip,
  X,
} from "lucide-react";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { renderMermaid } from "../utils/mermaid";
import { recordingToWav } from "../utils/audioRecording";
import type { Message, SubagentEvent, SubagentStep } from "../App";
import type { FeedbackType } from "../services/feedbackService";
import type { RagSource } from "../services/sessionService";
import { SourceCitationModal } from "./SourceCitationModal";
import { API_BASE_URL } from "../config/api";

/* ------------------------------------------------------------------ */
/*  TypingIndicator                                                   */
/* ------------------------------------------------------------------ */

/** Bouncing-dots typing indicator. */
/**
 * A string result is an error only when it is the tool error payload
 * (`{"error": ...}`, possibly wrapped in `<tool_output>` when reloaded from
 * history). The word "error" inside normal content (a log, a file) is not.
 */
function isErrorText(text: string): boolean {
  const body = text.replace(/^\s*<tool_output[^>]*>\s*/, "");
  return /^\s*\{\s*"error"\s*:/.test(body);
}

function TypingIndicator({ label = "Trabajando..." }: { label?: string }) {
  return (
    <div className="flex items-center gap-1.5 px-1" role="status" aria-label="Escribiendo...">
      <span className="typing-dot h-2 w-2 rounded-full bg-app-primary" />
      <span className="typing-dot h-2 w-2 rounded-full bg-app-primary" />
      <span className="typing-dot h-2 w-2 rounded-full bg-app-primary" />
      <span className="text-xs text-app-text-secondary ml-1">
        {label}
      </span>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  ReasoningBlock                                                    */
/* ------------------------------------------------------------------ */

/** Collapsible reasoning block — cada bloque de razonamiento del LLM, con el mismo estilo de tarjeta que las tools. */
function ReasoningBlock({ content, defaultOpen, isStreaming = false }: { content: string; defaultOpen?: boolean; isStreaming?: boolean }) {
  const [open, setOpen] = useState(defaultOpen ?? false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const panelId = `reasoning-${useId()}`;
  const text = content?.trim() || "";

  // Auto-close when streaming ends (open during runtime, closed when done)
  // NOTE: hook must be before any conditional return (Rules of Hooks)
  useEffect(() => {
    if (!isStreaming && open) {
      setOpen(false);
    }
  }, [isStreaming]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!text) return null;
  return (
    <div
      className="rounded-lg border border-app-border bg-app-bg-tertiary p-2.5"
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
        e.stopPropagation();
        setOpen(!open);
      }}
    >
      <button
        type="button"
        onClick={() => {
          if (window.getSelection && window.getSelection()?.toString()) return;
          setOpen(!open);
        }}
        aria-expanded={open}
        aria-controls={panelId}
        className="flex w-full items-center justify-between gap-2 text-left text-xs hover:text-app-primary"
      >
        <span className="flex items-center gap-1 text-app-text-secondary">
          <span className="font-medium">Razonamiento</span>
        </span>
        <ChevronDown
          size={14}
          className={`shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open && (
        <div id={panelId} className="mt-2 text-xs text-app-text-secondary">
          <MarkdownRenderer content={text} />
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  FileWarningBanner                                                 */
/* ------------------------------------------------------------------ */

/** Warning banner for rejected files. */
function FileWarningBanner({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss: () => void;
}) {
  return (
    <div
      className="flex items-center gap-2 px-4 py-2 mb-3 rounded-xl text-xs
                 bg-red-50 border border-red-200 text-red-700"
    >
      <span className="flex-1">{message}</span>
      <button
        onClick={onDismiss}
        className="shrink-0 rounded-full p-0.5 hover:bg-red-100 transition-colors"
        aria-label="Cerrar advertencia"
      >
        <X size={14} />
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  FileChip                                                          */
/* ------------------------------------------------------------------ */

/** File chip preview above the textarea. Click opens the local file. */
function FileChip({
  file,
  onRemove,
}: {
  file: File;
  onRemove: () => void;
}) {
  const sizeLabel =
    file.size < 1024 * 1024
      ? `${(file.size / 1024).toFixed(0)} KB`
      : `${(file.size / (1024 * 1024)).toFixed(1)} MB`;

  const openLocal = (): void => {
    try {
      const url = URL.createObjectURL(file);
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch {
      /* ignore */
    }
  };

  return (
    <div
      className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs
                 bg-app-primary/10 border border-app-primary/20 text-app-text"
    >
      <button
        type="button"
        onClick={openLocal}
        title={`Abrir ${file.name}`}
        className="truncate max-w-[120px] sm:max-w-[200px] hover:underline cursor-pointer"
      >
        {file.name}
      </button>
      <span className="text-app-text-secondary shrink-0">{sizeLabel}</span>
      <button
        onClick={onRemove}
        className="shrink-0 rounded-full p-0.5 hover:bg-app-primary/15 transition-colors"
        aria-label={`Remove ${file.name}`}
      >
        <X size={12} />
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Citation helpers (SPEC-4: clickable ASCII citations)                */
/* ------------------------------------------------------------------ */

/** Map each superscript digit to its plain digit. */
const SUPERSCRIPT_DIGITS: Record<string, string> = {
  "⁰": "0",
  "¹": "1",
  "²": "2",
  "³": "3",
  "⁴": "4",
  "⁵": "5",
  "⁶": "6",
  "⁷": "7",
  "⁸": "8",
  "⁹": "9",
};

/**
 * Convert a run of superscript characters to its citation number.
 *
 * @param run - One or more superscript digits (e.g. "¹" or "¹⁰").
 * @returns The 1-based citation number, or null when it is not a number.
 */
function superscriptRunToNumber(run: string): number | null {
  try {
    let plain = "";
    for (const char of run) {
      const digit = SUPERSCRIPT_DIGITS[char];
      if (digit === undefined) return null;
      plain += digit;
    }
    if (!plain) return null;
    const parsed = Number.parseInt(plain, 10);
    return Number.isNaN(parsed) ? null : parsed;
  } catch {
    return null;
  }
}

/**
 * Resolve a cited number to its source index.
 * Matches by `source_number` first; falls back to the 1-based position
 * only when no source carries a number (pre-numbering payloads).
 *
 * @param list - Sources backing the message.
 * @param citationNumber - Cited number from the message text.
 * @returns Index into `list`, or null when nothing backs the number.
 */
function resolveCitationIndex(list: RagSource[], citationNumber: number): number | null {
  try {
    const byNumber = list.findIndex((source) => source?.source_number === citationNumber);
    if (byNumber >= 0) return byNumber;
    const hasNumbers = list.some(
      (source) =>
        typeof source?.source_number === "number" &&
        (source.source_number as number) >= 1,
    );
    if (!hasNumbers && citationNumber >= 1 && citationNumber <= list.length) {
      return citationNumber - 1;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Replace citations in rendered HTML with clickable links.
 * Supports ASCII `[N]` (what the agent emits now) plus legacy `[¹]`
 * (brackets + superscript) and bare `¹` for old history. All render as
 * a plain inline `[N]` link without underline and without tooltip.
 * Numbers with no backing source keep their original look. Runs inside
 * `<code>` blocks are untouched.
 *
 * @param html - Sanitized-ready HTML from the markdown parser.
 * @param sources - Sources backing the message (matched by source_number).
 * @returns HTML with citation anchors carrying a data-citation attribute.
 */
function renderCitations(html: string, sources: RagSource[]): string {
  try {
    const list: RagSource[] = Array.isArray(sources) ? sources : [];
    const sourceCount = list.length;
    const parts = html.split(/(<code[\s\S]*?<\/code>)/g);
    return parts
      .map((part) => {
        if (/^<code(\s|>)/.test(part)) return part;
        return part.replace(
          /\[([⁰¹²³⁴⁵⁶⁷⁸⁹]+)\]|([⁰¹²³⁴⁵⁶⁷⁸⁹]+)|\[(\d+)\]/g,
          (match: string, bracketedSup?: string, bareSup?: string, ascii?: string): string => {
            try {
              let citationNumber: number | null = null;
              let isBracketed = false;
              let legacyRun = "";
              if (ascii !== undefined) {
                citationNumber = Number.parseInt(ascii, 10);
                if (Number.isNaN(citationNumber)) return match;
                isBracketed = true;
              } else {
                legacyRun = bracketedSup ?? bareSup ?? "";
                isBracketed = bracketedSup !== undefined;
                citationNumber = superscriptRunToNumber(legacyRun);
              }
              if (citationNumber === null || citationNumber < 1) return match;
              if (resolveCitationIndex(list, citationNumber) === null) {
                // Sources arrive in a later SSE event: while streaming there
                // are none yet, so render the link anyway with the parsed
                // number (the click handler ignores unknown numbers). Once
                // sources arrive this re-renders and resolves.
                if (sourceCount === 0) {
                  return `<a href="#" data-citation="${citationNumber}">[${citationNumber}]</a>`;
                }
                if (isBracketed) return match;
                return `<sup>${legacyRun}</sup>`;
              }
              return `<a href="#" data-citation="${citationNumber}">[${citationNumber}]</a>`;
            } catch {
              return match;
            }
          },
        );
      })
      .join("");
  } catch {
    return html;
  }
}

/* ------------------------------------------------------------------ */
/*  MarkdownRenderer                                                  */
/* ------------------------------------------------------------------ */

/** Renders markdown content to HTML with XSS sanitization + Mermaid diagrams. */
function MarkdownRenderer({ content, sources, onCitationClick }: { content: string; sources?: RagSource[]; onCitationClick?: (citationNumber: number) => void }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const sourceList: RagSource[] = Array.isArray(sources) ? sources : [];
  const sanitized = useMemo(() => {
    if (!content) return null;
    try {
      const html = marked.parse(content, { async: false }) as string;
      const withDiff = colorDiffHtml(html);
      const withLinks = rewriteFileLinks(openLinksInNewTab(withDiff));
      const withCitations =
        sourceList.length > 0 ? renderCitations(withLinks, sourceList) : withLinks;
      return DOMPurify.sanitize(withCitations, { ADD_ATTR: ["target", "data-citation", "title"], FORBID_TAGS: ["script", "iframe", "object", "embed", "form", "style"], ALLOW_DATA_ATTR: false });
    } catch {
      return null;
    }
  }, [content, sources]);

  useLayoutEffect(() => {
    if (sanitized !== null) void renderMermaid();
    const el = containerRef.current;
    if (el) highlightDiffBlocks(el);
  }, [sanitized]);

  /**
   * Open the citation modal when a citation link is clicked.
   *
   * @param event - Click event inside the rendered markdown.
   */
  const handleContainerClick = useCallback((event: React.MouseEvent<HTMLDivElement>): void => {
    if (!onCitationClick) return;
    try {
      const target = event.target as HTMLElement | null;
      const anchor = target?.closest?.("[data-citation]") as HTMLElement | null;
      if (!anchor) return;
      event.preventDefault();
      const citationNumber = Number.parseInt(anchor.getAttribute("data-citation") || "", 10);
      if (!Number.isNaN(citationNumber)) onCitationClick(citationNumber);
    } catch {
      /* Keep the chat usable when the click target is unexpected. */
    }
  }, [onCitationClick]);

  if (!content || sanitized === null) return <>{content}</>;
  return (
    <div
      ref={containerRef}
      onClick={handleContainerClick}
      className="markdown-content text-sm leading-relaxed text-app-text"
      dangerouslySetInnerHTML={{ __html: sanitized }}
    />
  );
}

/** Pre-colorea diff en el HTML (antes de sanitizar) para no depender solo del post-proceso DOM. */
function colorDiffHtml(html: string): string {
  return html.replace(
    /<code class="language-diff">([\s\S]*?)<\/code>/g,
    (_m, inner: string) => {
      const lines = inner.split("\n");
      const colored = lines
        .map((line) => {
          // El contenido viene escapado (ej: &#43;), pero +/-/@@ quedan al inicio.
          const t = line.replace(/^(<[^>]+>)*/, "");
          let cls = "diff-ctx";
          if (/^\+(?!\+)/.test(t)) cls = "diff-add";
          else if (/^-(?!-)/.test(t)) cls = "diff-del";
          else if (/^@@/.test(t)) cls = "diff-hunk";
          return `<span class="${cls}">${line || " "}</span>`;
        })
        .join("\n");
      return `<code class="language-diff">${colored}</code>`;
    },
  );
}

/** Colorea líneas +/- dentro de bloques ```diff (verde/rojo). */
function highlightDiffBlocks(root: HTMLElement): void {
  const blocks = root.querySelectorAll('code.language-diff');
  blocks.forEach((code) => {
    if ((code as HTMLElement).dataset.diffColored === "1") return;
    (code as HTMLElement).dataset.diffColored = "1";
    const text = code.textContent ?? "";
    const lines = text.split("\n");
    const frag = document.createDocumentFragment();
    lines.forEach((line, i) => {
      const span = document.createElement("span");
      if (line.startsWith("+") && !line.startsWith("+++")) {
        span.className = "diff-add";
      } else if (line.startsWith("-") && !line.startsWith("---")) {
        span.className = "diff-del";
      } else if (line.startsWith("@@")) {
        span.className = "diff-hunk";
      } else {
        span.className = "diff-ctx";
      }
      span.textContent = line;
      frag.appendChild(span);
      if (i < lines.length - 1) frag.appendChild(document.createTextNode("\n"));
    });
    code.textContent = "";
    code.appendChild(frag);
  });
}

/** Agrega target="_blank" rel="noopener noreferrer" a todos los links. */
function openLinksInNewTab(html: string): string {
  return html.replace(/<a\s+href=/g, '<a target="_blank" rel="noopener noreferrer" href=');
}

/** Reescribe los links file:// a la ruta del backend que sirve el archivo local (DOMPurify elimina el esquema file:). */
function rewriteFileLinks(html: string): string {
  return html.replace(/href="file:\/{2,3}([^"]+)"/gi, (_match, rawPath: string) => {
    try {
      return `href="/api/files/open?path=${encodeURIComponent(decodeURIComponent(rawPath))}"`;
    } catch {
      return `href="/api/files/open?path=${encodeURIComponent(rawPath)}"`;
    }
  });
}

/* ------------------------------------------------------------------ */
/*  ToolCallBlock                                                     */
/* ------------------------------------------------------------------ */

function ToolCallBlock({
  toolCall,
  result,
  isStreaming = false,
  waitingForChunk = false,
  subagentEvents,
  isLatestTool = true,
  taskIndex = 0,
}: {
  toolCall: { tool: string; parameters?: Record<string, any> };
  result?: { tool: string; result: any };
  isStreaming?: boolean;
  waitingForChunk?: boolean;
  subagentEvents?: Record<string, SubagentEvent>;
  isLatestTool?: boolean;
  /** Índice de esta burbuja entre las burbujas de task (0 = primera). */
  taskIndex?: number;
}) {
  // Abierto por defecto durante streaming (runtime), cerrado por defecto al recargar
  const [open, setOpen] = useState(isStreaming ?? false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const [childTools, setChildTools] = useState<Array<{ tool: string; parameters?: Record<string, any>; result?: any }>>([]);
  const [childContentFallback, setChildContentFallback] = useState<string>("");
  const [childStepsFallback, setChildStepsFallback] = useState<SubagentStep[]>([]);
  const fetchedRef = useRef(false);

  // Auto-close when streaming ends (open during runtime, closed when done)
  useEffect(() => {
    if (!isStreaming && open) {
      setOpen(false);
    }
  }, [isStreaming]); // eslint-disable-line react-hooks/exhaustive-deps

  // Determine status: 'calling' | 'success' | 'error'
  const isTask = toolCall.tool === "task";
  const hasResult = !!result;
  // Estado basado en el contrato único {status, message, data, ...} que
  // retornan todas las tools. Para `task` el contrato siempre es "success"
  // (la delegación en sí funcionó); el estado real del sub-agente vive en el
  // XML de `data` (atributo `state`). Para el resto, se usa el `status`
  // autoritativo del contrato. Se conserva un fallback por contenido para
  // resultados legacy que lleguen como string crudo.
  const isError = hasResult && result.result && (
    (isTask && typeof result.result === "object" && result.result !== null && result.result.status === "error") ||
    (isTask && typeof result.result === "object" && result.result !== null && "error" in result.result) ||
    (isTask && typeof result.result === "object" && result.result !== null && typeof result.result.data === "string" && (
      /state="error"/.test(result.result.data) ||
      /<task_result>\s*<\/task_result>/.test(result.result.data) ||
      /Ocurrió un error/.test(result.result.data)
    )) ||
    (!isTask && typeof result.result === "object" && result.result !== null && result.result.status === "error") ||
    (!isTask && typeof result.result === "object" && result.result !== null && "error" in result.result) ||
    (typeof result.result === "string" && isErrorText(result.result))
  );

  // Find matching child session ID from real-time events or result XML.
  // Cada burbuja de task se asocia a SU child session por orden: la N-ésima
  // burbuja usa el N-ésimo child_session_id (el backend emite los eventos en
  // orden exacto). Antes se usaba ids[0], lo que hacía que todas las burbujas
  // mostraran el trabajo de la primera llamada.
  const childSessionId = useMemo(() => {
    // First try to find from real-time events
    if (subagentEvents && isTask) {
      const ids = Object.keys(subagentEvents);
      if (ids.length > 0) return ids[taskIndex];
    }
    // Fall back to parsing from result XML
    if (isTask && hasResult && typeof result?.result === "string") {
      const match = result.result.match(/<task\s+id="([^"]+)"/);
      return match ? match[1] : null;
    }
    return null;
  }, [subagentEvents, isTask, hasResult, result, taskIndex]);

  // Child text content (real-time from chunks, or lazy-fetched on reload).
  // "Respuesta del sub-agente": si existe, el sub-agente terminó con texto.
  const childContent = useMemo(() => {
    if (!childSessionId || !subagentEvents?.[childSessionId]) {
      return childContentFallback || null;
    }
    return subagentEvents[childSessionId].content || null;
  }, [childSessionId, subagentEvents, childContentFallback]);
  const hasChildResponse = !!childContent;

  // Status logic:
  // - If has result: success or error based on content (a finished task must
  //   show its status even while the parent keeps streaming — previously
  //   waitingForChunk took priority and left finished tasks spinning).
  // - If waiting for first chunk: keep calling (spinner) until text arrives
  // - If no result, isStreaming and isLatestTool: calling (spinner)
  // - If no result, isStreaming but NOT latest tool: done (no spinner, closed by newer tool)
  // - If no result and NOT streaming: for task, success only when the
  //   sub-agent produced a response; error when it finished without one
  //   (even if its tools ran). For other tools: error (red, no spinner).
  const status = hasResult
    ? (isError ? "error" : "success")
    : waitingForChunk
      ? "calling"
      : (isStreaming && isLatestTool ? "calling" : (isStreaming ? "done" : (isTask ? (hasChildResponse ? "success" : "error") : "error")));

  // Status colors (done = previous tool closed by a newer one)
  const statusColors = {
    calling: "text-app-text-secondary",
    success: "text-emerald-600",
    error: "text-red-600",
    done: "text-app-text-secondary/50",
  };

  // Build child tools list from real-time events (priority) or lazy fetch
  const realtimeChildTools = useMemo(() => {
    if (!childSessionId || !subagentEvents?.[childSessionId]) return null;
    const child = subagentEvents[childSessionId];
    const tools: Array<{ tool: string; parameters?: Record<string, any>; result?: any }> = [];
    if (child.tool_calls) {
      child.tool_calls.forEach((tc, i) => {
        tools.push({
          tool: tc.name,
          parameters: tc.args,
          result: child.tool_results?.[i]?.result,
        });
      });
    }
    return tools;
  }, [childSessionId, subagentEvents]);

  // Fetch child session tools on demand (when user expands task) - fallback for historical sessions
  const fetchChildTools = useCallback(async () => {
    if (fetchedRef.current || !isTask || !hasResult || realtimeChildTools) return;
    fetchedRef.current = true;

    const resultStr = result?.result;
    if (typeof resultStr !== "string") return;

    const match = resultStr.match(/<task\s+id="([^"]+)"/);
    if (!match) return;

    const childId = match[1];
    try {
      const response = await fetch(`${API_BASE_URL}/api/sessions/${encodeURIComponent(childId)}`);
      const data = await response.json();
      if (data?.data?.messages) {
        const tools: Array<{ tool: string; parameters?: Record<string, any>; result?: any }> = [];
        const textParts: string[] = [];
        const fetchedSteps: SubagentStep[] = [];
        data.data.messages.forEach((msg: any) => {
          if (msg.type !== "assistant") return;
          // New blocks format — los blocks ya vienen en orden exacto desde el backend
          if (msg.blocks) {
            msg.blocks.forEach((b: any) => {
              if (b.type === "tool") {
                tools.push({
                  tool: b.name ?? "unknown",
                  parameters: b.args ?? {},
                  result: b.result,
                });
                fetchedSteps.push({
                  kind: "tool",
                  name: b.name ?? "unknown",
                  args: (b.args ?? {}) as Record<string, any>,
                  result: b.result,
                });
              } else if (b.type === "text" && b.content) {
                textParts.push(b.content);
                fetchedSteps.push({ kind: "text", content: b.content });
              } else if (b.type === "reasoning" && b.content) {
                fetchedSteps.push({ kind: "reasoning", content: b.content });
              } else if (
                b.type === "image" ||
                b.type === "audio" ||
                b.type === "video"
              ) {
                fetchedSteps.push({ kind: "media", block: b });
              }
            });
          }
          // Legacy toolCalls format
          if (msg.toolCalls) {
            msg.toolCalls.forEach((tc: any, i: number) => {
              tools.push({
                tool: tc.name ?? "unknown",
                parameters: tc.args ?? {},
                result: msg.toolResults?.[i]?.result,
              });
              fetchedSteps.push({
                kind: "tool",
                name: tc.name ?? "unknown",
                args: (tc.args ?? {}) as Record<string, any>,
                result: msg.toolResults?.[i]?.result,
              });
            });
          }
        });
        setChildTools(tools);
        if (textParts.length > 0) {
          setChildContentFallback(textParts.join("\n\n"));
        }
        if (fetchedSteps.length > 0) {
          setChildStepsFallback(fetchedSteps);
        }
      }
    } catch {
      // Silently fail - child tools just won't show
    }
  }, [isTask, hasResult, result, realtimeChildTools]);

  const handleToggle = () => {
    const nextOpen = !open;
    setOpen(nextOpen);
    if (nextOpen) {
      fetchChildTools();
    }
  };

  // Determine child tool status.
  // childDone: el sub-agente ya terminó (no streaming). Sin resultado y
  // terminado → error (falló o no devolvió nada); sin resultado y aún
  // trabajando → calling (reloj).
  const getChildStatus = (childResult?: any, childDone = false) => {
    if (!childResult) return childDone ? "error" : "calling";
    if (
      (typeof childResult === "object" && childResult !== null && childResult.status === "error") ||
      (typeof childResult === "string" && isErrorText(childResult))
    ) return "error";
    return "success";
  };

  const childStatusColors = {
    calling: "text-app-text-secondary",
    success: "text-emerald-600",
    error: "text-red-600",
  };

  // Child tools to display: real-time if available, otherwise lazy-fetched
  const displayChildTools = realtimeChildTools ?? childTools;

  // Child steps en el orden EXACTO de eventos: runtime (subagentEvents) o recarga (fallback).
  const childSteps = useMemo<SubagentStep[]>(() => {
    if (childSessionId && subagentEvents?.[childSessionId]?.steps?.length) {
      return subagentEvents[childSessionId].steps as SubagentStep[];
    }
    return childStepsFallback;
  }, [childSessionId, subagentEvents, childStepsFallback]);

  // A tool call is only collapsible if it has something to expand: args,
  // child steps (task) or child tools (legacy fallback). Otherwise (e.g. a
  // bare "help" call with no arguments) it renders as a flat, non-collapsible row.
  const hasExpandableContent =
    (toolCall.parameters && Object.keys(toolCall.parameters).length > 0) ||
    (isTask && childSteps.length > 0) ||
    (isTask && childSteps.length === 0 && displayChildTools.length > 0);

  return (
    <div
      className="rounded-lg border border-app-border bg-app-bg-tertiary p-2.5"
      onMouseDown={(e) => {
        dragStartRef.current = { x: e.clientX, y: e.clientY };
      }}
      onClick={(e) => {
        if (!hasExpandableContent) return;
        if ((e.target as HTMLElement).closest("a, button, input, select, textarea, label, audio, video, [contenteditable]")) return;
        // A drag that ends in a click (e.g. selecting text) must not
        // toggle: only a real click without movement closes/opens.
        const start = dragStartRef.current;
        if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
        if (window.getSelection && window.getSelection()?.toString()) return;
        handleToggle();
      }}
    >
      <button
        type="button"
        onClick={() => {
          if (!hasExpandableContent) return;
          if (window.getSelection && window.getSelection()?.toString()) return;
          handleToggle();
        }}
        className={`flex w-full items-center justify-between gap-2 text-left text-xs ${hasExpandableContent ? "hover:text-app-primary" : "cursor-default"}`}
      >
        <span className={`font-medium ${statusColors[status]}`}>
          {status === "calling" && <Loader2 className="h-4 w-4 animate-spin inline-block mr-1" />}
          {status === "success" && <span className="text-emerald-600">✓ </span>}
          {status === "error" && <span className="text-red-600">✗ </span>}
          🔧 {toolCall.tool}
        </span>
        {hasExpandableContent && (
          <ChevronDown
            size={14}
            className={`shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
          />
        )}
      </button>

      {open && (
        <div className="mt-2 space-y-2">
          {toolCall.parameters && Object.keys(toolCall.parameters).length > 0 && (
            <div>
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-app-text-secondary">
                Args
              </div>
              <pre className="overflow-x-auto whitespace-pre-wrap break-words p-2 text-[11px] text-app-text">
                {JSON.stringify(toolCall.parameters, null, 2)}
              </pre>
            </div>
          )}

          {/* Child steps (for task) — orden EXACTO de eventos (runtime y recarga) */}
          {isTask && childSteps.length > 0 && (
            <div className="border-t border-app-border pt-2 space-y-2">
              {childSteps.map((step, i) => {
                if (step.kind === "reasoning") {
                  return <ReasoningBlock key={i} content={step.content} defaultOpen={isStreaming} isStreaming={isStreaming} />;
                }
                if (step.kind === "text") return null;
                if (step.kind === "media") {
                  return <SubagentMediaBlock key={i} block={step.block} />;
                }
                const childStatus = getChildStatus(step.result, !isStreaming);
                return (
                  <div key={i} className="ml-3 pl-2 border-l-2 border-app-border space-y-1">
                    <div className="flex items-center gap-1 text-[11px]">
                      <span className={childStatusColors[childStatus]}>
                        {childStatus === "success" && "✓"}
                        {childStatus === "error" && "✗"}
                        {childStatus === "calling" && "⏳"}
                      </span>
                      <span className="font-medium">{step.name}</span>
                    </div>
                    {step.args && Object.keys(step.args).length > 0 && (
                      <pre className="ml-4 overflow-x-auto whitespace-pre-wrap break-words p-1.5 text-[10px] text-app-text">
                        {JSON.stringify(step.args, null, 2)}
                      </pre>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* Fallback (sin steps): tools agrupadas, para sesiones legacy */}
          {isTask && childSteps.length === 0 && displayChildTools.length > 0 && (
            <div className="border-t border-app-border pt-2 space-y-2">
              {displayChildTools.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-app-text-secondary">
                    Herramientas del sub-agente
                  </div>
                  {displayChildTools.map((ct, i) => {
                    const childStatus = getChildStatus(ct.result, !isStreaming);
                    return (
                      <div key={i} className="ml-3 pl-2 border-l-2 border-app-border space-y-1">
                        <div className="flex items-center gap-1 text-[11px]">
                          <span className={childStatusColors[childStatus]}>
                            {childStatus === "success" && "✓"}
                            {childStatus === "error" && "✗"}
                            {childStatus === "calling" && "⏳"}
                          </span>
                          <span className="font-medium">{ct.tool}</span>
                        </div>
                        {ct.parameters && Object.keys(ct.parameters).length > 0 && (
                          <pre className="ml-4 overflow-x-auto whitespace-pre-wrap break-words p-1.5 text-[10px] text-app-text">
                            {JSON.stringify(ct.parameters, null, 2)}
                          </pre>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  MessageRow                                                        */
/* ------------------------------------------------------------------ */

/** Stable React key for a media block: same content keeps its DOM node
 *  across re-renders (typing in the input must not remount players). */
function mediaKey(block: { b64?: string | null; url?: string | null }, type: string, index: number): string {
  const src = block.b64 || block.url || "";
  return `${type}-${src.length}-${src.slice(0, 32)}-${index}`;
}

function AudioPlayer({
  src,
  normalizeToWav = false,
  preload = "metadata",
}: {
  src: string;
  normalizeToWav?: boolean;
  preload?: "auto" | "metadata";
}) {
  const [wavSource, setWavSource] = useState<{ source: string; url: string } | null>(null);
  const [conversionFailed, setConversionFailed] = useState(false);

  useEffect(() => {
    if (!normalizeToWav) {
      setWavSource(null);
      setConversionFailed(false);
      return;
    }

    const controller = new AbortController();
    let objectUrl: string | null = null;
    setWavSource(null);
    setConversionFailed(false);

    const convertAudio = async (): Promise<void> => {
      try {
        const response = await fetch(src, { signal: controller.signal });
        if (!response.ok) {
          throw new Error(`No se pudo cargar el audio (${response.status}).`);
        }
        const wav = await recordingToWav(await response.blob());
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(wav);
        setWavSource({ source: src, url: objectUrl });
      } catch (error: unknown) {
        if (controller.signal.aborted) return;
        console.error("Could not normalize rendered audio to WAV:", error);
        setConversionFailed(true);
      }
    };

    void convertAudio();
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [normalizeToWav, src]);

  const playableSrc = normalizeToWav
    ? wavSource?.source === src
      ? wavSource.url
      : null
    : src;

  if (!playableSrc) {
    return (
      <div
        className="flex min-h-[54px] w-full items-center text-xs text-app-text-secondary"
        role={conversionFailed ? "alert" : "status"}
      >
        {conversionFailed ? "No se pudo preparar el audio WAV." : "Preparando audio WAV..."}
      </div>
    );
  }

  return (
    <audio
      controls
      src={playableSrc}
      style={{ width: "100%" }}
      preload={preload}
      onPlay={(event) => pauseOtherMedia(event.currentTarget)}
    />
  );
}

function needsWavConversion(mime: string | null | undefined, name?: string): boolean {
  if (mime?.toLowerCase() === "audio/wav" || /\.wav$/i.test(name || "")) {
    return false;
  }
  return mime?.toLowerCase().startsWith("audio/") === true ||
    /\.(flac|m4a|mp3|mpga|mpeg|oga|ogg|webm)$/i.test(name || "");
}

function SubagentMediaBlock({
  block,
}: {
  block: Extract<SubagentStep, { kind: "media" }>["block"];
}) {
  const src =
    block.type === "video"
      ? block.url || ""
      : block.b64
        ? `data:${block.mime || (block.type === "image" ? "image/png" : "audio/mpeg")};base64,${block.b64}`
        : block.url || "";
  if (!src) return null;
  if (block.type === "image") {
    return (
      <img
        src={src}
        alt={block.file_name || "Sub-agent generated image"}
        className="ml-3 max-w-full rounded-lg"
      />
    );
  }
  if (block.type === "audio") {
    return (
      <div className="ml-3 w-full">
        <AudioPlayer
          src={src}
          normalizeToWav={needsWavConversion(block.mime || "audio/mpeg")}
        />
      </div>
    );
  }
  return (
    <video
      controls
      src={src}
      className="ml-3 max-w-full rounded-lg"
      onPlay={(event) => pauseOtherMedia(event.currentTarget)}
    />
  );
}

/** Pause every other media element on the page so audios/videos never overlap. */
function pauseOtherMedia(current: HTMLMediaElement): void {
  document.querySelectorAll("audio, video").forEach((el) => {
    if (el !== current) (el as HTMLMediaElement).pause();
  });
}

function MessageRow({
  message,
  verboseMode,
  showCopyButton = true,
  feedback = null,
  onFeedback,
  autoCloseBlocks = false,
  downloadForFile,
  summarizing = false,
  onDeleteTurn,
  deletingTurn = false,
}: {
  message: Message;
  verboseMode: boolean;
  showCopyButton?: boolean;
  /** True while the server generates the session summary: the typing
   *  indicator reads "Resumiendo..." instead of "Trabajando...". */
  summarizing?: boolean;
  /** Each tool block closes as soon as it has its result and each reasoning block
   *  as soon as another block follows, instead of all closing at the end of the message. */
  autoCloseBlocks?: boolean;
  /** Thumb the user gave to this answer, if any. */
  feedback?: FeedbackType | null;
  /** Called when a thumb is clicked; without it the thumbs are not shown. */
  onFeedback?: (turn: number, type: FeedbackType) => void;
  /** Build a download URL for an attached file, when the backend stores it. */
  downloadForFile?: (file: any, message: Message) => string | undefined;
  /** Delete the whole turn of this answer; without it the button is not shown. */
  onDeleteTurn?: (turn: number) => Promise<void>;
  /** True while a turn deletion is running: delete buttons are disabled. */
  deletingTurn?: boolean;
}) {
  const [confirmDeleteTurn, setConfirmDeleteTurn] = useState(false);
  const isAssistant = message.type === "assistant";
  const attachedFiles = message.files ?? [];
  const audioBlocks = (message.blocks ?? []).filter((block) => block.type === "audio");
  const audioBlockNames = new Set(
    audioBlocks.flatMap((block) => block.file_name ? [block.file_name] : []),
  );
  const isAudioFile = (file: { name: string; mime_type?: string | null }): boolean =>
    file.mime_type?.toLowerCase().startsWith("audio/") === true ||
    /\.(flac|m4a|mp3|mpga|mpeg|oga|ogg|wav|webm)$/i.test(file.name);
  const persistedAudioFiles = attachedFiles.filter(
    (file) => isAudioFile(file) && !audioBlockNames.has(file.name),
  );
  const audioPlayers = [
    ...audioBlocks.map((block, index) => ({
      key: mediaKey(block, "audio", index),
      name: block.file_name || "",
      src: block.b64
        ? `data:${block.mime || "audio/mpeg"};base64,${block.b64}`
        : block.url || "",
      normalizeToWav: needsWavConversion(block.mime || "audio/mpeg"),
      file: undefined as (typeof attachedFiles)[number] | undefined,
    })),
    ...persistedAudioFiles.map((file) => ({
      key: `attachment-${file.id ?? file.name}`,
      name: file.name,
      src: downloadForFile ? downloadForFile(file, message) || "" : "",
      normalizeToWav: needsWavConversion(file.mime_type, file.name),
      file,
    })),
  ].filter((player) => Boolean(player.src));
  const audioPlayerNames = new Set(audioPlayers.map((player) => player.name).filter(Boolean));
  const filesToShow = attachedFiles.filter((file) => !audioPlayerNames.has(file.name));
  const filesOnly = !message.content.trim() && (audioPlayers.length > 0 || filesToShow.length > 0);

  // Determine if the assistant is waiting for its first text chunk (affects spinner logic)
  const hasTextBlock = message.blocks?.some((b) => b.type === "text");
  const waitingForChunk = message.isStreaming && !hasTextBlock;

  // Detección de "lapsos muertos": el stream está activo pero no llega contenido nuevo.
  // El typing aparece cuando no hay actividad reciente (gaps entre razonamiento/tools/respuesta).
  const lastActivityRef = useRef(Date.now());
  const [deadTyping, setDeadTyping] = useState(false);

  useEffect(() => {
    lastActivityRef.current = Date.now();
    setDeadTyping(false);
  }, [message.blocks, message.isStreaming]);

  useEffect(() => {
    if (!message.isStreaming) {
      setDeadTyping(false);
      return;
    }
    const id = setInterval(() => {
      if (Date.now() - lastActivityRef.current > 600) setDeadTyping(true);
    }, 250);
    return () => clearInterval(id);
  }, [message.isStreaming]);

  // Tool en "calling" (spinner activo): el spinner cubre el estado, no se muestra typing
  const lastBlock = message.blocks && message.blocks.length > 0 ? message.blocks[message.blocks.length - 1] : null;
  const isCallingTool = !!lastBlock && lastBlock.type === "tool" && (lastBlock as any).result === undefined && message.isStreaming;

  /* ---- SPEC-4: selected citation opens the source modal (matched by source_number) ---- */
  const [selectedCitation, setSelectedCitation] = useState<number | null>(null);
  const citationSources = message.sources ?? [];
  const selectedSource: RagSource | null =
    selectedCitation != null
      ? citationSources[resolveCitationIndex(citationSources, selectedCitation) ?? -1] ?? null
      : null;

  /**
   * Open the source modal for a clicked ASCII citation.
   *
   * @param citationNumber - Cited number from the message text.
   */
  const handleCitationClick = useCallback((citationNumber: number): void => {
    try {
      if (resolveCitationIndex(citationSources, citationNumber) === null) return;
      setSelectedCitation(citationNumber);
    } catch {
      /* Keep the chat usable when the citation number is unexpected. */
    }
  }, [citationSources]);

  /** Close the source modal. */
  const handleCloseSourceModal = useCallback((): void => {
    setSelectedCitation(null);
  }, []);

  if (message.type === "system") {
    return (
      <div className="flex justify-center py-2">
        <span className="text-sm italic text-gray-500">{message.content}</span>
      </div>
    );
  }

  if (isAssistant) {
    return (
      <div className="flex gap-3 sm:gap-4 items-start">
        {/* Avatar 8x8 mobile → 64x64 desktop */}
        <div className="shrink-0">
          <div
            className="h-4 w-4 sm:h-10 sm:w-10 rounded-xl flex items-center justify-center
                        bg-gradient-to-r from-app-primary to-app-gradient-secondary text-app-primary-text"
          >
            <Brain size={20} className="text-app-primary-text" />
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 min-w-0 pt-1">

          {/* Blocks in order: reasoning ↔ text interleaved with tools */}
          {message.blocks && message.blocks.length > 0 ? (
            <div className="space-y-2">
              {message.blocks.map((block, i) => {
                if (block.type === "reasoning") {
                  if (!verboseMode) return null;
                  return <ReasoningBlock key={i} content={block.content} defaultOpen={message.isStreaming} isStreaming={autoCloseBlocks ? message.isStreaming && i === (message.blocks?.length ?? 0) - 1 : message.isStreaming} />;
                }
                if (block.type === "text") {
                  return (
                    <div key={i}>
                      <MarkdownRenderer
                        content={block.content}
                        sources={citationSources}
                        onCitationClick={handleCitationClick}
                      />
                    </div>
                  );
                }
                if (block.type === "tool") {
                  if (!verboseMode) return null;
                  // Índice de esta burbuja entre las burbujas de task (para
                  // asociarla a su child session en el orden exacto de eventos).
                  const taskIndex = (message.blocks ?? [])
                    .slice(0, i)
                    .filter((b) => b.type === "tool" && b.name === "task").length;
                  return (
                    <ToolCallBlock
                      key={i}
                      toolCall={{ tool: block.name, parameters: block.args }}
                      result={block.result !== undefined ? { tool: block.name, result: block.result } : undefined}
                      isStreaming={autoCloseBlocks ? message.isStreaming && block.result === undefined : message.isStreaming}
                      waitingForChunk={waitingForChunk}
                      subagentEvents={message.subagentEvents}
                      isLatestTool={i === (message.blocks?.length ?? 0) - 1}
                      taskIndex={taskIndex}
                    />
                  );
                }
                if (block.type === "image") {
                  const src = block.b64 ? `data:${block.mime || "image/png"};base64,${block.b64}` : block.url || "";
                  if (!src) return null;
                  return (
                    <div key={mediaKey(block, "image", i)}>
                      <img src={src} alt="Generated image" style={{ maxWidth: "100%", borderRadius: "8px" }} />
                    </div>
                  );
                }
                if (block.type === "audio") {
                  const src = block.b64 ? `data:${block.mime || "audio/mpeg"};base64,${block.b64}` : block.url || "";
                  if (!src) return null;
                  return (
                    <div key={mediaKey(block, "audio", i)} style={{ width: "100%", minHeight: "54px" }}>
                      <AudioPlayer
                        src={src}
                        normalizeToWav={needsWavConversion(block.mime || "audio/mpeg")}
                      />
                    </div>
                  );
                }
                if (block.type === "video") {
                  const src = block.url || "";
                  if (!src) return null;
                  return (
                    <div key={mediaKey(block, "video", i)}>
                      <video controls src={src} style={{ maxWidth: "100%", borderRadius: "8px" }} onPlay={(e) => pauseOtherMedia(e.currentTarget)} />
                    </div>
                  );
                }
                return null;
              })}
            </div>
          ) : (
            /* Fallback for legacy messages without blocks (welcome, very old sessions) */
            <>
              <MarkdownRenderer
                content={message.content}
                sources={citationSources}
                onCitationClick={handleCitationClick}
              />
              {/* Tool calls from legacy format */}
              {verboseMode && message.toolCalls && message.toolCalls.length > 0 && (
                <div className="mt-2 space-y-2">
                  {message.toolCalls.map((tc, i) => (
                    <ToolCallBlock
                      key={`${tc.tool}-${i}`}
                      toolCall={tc}
                      result={message.toolResults?.[i]}
                      isStreaming={false}
                      subagentEvents={undefined}
                    />
                  ))}
                </div>
              )}
            </>
          )}

          {/* Action row: Copy (only when there's actual text content) + thumbs.
              Media answers (audio/image/video) have no text to copy — the
              player already offers download — but they still get feedback. */}
          {showCopyButton && message.type === "assistant" && !message.isStreaming && message.id !== "welcome" && (
            (() => {
              const hasText = message.content || (message.blocks && message.blocks.some((b) => b.type === "text"));
              const hasMedia = message.blocks && message.blocks.some((b) => b.type === "image" || b.type === "audio" || b.type === "video");
              if (!hasText && !hasMedia) return null;
              const canCopy = !!hasText;
              const canVote = !!onFeedback && message.turn != null;
              if (!canCopy && !canVote) return null;
              return (
              <div className="mt-2 flex items-stretch gap-2">
                {canCopy && (
                <button
                  type="button"
                  onClick={() => {
                    const text = message.blocks
                      ? message.blocks.filter((b) => b.type === "text").map((b) => (b as any).content).join("\n\n")
                      : message.content || "";
                    navigator.clipboard?.writeText(text);
                  }}
                  className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15"
                >
                  <Copy size={12} />
                  Copiar
                </button>
                )}
                {canVote && (
                  <>
                    {(["up", "down"] as const).map((type) => {
                      const selected = feedback === type;
                      const label = type === "up" ? "Buena respuesta" : "Mala respuesta";
                      const Icon = type === "up" ? ThumbsUp : ThumbsDown;
                      // Fixed colors (soft yellow icon on green / red), independent of the theme.
                      // Only the hover is shared with the Copy button; the one given stays
                      // at full strength with a filled icon, the other is dimmed.
                      const tone =
                        type === "up"
                          ? "border-green-600 bg-green-600 hover:bg-green-700"
                          : "border-red-600 bg-red-600 hover:bg-red-700";
                      return (
                        <button
                          key={type}
                          type="button"
                          disabled={deletingTurn}
                          onClick={() => onFeedback(message.turn as number, type)}
                          aria-label={label}
                          aria-pressed={selected}
                          title={label}
                          className={`inline-flex items-center rounded-full border px-2 py-1 text-[11px] text-[#F2D077] transition-all ${tone} ${
                            selected
                              ? "opacity-100"
                              : "opacity-60 hover:opacity-100"
                          }`}
                        >
                          <Icon size={12} fill={selected ? "currentColor" : "none"} />
                        </button>
                      );
                    })}
                  </>
                )}
                {onDeleteTurn && message.turn != null && (
                  confirmDeleteTurn ? (
                    <>
                      <span className="text-[11px] text-red-600">¿Eliminar turno?</span>
                      <button
                        type="button"
                        disabled={deletingTurn}
                        onClick={async () => {
                          try {
                            await onDeleteTurn(message.turn as number);
                          } finally {
                            setConfirmDeleteTurn(false);
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded-full border border-red-500/30 bg-red-500/10 px-2 py-1 text-[11px] text-red-600 transition-colors hover:bg-red-500/15 disabled:opacity-50"
                      >
                        Sí
                      </button>
                      <button
                        type="button"
                        disabled={deletingTurn}
                        onClick={() => setConfirmDeleteTurn(false)}
                        className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15 disabled:opacity-50"
                      >
                        No
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      disabled={deletingTurn}
                      onClick={() => setConfirmDeleteTurn(true)}
                      aria-label="Eliminar turno"
                      title="Eliminar turno"
                      className="inline-flex items-center gap-1 rounded-full border border-red-500/30 bg-red-500/10 px-2 py-1 text-[11px] text-red-600 transition-colors hover:bg-red-500/15 disabled:opacity-50"
                    >
                      <Trash2 size={12} />
                      Eliminar
                    </button>
                  )
                )}
              </div>
              );
            })()
          )}

          {/* TypingIndicator:
              Verbose OFF — typing while no text block yet (tools are invisible, user needs feedback).
              Verbose ON  — typing en lapsos muertos (sin actividad reciente) y sin tool en calling. */}
          {message.isStreaming && (
            !!message.retryNotice || (
              verboseMode
                ? (!isCallingTool && (!message.blocks || message.blocks.length === 0 || deadTyping))
                : (!message.blocks || !message.blocks.some(b => b.type === "text"))
            )
          ) && <TypingIndicator label={message.retryNotice || (summarizing ? "Resumiendo..." : undefined)} />}

          {/* SPEC-4: source modal for superscript citations */}
          <SourceCitationModal
            source={selectedSource}
            index={selectedCitation}
            onClose={handleCloseSourceModal}
          />
        </div>
      </div>
    );
  }

  /* ---- User message ---- */
  return (
    <div className={`flex gap-3 justify-end ${filesOnly ? "w-full items-center" : "items-start"}`}>
      {/* Bubble + attached files */}
      <div className={`flex min-w-0 flex-col items-end gap-2 ${filesOnly ? "w-full flex-1" : "max-w-[85%] sm:max-w-[75%]"}`}>
        {(!filesOnly || message.content.trim() !== "") && (
          <div
            className={`rounded-2xl border px-4 py-3 w-full shadow-sm ${
              message.blocked
                ? "border-[#403F3F] bg-[#403F3F] text-red-400"
                : "border-app-border bg-white"
            }`}
          >
            {message.blocked ? (
              <p className="text-sm font-medium">{message.content}</p>
            ) : (
              <MarkdownRenderer content={message.content} />
            )}
          </div>
        )}
        {/* Copy the raw markdown source, like the assistant button: copying
            the rendered HTML by hand loses the formatting. */}
        {showCopyButton && message.content && (
          <div className="flex items-stretch gap-2">
            <button
              type="button"
              onClick={() => {
                navigator.clipboard?.writeText(message.content);
              }}
              className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15"
            >
              <Copy size={12} />
              Copiar
            </button>
          </div>
        )}
        {audioPlayers.map((player) => (
          <div key={player.key} style={{ width: "100%", minHeight: "54px" }}>
            <AudioPlayer
              src={player.src}
              preload={player.src.startsWith("blob:") ? "auto" : "metadata"}
              normalizeToWav={player.normalizeToWav}
            />
          </div>
        ))}
        {filesToShow.length > 0 && (
          <div className="flex flex-wrap justify-end gap-2">
            {filesToShow.map((file, idx) => {
              const label = file.name || "archivo";
              const url = downloadForFile ? downloadForFile(file, message) : undefined;
              const inner = (
                <>
                  <Paperclip size={14} className="shrink-0" />
                  <span className="truncate font-medium">{label}</span>
                </>
              );
              return url ? (
                <a
                  key={file.id ?? `${label}-${idx}`}
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={`Abrir ${label}`}
                  className="flex items-center gap-2 px-2 py-1 rounded-lg text-sm max-w-48 bg-app-bg-tertiary text-app-text hover:underline cursor-pointer"
                >
                  {inner}
                </a>
              ) : (
                <div
                  key={file.id ?? `${label}-${idx}`}
                  className="flex items-center gap-2 px-2 py-1 rounded-lg text-sm max-w-48 bg-app-bg-tertiary text-app-text"
                >
                  {inner}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Avatar gradient */}
      <div
        className="w-10 h-10 sm:w-10 sm:h-10 rounded-full shrink-0 flex items-center justify-center
                   bg-app-bg-tertiary text-app-text"
      >
        <User size={14} />
      </div>
    </div>
  );
}

export {
  TypingIndicator,
  ReasoningBlock,
  FileWarningBanner,
  FileChip,
  MarkdownRenderer,
  ToolCallBlock,
  MessageRow,
};
