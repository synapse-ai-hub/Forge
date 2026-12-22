import { useState, useCallback, useEffect, useRef } from "react";
import {
  ChatInterface,
  WELCOME_MESSAGE,
  type ChatInterfaceHandle,
} from "./chat/ChatInterface";
import { HistoryModal } from "./components/HistoryModal";
import { MetricsModal } from "./components/MetricsModal";
import TraceModal from "./components/TraceModal";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "./components/ui/dialog";
import { UsageTab } from "./components/UsageTab";
import { BillingTab } from "./components/BillingTab";
import { SetupScreen } from "./components/SetupScreen";
import { Sidebar } from "./components/Sidebar";
import sessionService, {
  DEFAULT_SESSION_CHAT_CONFIG,
  type SessionChatConfig,
  type SessionMessage,
  type SessionSummary,
  type ContentBlock,
  type RagSource,
} from "./services/sessionService";
import configService from "./services/configService";
import telegramService from "./services/telegramService";
import chatService from "./services/chatService";
import notificationService, { type AppNotification } from "./services/notificationService";
import { NotificationModal } from "./components/NotificationModal";
import { API_BASE_URL } from "./config/api";
import {
  AGENT_ITEMS_CHANGED_EVENT,
  BILLING_UPDATED_EVENT,
  FEEDBACK_UPDATED_EVENT,
  MODEL_CHANGED_EVENT,
  TELEGRAM_COMMANDS,
  WORKFLOW_RUN_EVENT,
} from "./utils/customEvents";

export type { ContentBlock };

/** Paso ordenado dentro de la tarjeta de un sub-agente (orden exacto de eventos). */
export type SubagentStep =
  | { kind: "reasoning"; content: string }
  | { kind: "text"; content: string }
  | { kind: "tool"; name: string; args: Record<string, any>; result?: any }
  | {
      kind: "media";
      block: Extract<ContentBlock, { type: "image" | "audio" | "video" }>;
    };

export interface SubagentEvent {
  child_session_id: string;
  agent_name: string;
  tool_calls?: Array<{ name: string; args: Record<string, any> }>;
  tool_results?: Array<{ name: string; result: any }>;
  content?: string;
  reasoning?: string;
  /** Pasos en el orden EXACTO en que ocurrieron los eventos (runtime y recarga). */
  steps?: SubagentStep[];
}

export interface Message {
  id: string;
  type: "user" | "assistant" | "system";
  content: string;
  isStreaming?: boolean;
  reasoning?: string;
  blocks?: ContentBlock[];
  /** Attached files for user messages (shown as chips) */
  files?: Array<{ id?: number; name: string; size?: number; mime_type?: string | null }>;
  /** Legacy – kept for backward compat during streaming */
  toolCalls?: Array<{ tool: string; parameters: Record<string, any> }>;
  toolResults?: Array<{ tool: string; result: any }>;
  subagentEvents?: Record<string, SubagentEvent>;
  /** RAG sources backing the ASCII citations (matched by source_number). */
  sources?: RagSource[];
  /** Turn of the session this answer belongs to (ties it to its feedback). */
  turn?: number;
  /** User message the guardrail blocked (rendered in red). */
  blocked?: boolean;
  /** Transient "retrying…" notice while streaming; never part of the answer. */
  retryNotice?: string | null;
}

/**
 * Check that a Telegram event payload carries a usable session chat config.
 *
 * @param value - Raw `chat_config` value from the event.
 * @returns True when it has the shape of a `SessionChatConfig`.
 */
function isSessionChatConfig(value: unknown): value is SessionChatConfig {
  if (typeof value !== "object" || value === null) return false;
  const cfg = value as Record<string, unknown>;
  if (cfg.version !== 1) return false;
  const target = cfg.target as Record<string, unknown> | null;
  const model = cfg.model as Record<string, unknown> | null;
  if (typeof target !== "object" || target === null) return false;
  if (target.type !== "router" && target.type !== "agent") return false;
  if (typeof model !== "object" || model === null) return false;
  if (typeof model.provider !== "string" || typeof model.model !== "string") return false;
  return (
    typeof cfg.resources === "object" &&
    cfg.resources !== null &&
    typeof cfg.context_window === "object" &&
    cfg.context_window !== null
  );
}

/** Generate a unique ID with safe fallback when crypto is unavailable. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).substring(2, 11)}`;
}

/** Map backend session messages to the frontend Message shape. */
function mapSessionMessages(raw: SessionMessage[], sessionId: string): Message[] {
  return raw.map((m) => ({
    // El backend numera las respuestas `turn-N` en cada sesión; sin el id de
    // sesión React reutiliza las burbujas (y el estado de sus tools) al cambiar.
    id: `${sessionId}:${m.id}`,
    type: m.type,
    turn: m.turn_number ?? undefined,
    content: m.type === "user" ? m.content : "",
    reasoning: m.reasoning ?? undefined,
    files: m.files ?? undefined,
    blocked: m.blocked ?? undefined,
    sources: m.sources ?? undefined,
    blocks: m.blocks ?? (
      // Fallback for old sessions without blocks: build from toolCalls + toolResults
      m.type === "assistant" && (m.toolCalls || m.content)
        ? buildLegacyBlocks(m.content, m.toolCalls ?? [], m.toolResults ?? [])
        : undefined
    ),
    // Keep legacy fields for backward compat during streaming
    toolCalls: m.toolCalls
      ? m.toolCalls.map((tc) => ({
          tool: tc.name ?? "unknown",
          parameters: tc.args ?? {},
        }))
      : undefined,
    toolResults: m.toolResults
      ? m.toolResults.map((tr) => ({
          tool: tr.tool_name ?? "unknown",
          result: tr.result ?? {},
        }))
      : undefined,
  }));
}

/** Build blocks from the legacy flat toolCalls+toolResults format (old sessions). */
function buildLegacyBlocks(
  content: string,
  toolCalls: Array<{ name: string; args: Record<string, any> }>,
  toolResults: Array<{ tool_name?: string; result: any }>,
): ContentBlock[] {
  const blocks: ContentBlock[] = [];
  if (content) {
    blocks.push({ type: "text", content });
  }
  toolCalls.forEach((tc, i) => {
    const result =
      i < toolResults.length ? toolResults[i].result : undefined;
    blocks.push({
      type: "tool",
      name: tc.name ?? "unknown",
      args: tc.args ?? {},
      result,
    });
  });
  return blocks;
}

function App() {
  const [messages, setMessages] = useState<Message[]>([WELCOME_MESSAGE]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showSidebarMenu, setShowSidebarMenu] = useState(false);

  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [sessionSummary, setSessionSummary] = useState<SessionSummary | null>(null);
  const [chatConfig, setChatConfig] = useState<SessionChatConfig>(DEFAULT_SESSION_CHAT_CONFIG);
  const [configPersistedSessionId, setConfigPersistedSessionId] = useState<string | null>(null);
  const [configSaveError, setConfigSaveError] = useState<string | null>(null);
  const [refreshTrigger, setRefreshTrigger] = useState(0);
  const [showMetrics, setShowMetrics] = useState(false);
  const [showTraces, setShowTraces] = useState(false);
  const [showUsage, setShowUsage] = useState(false);
  const [showBilling, setShowBilling] = useState(false);
  const [verboseMode, setVerboseMode] = useState<boolean>(
    () => localStorage.getItem("verboseMode") === "true"
  );
  const [telegramEnabled, setTelegramEnabled] = useState(false);
  const [telegramCountdown, setTelegramCountdown] = useState<number | null>(null);
  /* Header bell notifications: persisted in the backend (workflow runs and
   * scheduled-task executions). */
  const [notifications, setNotifications] = useState<AppNotification[]>([]);

  useEffect(() => {
    notificationService.list().then(setNotifications).catch(() => {});
  }, []);

  /* A play on any audio/video pauses every other media element on the
   * page, so players never overlap. The "play" event does not bubble,
   * so it is captured at the document level; this also covers raw
   * <audio>/<video> tags rendered inside markdown HTML. */
  useEffect(() => {
    const onPlayCapture = (event: Event) => {
      const current = event.target as HTMLMediaElement | null;
      if (!current || (current.tagName !== "AUDIO" && current.tagName !== "VIDEO")) return;
      document.querySelectorAll("audio, video").forEach((el) => {
        if (el !== current) (el as HTMLMediaElement).pause();
      });
    };
    document.addEventListener("play", onPlayCapture, true);
    return () => document.removeEventListener("play", onPlayCapture, true);
  }, []);

  /* Opening the bell: refresh the list, then mark everything as read. */
  const handleOpenNotifications = useCallback(async () => {
    try {
      setNotifications(await notificationService.list());
      await notificationService.markAllRead();
      setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    } catch {
      /* The list stays as it was; the next open retries. */
    }
  }, []);

  const handleDeleteNotification = useCallback(async (id: number) => {
    try {
      await notificationService.remove(id);
      setNotifications((prev) => prev.filter((n) => n.id !== id));
    } catch {
      /* Keep the notification if the backend could not delete it. */
    }
  }, []);

  const handleClearNotifications = useCallback(async () => {
    try {
      await notificationService.clear();
      setNotifications([]);
    } catch {
      /* Keep the list if the backend could not clear it. */
    }
  }, []);

  /* Initial setup screen: shown on first launch only (until the user saves
   * a valid API key or skips it). Shown even when Ollama is available:
   * nothing runs by default, the user must configure explicitly. */
  const [setupState, setSetupState] = useState<"loading" | "setup" | "ready">("loading");

  const checkSetup = useCallback(async () => {
    try {
      const data = await configService.getSetupCompleted();
      setSetupState(data.completed ? "ready" : "setup");
    } catch {
      // Backend unreachable: show the normal app (it surfaces its own errors).
      setSetupState("ready");
    }
  }, []);

  const handleSetupDone = useCallback(() => {
    configService.markSetupCompleted().catch(() => {});
    setSetupState("ready");
  }, []);

  useEffect(() => {
    checkSetup();
  }, [checkSetup]);

  const initialLoadRef = useRef(true);
  const chatRef = useRef<ChatInterfaceHandle>(null);
  const createWindowRef = useRef<Window | null>(null);
  const configSaveChainRef = useRef(Promise.resolve());
  const sessionLoadSequenceRef = useRef(0);
  const currentSessionIdRef = useRef<string | null>(null);
  const chatConfigRef = useRef(chatConfig);
  chatConfigRef.current = chatConfig;

  // Load persisted verbose mode from backend on mount
  useEffect(() => {
    configService.getVerbose().then((vm) => {
      if (!initialLoadRef.current) return; // stale: user already toggled
      initialLoadRef.current = false;
      setVerboseMode(vm);
      localStorage.setItem("verboseMode", String(vm));
    }).catch(() => {
      // Fallback to localStorage value if backend not reachable
      initialLoadRef.current = false;
    });
  }, []);

  // Heartbeat: ping backend every 10s so watchdog knows frontend is alive
  useEffect(() => {
    const interval = setInterval(() => {
      fetch(`${API_BASE_URL}/api/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    }, 10000);
    // Initial ping
    fetch(`${API_BASE_URL}/api/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    return () => clearInterval(interval);
  }, []);

  const handleVerboseModeChange = useCallback((val: boolean) => {
    initialLoadRef.current = false;
    setVerboseMode(val);
    localStorage.setItem("verboseMode", String(val));
    configService.setVerbose(val).catch((err) => {
      console.error("Error persistiendo verbose mode:", err);
    });
  }, []);

  // Load persisted Telegram state from backend on mount
  useEffect(() => {
    telegramService
      .getStatus()
      .then(setTelegramEnabled)
      .catch(() => {});
  }, []);

const handleTelegramToggle = useCallback((val: boolean) => {
    if (val) {
      // Enable the backend immediately so the bot starts polling and discards
      // any messages that arrived while it was off. The popup countdown only
      // blocks the user from sending during that discard window.
      setTelegramEnabled(true);
      telegramService.toggle(true).catch((err) => {
        console.error("Error persistiendo Telegram toggle:", err);
      });
      setTelegramCountdown(3);
    } else {
      setTelegramEnabled(false);
      telegramService.toggle(false).catch((err) => {
        console.error("Error persistiendo Telegram toggle:", err);
      });
    }
  }, []);

  // Countdown: only hides the popup when it reaches 0 (backend already enabled).
  useEffect(() => {
    if (telegramCountdown === null) return;
    if (telegramCountdown <= 0) {
      setTelegramCountdown(null);
      return;
    }
    const t = setTimeout(() => {
      setTelegramCountdown((c) => (c === null ? null : c - 1));
    }, 1000);
    return () => clearTimeout(t);
  }, [telegramCountdown]);

  const handleNewChat = useCallback(() => {
    sessionLoadSequenceRef.current += 1;
    currentSessionIdRef.current = null;
    setCurrentSessionId(null);
    setChatConfig((prev) => ({
      ...DEFAULT_SESSION_CHAT_CONFIG,
      model: prev.model,
    }));
    setConfigPersistedSessionId(null);
    setConfigSaveError(null);
    setSessionSummary(null);
    setMessages([WELCOME_MESSAGE]);
    setIsStreaming(false);
    setRefreshTrigger((t) => t + 1);
    // Reset the context-window gauge and tokens text to 0 for the new session
    chatRef.current?.setContextInfo({ contextWindow: null, tokensUsed: 0, percent: 0, totalTurns: 0, loadedTurns: 0 });
    chatRef.current?.setContextLoading(false);
  }, []);

  const handleSessionStart = useCallback((id: string, fromTelegram: boolean = false) => {
    sessionLoadSequenceRef.current += 1;
    currentSessionIdRef.current = id;
    setCurrentSessionId(id);
    setConfigSaveError(null);
    setSessionSummary(null);
    if (!fromTelegram) {
      // Web new session: keep the config already chosen in the new-chat
      // state (target agent, resources, model...). The POST /api/chat
      // that follows creates the session row with this same config, so
      // mark it persisted: later changes update the DB right away.
      setConfigPersistedSessionId(id);
    } else {
      setConfigPersistedSessionId(null);
    }
    if (fromTelegram) {
      const requestSequence = sessionLoadSequenceRef.current;
      void sessionService.getSession(id).then((data) => {
        if (
          requestSequence !== sessionLoadSequenceRef.current ||
          currentSessionIdRef.current !== id
        ) return;
        setChatConfig(data.chat_config || DEFAULT_SESSION_CHAT_CONFIG);
        setConfigPersistedSessionId(id);
        setSessionSummary(data.summary ?? null);
      }).catch((err: unknown) => {
        console.error("Error cargando configuración de sesión de Telegram:", err);
      });
    }
    setRefreshTrigger((t) => t + 1);
    // Sync the new session as active so Telegram knows it (single source of truth)
    telegramService.setActiveSession(id).catch(() => {});
  }, []);

  const handleSelectSession = useCallback(async (id: string) => {
    if (id === currentSessionId) return;
    const requestSequence = ++sessionLoadSequenceRef.current;
    chatRef.current?.setContextLoading(true);
    try {
      const data = await sessionService.getSession(id);
      if (requestSequence !== sessionLoadSequenceRef.current) return;
      currentSessionIdRef.current = id;
      setCurrentSessionId(id);
      setChatConfig(data.chat_config || DEFAULT_SESSION_CHAT_CONFIG);
      setConfigPersistedSessionId(id);
      setConfigSaveError(null);
      setMessages([WELCOME_MESSAGE, ...mapSessionMessages(data.messages, id)]);
      setSessionSummary(data.summary ?? null);
      setIsStreaming(false);
      // Restore the context-window gauge from the saved session data
      const ctx = data.context;
      if (ctx) {
        chatRef.current?.setContextInfo({
          contextWindow: ctx.context_window ?? null,
          tokensUsed: ctx.prompt_tokens ?? null,
          percent: ctx.percent ?? null,
          totalTurns: ctx.total_turns ?? null,
          loadedTurns: ctx.loaded_turns ?? null,
        });
      }
      // Sync the active session to Telegram (single source of truth in DB)
      telegramService.setActiveSession(id).catch(() => {});
    } catch (err) {
      console.error("Error cargando la sesión:", err);
      if (requestSequence === sessionLoadSequenceRef.current) {
        chatRef.current?.setContextLoading(false);
      }
    }
    // On success the gauge loading ends inside ChatInterface's
    // loadContextWindow (fired by the session change), so the spinner
    // shows continuously from click until the gauge values are ready.
  }, [currentSessionId]);

  // Manual summary (/resumen): generate it server-side, then reload the
  // session so the collapsible and the gauge reflect the new summary.
  // Returns an error message for the composer, or null on success.
  const handleSummarize = useCallback(async (): Promise<string | null> => {
    const id = currentSessionIdRef.current;
    if (!id) return "No hay una sesión activa para resumir.";
    try {
      await sessionService.summarizeSession(id);
      const data = await sessionService.getSession(id);
      if (currentSessionIdRef.current !== id) return null;
      setSessionSummary(data.summary ?? null);
      setMessages([WELCOME_MESSAGE, ...mapSessionMessages(data.messages, id)]);
      const ctx = data.context;
      if (ctx) {
        chatRef.current?.setContextInfo({
          contextWindow: ctx.context_window ?? null,
          tokensUsed: ctx.prompt_tokens ?? null,
          percent: ctx.percent ?? null,
          totalTurns: ctx.total_turns ?? null,
          loadedTurns: ctx.loaded_turns ?? null,
        });
      }
      return null;
    } catch (err) {
      console.error("Error generando el resumen:", err);
      if (currentSessionIdRef.current !== id) return null;
      return err instanceof Error ? err.message : "No se pudo generar el resumen.";
    }
  }, []);

  // Auto-summary finished server-side mid-turn: refresh only the summary
  // and the gauge. Messages are NOT reloaded (the in-progress turn and
  // its optimistic rows must survive); the covered turns disappear via
  // the render filter once sessionSummary updates.
  const handleSummaryAvailable = useCallback(async (): Promise<void> => {
    const id = currentSessionIdRef.current;
    if (!id) return;
    try {
      const data = await sessionService.getSession(id);
      if (currentSessionIdRef.current !== id) return;
      setSessionSummary(data.summary ?? null);
      const ctx = data.context;
      if (ctx) {
        chatRef.current?.setContextInfo({
          contextWindow: ctx.context_window ?? null,
          tokensUsed: ctx.prompt_tokens ?? null,
          percent: ctx.percent ?? null,
          totalTurns: ctx.total_turns ?? null,
          loadedTurns: ctx.loaded_turns ?? null,
        });
      }
    } catch (err) {
      console.error("Error refrescando el resumen de la sesión:", err);
    }
  }, []);

  // After a turn deletion the server renumbers later turns: reload the
  // messages, the summary and the gauge from the session payload.
  const handleTurnDeleted = useCallback(async (): Promise<void> => {
    const id = currentSessionIdRef.current;
    if (!id) return;
    setRefreshTrigger((t) => t + 1);
    try {
      const data = await sessionService.getSession(id);
      if (currentSessionIdRef.current !== id) return;
      setMessages([WELCOME_MESSAGE, ...mapSessionMessages(data.messages, id)]);
      setSessionSummary(data.summary ?? null);
      const ctx = data.context;
      if (ctx) {
        chatRef.current?.setContextInfo({
          contextWindow: ctx.context_window ?? null,
          tokensUsed: ctx.prompt_tokens ?? null,
          percent: ctx.percent ?? null,
          totalTurns: ctx.total_turns ?? null,
          loadedTurns: ctx.loaded_turns ?? null,
        });
      }
    } catch (err) {
      console.error("Error recargando la sesión tras eliminar el turno:", err);
    }
  }, []);

  const persistSessionConfig = useCallback((sessionId: string, next: SessionChatConfig) => {
    configSaveChainRef.current = configSaveChainRef.current.then(async () => {
      try {
        await sessionService.saveSessionConfig(sessionId, next);
        if (currentSessionIdRef.current === sessionId) setConfigSaveError(null);
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : "No se pudo guardar la configuración.";
        console.error("Error guardando configuración de sesión:", err);
        if (currentSessionIdRef.current === sessionId) setConfigSaveError(message);
      }
    });
  }, []);

  const handleChatConfigChange = useCallback((next: SessionChatConfig) => {
    setChatConfig(next);
    setConfigSaveError(null);
    if (!currentSessionId || configPersistedSessionId !== currentSessionId) return;
    persistSessionConfig(currentSessionId, next);
  }, [currentSessionId, configPersistedSessionId, persistSessionConfig]);

  const handleSessionEnd = useCallback((
    endedSessionId?: string,
    usedCurrentConfig: boolean = true,
    requestAccepted: boolean = true,
  ) => {
    setRefreshTrigger((t) => t + 1);
    if (
      !usedCurrentConfig ||
      !requestAccepted ||
      !endedSessionId ||
      endedSessionId !== currentSessionIdRef.current
    ) return;
    setConfigPersistedSessionId(endedSessionId);
    persistSessionConfig(endedSessionId, chatConfigRef.current);
  }, [persistSessionConfig]);

  const handleSessionTitleUpdate = useCallback((id: string, title: string) => {
    setRefreshTrigger((t) => t + 1);
  }, []);

  const handleToggleSidebarMenu = useCallback(() => {
    setShowSidebarMenu((prev) => !prev);
  }, []);

  /* Clicking a notification opens a window with its complete output. */
  const [openedNotification, setOpenedNotification] = useState<AppNotification | null>(null);
  /**
   * Open the window with the complete output of a notification.
   *
   * @param n - Notification the user clicked.
   */
  const handleSelectNotification = useCallback((n: AppNotification): void => {
    setOpenedNotification(n);
  }, []);
  /** Close the window of the notification. */
  const handleCloseNotification = useCallback((): void => setOpenedNotification(null), []);
  /* "Revisar con el agente": the new conversation (with the output) shows up in the sidebar. */
  /**
   * Show the conversation created by "Revisar con el agente" in the sidebar and open it.
   *
   * @param sessionId - Session created with the output as context.
   */
  const handleReviewed = useCallback(
    (sessionId: string): void => {
      setRefreshTrigger((t) => t + 1);
      handleSelectSession(sessionId);
    },
    [handleSelectSession]
  );

  // Listen to backend events (SSE) so Telegram messages/commands run the
  // exact same chat flow as if the user had typed in the web UI.
  useEffect(() => {
    const es = new EventSource(`${API_BASE_URL}/api/events`);
    let connectedBefore = false;
    es.onopen = () => {
      // The events emitted while the connection was down (a backend restart)
      // are lost: on reconnect, ask for the current state instead.
      if (connectedBefore) {
        notificationService.list().then(setNotifications).catch((err: unknown) => {
          console.error("Error recargando notificaciones al reconectar:", err);
        });
        window.dispatchEvent(new CustomEvent(WORKFLOW_RUN_EVENT));
        setRefreshTrigger((t) => t + 1);
      }
      connectedBefore = true;
    };
    es.onmessage = (ev) => {
      let data: any;
      try {
        data = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (data.type === "telegram_message") {
        const content: string = data.content || "";
        const chatId: string = data.chat_id != null ? String(data.chat_id) : "";
        const sessionId: string | null = data.session_id || null;
        const pendingConfig: unknown = (data as any).chat_config;
        const telegramChatConfig: SessionChatConfig | null = isSessionChatConfig(pendingConfig)
          ? pendingConfig
          : null;
        const rawFiles: Array<{ b64?: string; name?: string; mime?: string }> =
          Array.isArray((data as { files?: unknown }).files)
            ? (data as { files: Array<{ b64?: string; name?: string; mime?: string }> }).files
            : [];
        const files: File[] = [];
        for (const f of rawFiles) {
          try {
            const b64: string = f?.b64 || "";
            if (!b64) continue;
            const bin = atob(b64);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            files.push(new File([bytes], f?.name || "archivo", { type: f?.mime || "application/octet-stream" }));
          } catch (err) {
            console.error("Error al decodificar archivo adjunto de Telegram:", err);
            continue;
          }
        }
        if (content || files.length > 0) {
          chatRef.current?.sendMessage(
            content,
            chatId,
            sessionId,
            files.length > 0 ? files : undefined,
            undefined,
            undefined,
            telegramChatConfig,
          );
        }
      } else if (data.type === "telegram_command") {
        const command: string = data.command || "";
        if (command === TELEGRAM_COMMANDS.nueva) {
          handleNewChat();
        } else if (command === TELEGRAM_COMMANDS.detener) {
          chatService.cancelStream();
          setIsStreaming(false);
        } else if (command === TELEGRAM_COMMANDS.usar) {
          const sessionId: string | null = data.session_id || null;
          if (sessionId) {
            handleSelectSession(sessionId);
          }
        } else if (command === TELEGRAM_COMMANDS.borrar) {
          // Mirror the human delete path: when the deleted session is the
          // open one, run the same new-conversation flow as the UI button
          // (cancels the stream and resolves any pending memory approval);
          // otherwise just refresh the list.
          const deletedSessionId: string | null = data.session_id || null;
          if (deletedSessionId && deletedSessionId === currentSessionIdRef.current) {
            if (chatRef.current?.newConversation) {
              chatRef.current.newConversation();
            } else {
              handleNewChat();
            }
          } else {
            setRefreshTrigger((t) => t + 1);
          }
        } else if (command === TELEGRAM_COMMANDS.renombrar) {
          setRefreshTrigger((t) => t + 1);
        } else if (command === TELEGRAM_COMMANDS.recursos || command === TELEGRAM_COMMANDS.agente || command === TELEGRAM_COMMANDS.limite || command === TELEGRAM_COMMANDS.resumen || command === TELEGRAM_COMMANDS.modelo || command === TELEGRAM_COMMANDS.proveedor || command === TELEGRAM_COMMANDS.parametros) {
          // Telegram changed the session chat_config through the real
          // PUT /api/sessions/{id}/config route: reload it like a human
          // reselecting the session, so the panels update without refresh.
          const changedSessionId: string | null = data.session_id || null;
          if (changedSessionId && changedSessionId === currentSessionIdRef.current) {
            sessionService.getSession(changedSessionId).then((sessionData) => {
              if (currentSessionIdRef.current !== changedSessionId) return;
              const nextConfig = sessionData.chat_config || DEFAULT_SESSION_CHAT_CONFIG;
              setChatConfig(nextConfig);
              setConfigPersistedSessionId(changedSessionId);
              // Same CustomEvent the config-tab path dispatches when a human
              // applies a model, so the gauge and the capabilities refresh
              // without a manual reload (a source other than "config-tab" so
              // ConfigTab does not ignore it as its own echo).
              const nextModel: unknown = nextConfig.model?.model;
              const nextProvider: unknown = nextConfig.model?.provider;
              if (typeof nextModel === "string" && typeof nextProvider === "string") {
                window.dispatchEvent(
                  new CustomEvent(MODEL_CHANGED_EVENT, {
                    detail: { model: nextModel, provider: nextProvider, source: "telegram" },
                  }),
                );
              }
            }).catch((err: unknown) => {
              console.error("Error recargando configuración tras cambio de Telegram:", err);
            });
          }
        } else if (command === TELEGRAM_COMMANDS.facturacion) {
          window.dispatchEvent(new CustomEvent(BILLING_UPDATED_EVENT));
        } else if (command === TELEGRAM_COMMANDS.notificaciones) {
          notificationService.list().then(setNotifications).catch((err: unknown) => {
            console.error("Error recargando notificaciones tras comando de Telegram:", err);
          });
        } else if (command === TELEGRAM_COMMANDS.feedback) {
          window.dispatchEvent(
            new CustomEvent(FEEDBACK_UPDATED_EVENT, {
              detail: {
                session_id: data.session_id || null,
                turn: data.turn,
                feedback_type: data.feedback_type,
              },
            }),
          );
        } else if (command === TELEGRAM_COMMANDS.crear) {
          if (!data.kind) return;
          window.dispatchEvent(
            new CustomEvent(AGENT_ITEMS_CHANGED_EVENT, {
              detail: { kind: data.kind },
            }),
          );
        } else if (command === TELEGRAM_COMMANDS.mcp) {
          window.dispatchEvent(
            new CustomEvent(AGENT_ITEMS_CHANGED_EVENT, {
              detail: { kind: "mcp" },
            }),
          );
        } else if (command === TELEGRAM_COMMANDS.verbose) {
          configService.getVerbose().then((vm) => {
            setVerboseMode(vm);
            localStorage.setItem("verboseMode", String(vm));
          }).catch((err: unknown) => {
            console.error("Error recargando verbose tras comando de Telegram:", err);
          });
        }
      } else if (data.type === "telegram_pending_config") {
        // Telegram set config without an open session: mirror it in the new
        // chat local config (same as a human changing it before the first
        // message). Ignored when a session is already open.
        if (currentSessionIdRef.current) {
          // A session is open: nothing to reflect.
        } else {
          const pending: unknown = (data as any).chat_config;
          if (isSessionChatConfig(pending)) {
            setChatConfig(pending);
          }
        }
      } else if (data.type === "session_title") {
        const sessionId: string | null = data.session_id || null;
        const title: string = data.content || "";
        if (sessionId && title) {
          handleSessionTitleUpdate(sessionId, title);
        }
      } else if (data.type === "model_changed") {
        // Broadcast by the backend whenever the persisted model changes
        // (Telegram, the /api/config/models/select endpoint, or any future
        // caller). Dispatch the same CustomEvent the local UI path uses, so
        // every subscriber — gauge (ChatInterface), ConfigTab dropdown,
        // etc. — refreshes in lockstep.
        window.dispatchEvent(
          new CustomEvent(MODEL_CHANGED_EVENT, { detail: data.content }),
        );
      } else if (data.type === "notification") {
        // A workflow run or a scheduled task finished: persisted by the
        // backend. Add it to the bell (a run never opens a session).
        const incoming = data.content as AppNotification;
        setNotifications((prev) =>
          prev.some((n) => n.id === incoming.id) ? prev : [incoming, ...prev]
        );
      } else if (data.type === "workflow_run") {
        // A workflow run changed state: tell the workflow cards.
        window.dispatchEvent(new CustomEvent(WORKFLOW_RUN_EVENT, { detail: data.content }));
      } else if (data.type === "telegram_create") {
        // Telegram as remote control ("or"): open/close the same create window
        // (skill.html / rag.html / tool.html) the user would open from the web UI.
        const kind: string = data.kind || "";
        const action: string = data.action || "";
        const base = window.location.origin;
        if (action === "open") {
          const page =
            kind === "rag"
              ? "rag.html"
              : kind === "skill"
                ? "skill.html"
                : kind === "tool"
                  ? "tool.html"
                  : kind === "agent"
                    ? "agent.html"
                    : null;
          if (page) {
            if (createWindowRef.current) {
              createWindowRef.current.close();
            }
            const url = new URL(`${base}/${page}`);
            url.searchParams.set("session_model", chatConfigRef.current.model.model);
            url.searchParams.set("session_provider", chatConfigRef.current.model.provider);
            createWindowRef.current = window.open(url.toString(), "_blank");
          }
        } else if (action === "close") {
          if (createWindowRef.current) {
            createWindowRef.current.close();
          }
          createWindowRef.current = null;
        }
      }
    };
    es.onerror = () => {
      // EventSource reconnects automatically; nothing to do here.
    };
    return () => es.close();
  }, [handleNewChat, handleSessionTitleUpdate, handleSelectSession]);

  if (setupState === "loading") {
    return <div className="h-screen bg-app-bg" />;
  }

  if (setupState === "setup") {
    return <SetupScreen onDone={handleSetupDone} />;
  }

  return (
    <div className="h-screen bg-app-bg flex">
      <Sidebar
        activeSessionId={currentSessionId}
        chatConfig={chatConfig}
        onChatConfigChange={handleChatConfigChange}
        configSaveError={configSaveError}
        onSelectSession={handleSelectSession}
        onNewChat={handleNewChat}
        refreshTrigger={refreshTrigger}
        verboseMode={verboseMode}
        onVerboseModeChange={handleVerboseModeChange}
      />

      <div className="flex-1 min-w-0">
        <ChatInterface
          ref={chatRef}
          messages={messages}
          setMessages={setMessages}
          isStreaming={isStreaming}
          setIsStreaming={setIsStreaming}
          onShowHistory={() => setShowHistory(true)}
          onToggleSidebar={handleToggleSidebarMenu}
          sessionId={currentSessionId}
          chatConfig={chatConfig}
          onChatConfigChange={handleChatConfigChange}
          configSaveError={configSaveError}
          onSessionStart={handleSessionStart}
          onNewChat={handleNewChat}
          onSessionEnd={handleSessionEnd}
          onShowMetrics={() => setShowMetrics(true)}
          onShowTraces={() => setShowTraces(true)}
          onShowUsage={() => setShowUsage(true)}
          onShowBilling={() => setShowBilling(true)}
          onSessionTitleUpdate={handleSessionTitleUpdate}
          verboseMode={verboseMode}
          telegramEnabled={telegramEnabled}
          onTelegramToggle={handleTelegramToggle}
          notifications={notifications}
          onOpenNotifications={handleOpenNotifications}
          onDeleteNotification={handleDeleteNotification}
          onClearNotifications={handleClearNotifications}
          onSelectNotification={handleSelectNotification}
          onSummarize={handleSummarize}
          onSummaryAvailable={handleSummaryAvailable}
          onTurnDeleted={handleTurnDeleted}
          summary={sessionSummary}
        />
      </div>

      <NotificationModal
        notification={openedNotification}
        onClose={handleCloseNotification}
        onReviewed={handleReviewed}
      />

      <HistoryModal
        open={showHistory}
        onClose={() => setShowHistory(false)}
      />

      <MetricsModal
        open={showMetrics}
        onClose={() => setShowMetrics(false)}
      />

      <Dialog open={showTraces} onOpenChange={(o) => { if (!o) setShowTraces(false); }}>
        <DialogContent className="flex h-[min(750px,92vh)] w-[min(1260px,95vw)] max-w-[1260px] flex-col gap-0 p-0">
          <DialogHeader className="px-6 pt-6 pb-4">
            <DialogTitle>Análisis de Trazas de Agentes</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-hidden px-6 pb-6">
            <TraceModal onClose={() => setShowTraces(false)} />
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={showUsage} onOpenChange={(o) => { if (!o) setShowUsage(false); }}>
        <DialogContent className="flex h-[620px] max-w-4xl w-[720px] flex-col gap-0 p-0">
          <DialogHeader className="px-6 pt-6 pb-4">
            <DialogTitle>Uso</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">
            <UsageTab />
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={showBilling} onOpenChange={(o) => { if (!o) setShowBilling(false); }}>
        <DialogContent className="flex h-[620px] max-w-4xl w-[720px] flex-col gap-0 p-0">
          <DialogHeader className="px-6 pt-6 pb-4">
            <DialogTitle>Facturación</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">
            <BillingTab />
          </div>
        </DialogContent>
      </Dialog>

      {/* Popup de activación de Telegram con contador regresivo */}      {telegramCountdown !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="rounded-2xl bg-white p-6 shadow-xl text-center">
            <div className="text-sm font-semibold text-app-text mb-2">
              Activando Telegram...
            </div>
            <div className="text-5xl font-bold text-app-primary">
              {telegramCountdown}
            </div>
            <div className="text-xs text-app-text-secondary mt-2">
              Esperá para que el bot se sincronice
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
