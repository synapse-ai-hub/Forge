import {
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useCallback,
  useMemo,
  forwardRef,
  useImperativeHandle,
  type ClipboardEvent,
  type KeyboardEvent,
  type ForwardedRef,
} from "react";
import {
  Send,
  Square,
  Mic,
  LoaderCircle,
  Paperclip,
  Search,
  Menu,
  BarChart3,
  GitBranch,
  TrendingUp,
  DollarSign,
  LogOut,
  BookOpen,
  Bell,
  CheckCircle2,
  XCircle,
  X,
  Trash2,
  ChevronDown,
  Copy,
  Pencil,
} from "lucide-react";
import LogoImage from "../assets/logo_cliente.png";
import chatService from "../services/chatService";
import configService from "../services/configService";
import type { AgentInfo } from "../services/configService";
import { API_BASE_URL } from "../config/api";
import sessionService, {
  type SessionChatConfig,
  type SessionMessage,
  type SessionSummary,
  type RagSource,
} from "../services/sessionService";
import approvalService from "../services/approvalService";
import { MemoryApprovalModal, type PendingMemoryApproval } from "../components/MemoryApprovalModal";
import type { AppNotification } from "../services/notificationService";
import { Button } from "../components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { useMediaInputSupport } from "../hooks/useMediaInputSupport";
import { useAudioPreviewBlocks } from "../hooks/useAudioPreviewBlocks";
import { recordingToWav } from "../utils/audioRecording";
import { MODEL_CHANGED_EVENT } from "../utils/customEvents";
import {
  getSupportedAudioMimeType,
  getPastedImageFiles,
  isSupportedAudioFile,
  isSupportedImageFile,
  isSupportedVideoFile,
} from "../utils/fileAttachments";
import { FileChip, FileWarningBanner, MarkdownRenderer, MessageRow, TypingIndicator } from "../components/chatBlocks";
import { isSafeHttpUrl } from "../components/SourceCitationModal";
import { ContextGauge } from "../components/ContextGauge";
import { useSessionFeedback } from "./useSessionFeedback";
import type { Message, SubagentEvent, SubagentStep, ContentBlock } from "../App";

/* ------------------------------------------------------------------ */
/*  Exported welcome message for App initialization                   */
/* ------------------------------------------------------------------ */

export const WELCOME_MESSAGE: Message = {
  id: "welcome",
  type: "assistant",
  content: `¡Hola! Soy el **asistente de <tarea>nombre_tarea</tarea> de <cliente>nombre_cliente</cliente>**. 👋


¿En qué puedo ayudarte hoy?`,
};

/* ------------------------------------------------------------------ */
/*  Constants                                                         */
/* ------------------------------------------------------------------ */



const MAX_FILE_SIZE = 10 * 1024 * 1024; // 10 MB per file
const MAX_VIDEO_FILE_SIZE = 100 * 1024 * 1024; // 100 MB per video
const MAX_AUDIO_INPUT_SIZE = 25_000_000;
const MAX_FILES = 10;
const MAX_TOTAL_SIZE = 100 * 1024 * 1024; // 100 MB total
const MAX_TELEGRAM_QUEUE = 5;
const CHAT_INPUT_MAX_HEIGHT = 180;
const EMPTY_SLASH_COMMAND_LIST: Array<{ name: string; desc: string; kind: "agent" }> = [];

/* ------------------------------------------------------------------ */
/*  Helpers                                                           */
/* ------------------------------------------------------------------ */

/** Generate a unique ID with safe fallback when crypto is unavailable. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).substring(2, 11)}`;
}

/** Format a local ISO timestamp as ``dd/mm/yyyy HH:MM`` (empty when invalid). */
function formatNotificationDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/* ------------------------------------------------------------------ */
/*  Seed per-agent session resources from the agent YAML              */
/* ------------------------------------------------------------------ */

/**
 * Seed the session entry for an agent from its YAML resources.
 *
 * Only fills `agent_resources[agent.name]` when the session has no entry
 * for that agent yet; existing entries (including user edits) are never
 * touched. The values are the same `resources` payload the agents endpoint
 * serves, so the panel shows the YAML permissions and the runtime (which
 * already falls back to the YAML when nothing is selected) agrees.
 *
 * @param cfg - Current session chat config.
 * @param agent - Agent whose YAML resources seed the entry.
 * @returns The same config when an entry exists, or a seeded copy.
 */
function seedAgentResources(cfg: SessionChatConfig, agent: AgentInfo): SessionChatConfig {
  if (cfg.agent_resources?.[agent.name]) return cfg;
  return {
    ...cfg,
    agent_resources: {
      ...(cfg.agent_resources || {}),
      [agent.name]: {
        agentes: [...(agent.resources.agentes ?? [])],
        tools: [...(agent.resources.tools ?? [])],
        skills: [...(agent.resources.skills ?? [])],
        rag: [...(agent.resources.rag ?? [])],
        templates: [...(agent.resources.templates ?? [])],
        mcp: [...(agent.resources.mcp ?? [])],
      },
    },
  };
}

/* ------------------------------------------------------------------ */
/*  Main Component                                                    */
/* ------------------------------------------------------------------ */

/**
 * Normalize the SSE `sources` payload into a list of RAG sources.
 *
 * @param raw - Raw `content` of the `sources` event.
 * @returns The normalized sources, or null when the payload is unusable.
 */
function parseRagSources(raw: unknown): RagSource[] | null {
  try {
    const container =
      typeof raw === "object" && raw !== null && "sources" in raw
        ? (raw as { sources: unknown }).sources
        : raw;
    if (!Array.isArray(container)) return null;
    return container.map((item) => {
      const entry =
        typeof item === "object" && item !== null
          ? (item as Record<string, unknown>)
          : {};
      return {
        id: typeof entry.id === "string" ? entry.id : "",
        collection:
          typeof entry.collection === "string" && entry.collection
            ? entry.collection
            : null,
        url:
          typeof entry.url === "string" && isSafeHttpUrl(entry.url)
            ? entry.url
            : null,
        filename: typeof entry.filename === "string" ? entry.filename : "",
        chunk_number:
          typeof entry.chunk_number === "number" ? entry.chunk_number : 0,
        source_number:
          typeof entry.source_number === "number" &&
          Number.isInteger(entry.source_number) &&
          entry.source_number >= 1
            ? entry.source_number
            : null,
        excerpt: typeof entry.excerpt === "string" ? entry.excerpt : undefined,
      };
    });
  } catch {
    return null;
  }
}

interface ChatInterfaceProps {
  messages: Message[];
  setMessages: React.Dispatch<React.SetStateAction<Message[]>>;
  isStreaming: boolean;
  setIsStreaming: React.Dispatch<React.SetStateAction<boolean>>;
  onShowHistory: () => void;
  sessionId: string | null;
  chatConfig: SessionChatConfig;
  onChatConfigChange: (config: SessionChatConfig) => void;
  configSaveError: string | null;
  onSessionStart: (id: string, fromTelegram?: boolean) => void;
  onNewChat: () => void;
  onSessionEnd?: (
    sessionId?: string,
    usedCurrentConfig?: boolean,
    requestAccepted?: boolean,
  ) => void;
  onShowMetrics: () => void;
  onShowTraces?: () => void;
  onShowUsage?: () => void;
  onShowBilling?: () => void;
  onSessionTitleUpdate?: (sessionId: string, title: string) => void;
  onToggleSidebar?: () => void;
  verboseMode: boolean;
  telegramEnabled: boolean;
  onTelegramToggle: (val: boolean) => void;
  /** Bell notifications (persisted): workflow runs and scheduled-task executions. */
  notifications?: AppNotification[];
  /** Called when the bell opens: the app marks every notification as read. */
  onOpenNotifications?: () => void;
  onDeleteNotification?: (id: number) => void;
  onClearNotifications?: () => void;
  /** Called when a notification is clicked (the app opens its complete output). */
  onSelectNotification?: (notification: AppNotification) => void;
  /** Manual summary (/resumen): returns an error message, or null on success. */
  onSummarize?: () => Promise<string | null>;
  /** Called when the server reports a fresh auto-summary mid-turn. */
  onSummaryAvailable?: () => Promise<void>;
  /** Called after a turn deletion: reloads messages, summary and gauge. */
  onTurnDeleted?: () => Promise<void>;
  /** Latest session summary, rendered as a collapsible above the turns it covers. */
  summary?: SessionSummary | null;
}

/**
 * A Telegram message waiting for the current stream to finish.
 */
interface QueuedTelegramMessage {
  /** Raw message text as received from Telegram. */
  content: string;
  /** Telegram chat id (origin marker). */
  chatId: string;
  /** Session id carried by the event, if any. */
  sessionId: string | null;
  /** Files carried by the event, if any. */
  files?: File[];
  /** Browser recording filename for native audio, if any. */
  nativeAudioFilename?: string | null;
  /** Optional composer reset callback. */
  onComposerReset?: () => void;
  /** Pending chat config carried by the event, if any. */
  telegramChatConfig?: SessionChatConfig | null;
}

export interface ChatInterfaceHandle {
  /**
   * Send a message programmatically (used by the Telegram bridge).
   *
   * @returns True when a turn started, false when the message was queued,
   *   empty, or rejected before streaming.
   */
  sendMessage: (
    text: string,
    telegramChatId?: string | null,
    telegramSessionId?: string | null,
    filesOverride?: File[],
    nativeAudioFilename?: string | null,
    onComposerReset?: () => void,
    /**
     * Pending config set from Telegram without a session: used as the
     * `chat_config` of the `POST /api/chat` that creates the session.
     */
    telegramChatConfig?: SessionChatConfig | null,
  ) => Promise<boolean>;
  /** Set the context-window gauge percentage (used on session reload). */
  setContextPercent: (percent: number) => void;
  /** Set the full context info (window, tokens used, percent) on session reload. */
  setContextInfo: (info: {
    contextWindow: number | null;
    tokensUsed: number | null;
    percent: number | null;
    totalTurns?: number | null;
    loadedTurns?: number | null;
  }) => void;
  /** Show or hide the context-window loading indicator. */
  setContextLoading: (loading: boolean) => void;
  /**
   * Start a new conversation (same path as the human button).
   *
   * Cancels the stream, resolves any pending memory approval and resets
   * the composer before delegating to onNewChat.
   */
  newConversation: () => void;
}

export const ChatInterface = forwardRef<ChatInterfaceHandle, ChatInterfaceProps>(
  function ChatInterface(
    {
      messages,
      setMessages,
      isStreaming,
      setIsStreaming,
      onShowHistory,
      sessionId,
      chatConfig,
      onChatConfigChange,
      configSaveError,
      onSessionStart,
      onNewChat,
      onSessionEnd,
      onShowMetrics,
      onShowTraces,
      onShowUsage,
      onShowBilling,
      onSessionTitleUpdate,
      verboseMode,
      telegramEnabled,
      onTelegramToggle,
      notifications = [],
      onOpenNotifications,
      onDeleteNotification,
      onClearNotifications,
      onSelectNotification,
      onSummarize,
      onSummaryAvailable,
      onTurnDeleted,
      summary,
    }: ChatInterfaceProps,
    ref: ForwardedRef<ChatInterfaceHandle>,
  ) {
  /* ---- state ---- */
  const [input, setInput] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [fileWarning, setFileWarning] = useState<string | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const summarizingRef = useRef(false);
  // True while a summary is being generated (manual /resumen or the
  // server-side auto-summary): drives the "Resumiendo..." typing.
  const [summarizing, setSummarizing] = useState(false);
  // True while a turn deletion (with renumbering) runs: blocks the textarea.
  const [deletingTurn, setDeletingTurn] = useState(false);
  const [turnDeleteError, setTurnDeleteError] = useState<string | null>(null);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const summaryDragStartRef = useRef<{ x: number; y: number } | null>(null);
  // In-place summary editing: the summary text itself becomes editable
  // (no textarea); only the content changes, never the spend.
  const [summaryEditing, setSummaryEditing] = useState(false);
  const [summaryConfirmDelete, setSummaryConfirmDelete] = useState(false);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const summaryEditRef = useRef<HTMLDivElement | null>(null);
  // A summary error belongs to the session that produced it.
  useEffect(() => {
    setSummaryError(null);
    setTurnDeleteError(null);
    setSummaryOpen(false);
    setSummaryEditing(false);
    setSummaryConfirmDelete(false);
    setSummaryBusy(false);
  }, [sessionId]);
  // Seed the editable region with the current summary text.
  useEffect(() => {
    if (summaryEditing && summaryEditRef.current) {
      summaryEditRef.current.textContent = summary?.content ?? "";
      summaryEditRef.current.focus();
    }
  }, [summaryEditing]);
  const [isRecordingAudio, setIsRecordingAudio] = useState(false);
  const [isProcessingAudio, setIsProcessingAudio] = useState(false);
  const [recordedAudioFile, setRecordedAudioFile] = useState<File | null>(null);
  const [decisionNotice, setDecisionNotice] = useState<string | null>(null);
  const [contextPercent, setContextPercent] = useState(0);
  const [contextWindow, setContextWindow] = useState<number | null>(null);
    const [tokensUsed, setTokensUsed] = useState<number | null>(null);
  const [totalTurns, setTotalTurns] = useState<number | null>(null);
  const [loadedTurns, setLoadedTurns] = useState<number | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [contextError, setContextError] = useState<string | null>(null);
  const [contextReloadTrigger, setContextReloadTrigger] = useState(0);
  const [vramGb, setVramGb] = useState<number | null>(null);
  const [ollamaDefaultContext, setOllamaDefaultContext] = useState<number | null>(null);
  const [currentProvider, setCurrentProvider] = useState<string | null>(null);
  const [currentModel, setCurrentModel] = useState<string | null>(null);
  const [availableAgents, setAvailableAgents] = useState<AgentInfo[]>([]);
  const [agentLoadError, setAgentLoadError] = useState<string | null>(null);
  const [agentPaletteIndex, setAgentPaletteIndex] = useState(0);
  const agentLoadSequence = useRef(0);
  const selectedAgent = availableAgents.find(
    (item) => item.name === chatConfig.target.name,
  );
  const createAudioPreviewBlocks = useAudioPreviewBlocks(messages);
  const agentColor =
    selectedAgent?.color &&
    typeof CSS !== "undefined" &&
    CSS.supports("color", selectedAgent.color)
      ? selectedAgent.color
      : null;
  const {
    imageInputSupported,
    videoInputSupported,
    audioInputSupported,
    mediaSupportError,
  } = useMediaInputSupport(
    currentModel,
    currentProvider,
    true,
  );
  /* Bell dropdown: notifications of workflow runs and scheduled tasks. */
  const [showNotifications, setShowNotifications] = useState(false);
  const [freshNotificationIds, setFreshNotificationIds] = useState<number[]>([]);
  const unreadCount = notifications.filter((n) => !n.read).length;
  const toggleNotifications = (): void => {
    if (showNotifications) {
      setShowNotifications(false);
      return;
    }
    setFreshNotificationIds(notifications.filter((n) => !n.read).map((n) => n.id));
    setShowNotifications(true);
    onOpenNotifications?.();
  };

  /* ---- refs ---- */
  const { feedback, vote, reload: reloadFeedback } = useSessionFeedback(sessionId);

  // Delete a whole turn (user message included); the server renumbers
  // later turns, so messages, feedback and the gauge are reloaded.
  const handleDeleteTurn = useCallback(
    async (turn: number): Promise<void> => {
      // Never delete while a turn is streaming, a summary is being
      // generated or audio is being transcribed: the in-flight turn
      // would be renumbered mid-write.
      if (!sessionId || deletingTurn || isStreaming || summarizing || isProcessingAudio) return;
      setDeletingTurn(true);
      setTurnDeleteError(null);
      try {
        await sessionService.deleteTurn(sessionId, turn);
        await reloadFeedback();
        await onTurnDeleted?.();
      } catch (err) {
        console.error("Error eliminando el turno:", err);
        setTurnDeleteError(
          err instanceof Error ? err.message : "No se pudo eliminar el turno.",
        );
      } finally {
        setDeletingTurn(false);
      }
    },
    [sessionId, deletingTurn, isStreaming, summarizing, isProcessingAudio, onTurnDeleted, reloadFeedback],
  );
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const audioRecorderRef = useRef<MediaRecorder | null>(null);
  const audioStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const audioBytesRef = useRef(0);
  const audioTooLargeRef = useRef(false);
  const audioRecordingFailedRef = useRef(false);
  const audioContextRef = useRef<AudioContext | null>(null);
  const audioAnalyserRef = useRef<AnalyserNode | null>(null);
  const audioSamplesRef = useRef<Uint8Array | null>(null);
  const audioAnimationFrameRef = useRef<number | null>(null);
  const audioWaveformRef = useRef<HTMLDivElement | null>(null);
  const audioComponentMountedRef = useRef(true);
  const inputRef = useRef(input);
  inputRef.current = input;
  const filesRef = useRef(files);
  filesRef.current = files;
  const isStreamingRef = useRef(isStreaming);
  isStreamingRef.current = isStreaming;
  /* Telegram messages received while streaming wait here instead of being dropped. */
  const telegramQueueRef = useRef<QueuedTelegramMessage[]>([]);
  /* Bumps on every enqueue and on every no-stream dispatch so the drain
   * effect re-runs even when isStreaming never toggles. */
  const [telegramQueueVersion, setTelegramQueueVersion] = useState(0);

  const stopAudioLevelMeter = useCallback((): void => {
    if (audioAnimationFrameRef.current !== null) {
      cancelAnimationFrame(audioAnimationFrameRef.current);
      audioAnimationFrameRef.current = null;
    }
    audioAnalyserRef.current = null;
    audioSamplesRef.current = null;
    const audioContext = audioContextRef.current;
    audioContextRef.current = null;
    if (audioContext && audioContext.state !== "closed") {
      void audioContext.close().catch((error: unknown) => {
        console.error("Could not close audio level monitoring:", error);
      });
    }
  }, []);

  const startAudioLevelMeter = useCallback((stream: MediaStream): void => {
    let audioContext: AudioContext | null = null;
    try {
      audioContext = new AudioContext();
      const analyser = audioContext.createAnalyser();
      analyser.fftSize = 256;
      audioContext.createMediaStreamSource(stream).connect(analyser);
      audioContextRef.current = audioContext;
      audioAnalyserRef.current = analyser;
      audioSamplesRef.current = new Uint8Array(analyser.fftSize);

      const updateWaveform = (): void => {
        const currentAnalyser = audioAnalyserRef.current;
        const samples = audioSamplesRef.current;
        if (!currentAnalyser || !samples) return;

        currentAnalyser.getByteTimeDomainData(samples);
        let sumSquares = 0;
        for (const sample of samples) {
          const amplitude = (sample - 128) / 128;
          sumSquares += amplitude * amplitude;
        }
        const level = Math.min(1, Math.sqrt(sumSquares / samples.length) * 3.5);
        const phase = performance.now() / 120;
        audioWaveformRef.current
          ?.querySelectorAll<HTMLSpanElement>("[data-audio-wave-bar]")
          .forEach((bar, index) => {
            const movement = 0.25 + 0.75 * Math.abs(Math.sin(phase + index * 0.7));
            bar.style.height = `${3 + level * movement * 22}px`;
          });
        audioAnimationFrameRef.current = requestAnimationFrame(updateWaveform);
      };

      void audioContext.resume().then(() => {
        if (audioAnalyserRef.current === analyser) {
          audioAnimationFrameRef.current = requestAnimationFrame(updateWaveform);
        }
      }).catch((error: unknown) => {
        if (audioAnalyserRef.current !== analyser) return;
        console.error("Could not start audio level monitoring:", error);
        setFileWarning("No se pudo medir el volumen durante la grabación.");
      });
    } catch (error: unknown) {
      if (audioContext && audioContext.state !== "closed") {
        void audioContext.close().catch((closeError: unknown) => {
          console.error("Could not close audio level monitoring:", closeError);
        });
      }
      console.error("Could not initialize audio level monitoring:", error);
      setFileWarning("No se pudo medir el volumen durante la grabación.");
    }
  }, []);

  /* ---- auto scroll ---- */
  const [autoScrollEnabled, setAutoScrollEnabled] = useState(true);
  const [showScrollButton, setShowScrollButton] = useState(false);
  const [pendingMemoryApproval, setPendingMemoryApproval] = useState<PendingMemoryApproval | null>(null);
  const userInteractionRef = useRef(false);
  const wheelUpRef = useRef(false);
  const isProgrammaticScrollRef = useRef(false);
  const programmaticScrollTargetRef = useRef<number | null>(null);
  const scrollFrameRef = useRef<number | null>(null);
  const contextLoadSequenceRef = useRef(0);
  const modelChangeSequenceRef = useRef(0);
  const tokensUsedRef = useRef<number | null>(null);
  /** Turn in flight, kept so a user cancellation can roll it back. */
  const cancelledTurnRef = useRef<{ userId: string; assistantId: string; text: string; sessionId: string; files: File[]; recordedAudio: File | null } | null>(null);
  const keepCancelledRef = useRef(false);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);

  /** Roll back a cancelled turn in the UI: drop its user + assistant
   *  messages, show the runtime-only cancelled notice and restore the
   *  user text into the textarea. The backend deletes the turn rows. */
  const rollbackCancelledTurn = useCallback((): void => {
    const pending = cancelledTurnRef.current;
    if (!pending) return;
    cancelledTurnRef.current = null;
    setMessages((prev) => [
      ...prev.filter((m) => m.id !== pending.userId && m.id !== pending.assistantId),
      { id: generateId(), type: "system", content: "Conversación cancelada" },
    ]);
    setInput(pending.text);
    setFiles(pending.files);
    if (pending.recordedAudio) setRecordedAudioFile(pending.recordedAudio);
  }, []);

  const scrollToBraintom = useCallback((behavior: ScrollBehavior = "smooth") => {
    const el = messagesContainerRef.current;
    if (!el) return;
    isProgrammaticScrollRef.current = true;
    programmaticScrollTargetRef.current = el.scrollHeight;
    el.scrollTo({ top: el.scrollHeight, behavior });
  }, []);

  // Opening a session always lands at the bottom, even if the user had
  // scrolled up in the previous conversation.
  useEffect(() => {
    wheelUpRef.current = false;
    setAutoScrollEnabled(true);
  }, [sessionId]);

  // Landing on a newly opened session always goes to the final message,
  // instantly and before paint, so no wrong-position flash is visible.
  useLayoutEffect(() => {
    scrollToBraintom("auto");
  }, [sessionId, scrollToBraintom]);

  useEffect(() => {
    if (!autoScrollEnabled) return;
    if (scrollFrameRef.current !== null) cancelAnimationFrame(scrollFrameRef.current);
    scrollFrameRef.current = requestAnimationFrame(() => {
      scrollFrameRef.current = null;
      scrollToBraintom(isStreaming ? "auto" : "smooth");
    });
    return () => {
      if (scrollFrameRef.current !== null) {
        cancelAnimationFrame(scrollFrameRef.current);
        scrollFrameRef.current = null;
      }
    };
  }, [messages, autoScrollEnabled, isStreaming, scrollToBraintom]);

  // Load the model's context window (in tokens) so the gauge info shows it
  // immediately instead of waiting for the first token_counter event.
  // No polling: it is refreshed only by events (mount, model-changed,
  // session change, token_counter SSE).
  const loadContextWindow = useCallback(async (
    model: string | null,
    provider: string | null,
  ) => {
    const sequence = ++contextLoadSequenceRef.current;
    setContextLoading(true);
    setContextError(null);
    try {
      const [runtime, capabilities] = await Promise.all([
        configService.getContextWindow(),
        model && provider
          ? configService.getModelCapabilities(model, provider)
          : Promise.resolve(null),
      ]);
      if (sequence !== contextLoadSequenceRef.current) return;
      const contextWindow = model && provider
        ? capabilities?.context_window ??
          (provider === "LOCAL" ? runtime.context_window_tokens : null)
        : runtime.context_window_tokens;
      setContextWindow(contextWindow);
      const used = tokensUsedRef.current;
      setContextPercent(
        used != null && contextWindow != null && contextWindow > 0
          ? (used / contextWindow) * 100
          : 0,
      );
      if (model && provider && contextWindow == null) {
        setContextError("No se pudo determinar la ventana de contexto de este modelo.");
      }
      if (runtime.vram_gb != null) setVramGb(runtime.vram_gb);
      if (runtime.ollama_default_context != null) {
        setOllamaDefaultContext(runtime.ollama_default_context);
      }
    } catch (err) {
      if (sequence !== contextLoadSequenceRef.current) return;
      setContextWindow(null);
      setContextPercent(0);
      setContextError(
        err instanceof Error
          ? `No se pudo cargar la ventana de contexto: ${err.message}`
          : "No se pudo cargar la ventana de contexto.",
      );
      console.error("Error cargando la ventana de contexto:", err);
    } finally {
      if (sequence === contextLoadSequenceRef.current) {
        setContextLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadContextWindow(currentModel, currentProvider);
  }, [currentModel, currentProvider, contextReloadTrigger, sessionId, loadContextWindow]);

  useEffect(() => () => {
    contextLoadSequenceRef.current += 1;
    modelChangeSequenceRef.current += 1;
  }, []);

  // Keep tokensUsedRef in sync so loadContextWindow can recompute the percent
  // against a freshly-fetched context window when the model changes.
  useEffect(() => {
    tokensUsedRef.current = tokensUsed;
  }, [tokensUsed]);

  // Use the model carried by the event; backend-originated changes include it too.
  useEffect(() => {
    const onModelChange = (event: Event) => {
      const sequence = ++modelChangeSequenceRef.current;
      setContextLoading(true);
      const detail = (event as CustomEvent<{
        model?: unknown;
        provider?: unknown;
      }>).detail;
      if (typeof detail?.model === "string" && typeof detail.provider === "string") {
        setCurrentModel(detail.model || null);
        setCurrentProvider(detail.provider || null);
        setModelSelected(Boolean(detail.model && detail.provider));
        setContextReloadTrigger((value) => value + 1);
        return;
      }

      void configService.getModels().then((models) => {
        if (sequence !== modelChangeSequenceRef.current) return;
        setCurrentModel(models.model || null);
        setCurrentProvider(models.provider || null);
        setModelSelected(Boolean(models.model && models.provider));
        setContextReloadTrigger((value) => value + 1);
      }).catch((err: unknown) => {
        if (sequence !== modelChangeSequenceRef.current) return;
        setContextLoading(false);
        setContextError(
          err instanceof Error
            ? `No se pudo actualizar el modelo: ${err.message}`
            : "No se pudo actualizar el modelo.",
        );
        console.error("Error actualizando el modelo activo:", err);
      });
    };
    window.addEventListener(MODEL_CHANGED_EVENT, onModelChange);
    return () => window.removeEventListener(MODEL_CHANGED_EVENT, onModelChange);
  }, []);

  const [modelSelected, setModelSelected] = useState<boolean | null>(null);
  const reloadAvailableAgents = useCallback(async (): Promise<void> => {
    const loadSequence = ++agentLoadSequence.current;
    try {
      const agents = await configService.getAgents();
      if (loadSequence !== agentLoadSequence.current) return;
      setAvailableAgents(agents);
      setAgentLoadError(null);
    } catch (err: unknown) {
      if (loadSequence !== agentLoadSequence.current) return;
      setAgentLoadError(
        err instanceof Error ? err.message : "No se pudieron cargar los agentes.",
      );
    }
  }, []);

  useEffect(() => {
    void reloadAvailableAgents();
    window.addEventListener("focus", reloadAvailableAgents);
    return () => {
      agentLoadSequence.current += 1;
      window.removeEventListener("focus", reloadAvailableAgents);
    };
  }, [reloadAvailableAgents]);

  useEffect(() => {
    const provider = selectedAgent?.provider || chatConfig.model.provider;
    const model = selectedAgent?.model || chatConfig.model.model;
    setCurrentProvider(provider || null);
    setCurrentModel(model || null);
    setModelSelected(Boolean(provider && model));
  }, [
    chatConfig.model.model,
    chatConfig.model.provider,
    selectedAgent?.model,
    selectedAgent?.provider,
  ]);

  const chatBlocked = modelSelected === false;

  const handleMessagesScroll = useCallback(() => {
    const el = messagesContainerRef.current;
    if (!el) return;
    const nearBraintom = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
    setShowScrollButton(!nearBraintom);

    // Scroll de usuario (rueda): manda aunque haya un scroll programático en curso.
    if (userInteractionRef.current) {
      // Subiendo con la rueda: el autoscroll queda apagado aunque sea mínimo.
      // Bajando: se reactiva recién al llegar al umbral del fondo.
      setAutoScrollEnabled(wheelUpRef.current ? false : nearBraintom);
      return;
    }
    // Scroll programático: no toca autoScroll; se marca como terminado
    // recién cuando llega al fondo o al objetivo pedido.
    if (isProgrammaticScrollRef.current) {
      const target = programmaticScrollTargetRef.current;
      const reachedTarget = target != null && el.scrollTop + el.clientHeight >= target - 1;
      if (nearBraintom || reachedTarget) {
        isProgrammaticScrollRef.current = false;
        programmaticScrollTargetRef.current = null;
      }
      return;
    }
    setAutoScrollEnabled(nearBraintom);
  }, []);

  const handleMessagesPointerDown = useCallback(() => {
    isProgrammaticScrollRef.current = false;
    programmaticScrollTargetRef.current = null;
    userInteractionRef.current = true;
    setTimeout(() => {
      userInteractionRef.current = false;
    }, 300);
  }, []);

  const handleMessagesWheel = useCallback((e: { deltaY: number }) => {
    isProgrammaticScrollRef.current = false;
    programmaticScrollTargetRef.current = null;
    // Marcar interacción de usuario (sincrónico) para que el scroll handler mande.
    userInteractionRef.current = true;
    setTimeout(() => {
      userInteractionRef.current = false;
    }, 300);

    // Subir con la rueda desactiva el autoscroll SIEMPRE (aunque sea mínimo).
    if (e.deltaY < 0) {
      wheelUpRef.current = true;
      setAutoScrollEnabled(false);
    } else {
      // Bajando: el autoscroll se reactiva recién al llegar al fondo.
      wheelUpRef.current = false;
    }
  }, []);

  /* ---- cleanup on unmount ---- */
  useEffect(() => {
    return () => {
      chatService.cancelStream();
      if (scrollFrameRef.current !== null) {
        cancelAnimationFrame(scrollFrameRef.current);
        scrollFrameRef.current = null;
      }
    };
  }, []);

  /* ---- shutdown app ---- */
  const handleShutdown = useCallback(async () => {
    if (!window.confirm("¿Cerrar la aplicación completamente?")) return;
    try {
      await fetch(`${API_BASE_URL}/api/shutdown`, { method: "POST" });
    } catch {
      // Ignore network errors - server is shutting down
    }
    // Close the window (works if opened by window.open or as PWA)
    window.close();
  }, []);

  /* ---- open docs in new tab ---- */
  const handleOpenDocs = useCallback(() => {
    const base = window.location.origin;
    window.open(`${base}/docs.html`, "_blank", "noopener,noreferrer");
  }, []);

  /* ---- auto-resize textarea ---- */
  useLayoutEffect(() => {
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = "auto";
      const contentHeight = ta.scrollHeight;
      ta.style.height = `${Math.min(contentHeight, CHAT_INPUT_MAX_HEIGHT)}px`;
      ta.style.overflowY = contentHeight > CHAT_INPUT_MAX_HEIGHT ? "auto" : "hidden";
    }
  }, [input]);

  /* ---- file validation ---- */
  const addFiles = useCallback(
    (selected: File[]) => {
      const valid: File[] = [];
      let warning: string | null = null;
      let currentTotalSize = files.reduce((sum, f) => sum + f.size, 0);

      for (const f of selected) {
        const isImage = isSupportedImageFile(f);
        const isVideo = isSupportedVideoFile(f);
        const isAudio = isSupportedAudioFile(f);
        if (isImage && !imageInputSupported) {
          warning = `El modelo seleccionado no admite imágenes: ${f.name}.`;
          continue;
        }
        if (isVideo && !videoInputSupported) {
          warning = `El modelo seleccionado no admite videos: ${f.name}.`;
          continue;
        }
        if (isAudio && !audioInputSupported) {
          warning = `El modelo seleccionado no admite adjuntos de audio: ${f.name}.`;
          continue;
        }
        const maxFileSize = isVideo
          ? MAX_VIDEO_FILE_SIZE
          : isAudio
            ? MAX_AUDIO_INPUT_SIZE
            : MAX_FILE_SIZE;
        if (f.size > maxFileSize) {
          warning = `Archivo demasiado grande: ${f.name} (máx ${maxFileSize / (1024 * 1024)} MB).`;
          continue;
        }
        if (valid.length + files.length >= MAX_FILES) {
          warning = `Máximo ${MAX_FILES} archivos permitidos.`;
          break;
        }
        if (currentTotalSize + f.size > MAX_TOTAL_SIZE) {
          warning = `Tamaño total excede ${MAX_TOTAL_SIZE / (1024 * 1024)} MB.`;
          break;
        }
        valid.push(f);
        currentTotalSize += f.size;
      }
      if (warning) setFileWarning(warning);
      setFiles((prev) => [...prev, ...valid]);
    },
    [files, imageInputSupported, videoInputSupported, audioInputSupported],
  );

  const handleFilesSelected = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      addFiles(Array.from(e.target.files || []));
      // Reset input so same file can be picked again
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
    [addFiles],
  );

  const handlePaste = useCallback(
    (e: ClipboardEvent<HTMLTextAreaElement>) => {
      const pastedImages = getPastedImageFiles(e.clipboardData);
      if (pastedImages.length === 0) return;
      e.preventDefault();
      addFiles(pastedImages);
    },
    [addFiles],
  );

  const removeFile = useCallback((index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  /* ---- auto-dismiss file warning after 6 seconds ---- */
  useEffect(() => {
    if (!fileWarning) return;
    const timer = setTimeout(() => setFileWarning(null), 6000);
    return () => clearTimeout(timer);
  }, [fileWarning]);

  /* ---- new conversation ---- */
  const handleNewConversation = useCallback(() => {
    chatService.cancelStream();
    // Deny server-side so the loop wakes up immediately instead of
    // waiting for the approval timeout.
    if (pendingMemoryApproval) {
      void approvalService.resolve(pendingMemoryApproval.approval_id, false).catch(() => {});
    }
    setIsStreaming(false);
    setPendingMemoryApproval(null);
    setInput("");
    setFiles([]);
    setRecordedAudioFile(null);
    setFileWarning(null);
    onNewChat();
  }, [onNewChat, setIsStreaming, pendingMemoryApproval]);

  const cycleChatTarget = useCallback((): void => {
    const selectedIndex = availableAgents.findIndex(
      (item) => item.name === chatConfig.target.name,
    );
    if (chatConfig.target.type === "router") {
      const firstAgent = availableAgents[0];
      if (firstAgent) {
        onChatConfigChange(
          seedAgentResources(
            {
              ...chatConfig,
              target: { type: "agent", name: firstAgent.name },
              resources: chatConfig.resources,
            },
            firstAgent,
          ),
        );
      }
      return;
    }
    const nextAgent = availableAgents[selectedIndex + 1];
    if (nextAgent) {
      onChatConfigChange(
        seedAgentResources(
          {
            ...chatConfig,
            target: { type: "agent", name: nextAgent.name },
            resources: chatConfig.resources,
          },
          nextAgent,
        ),
      );
      return;
    }
    onChatConfigChange({
      ...chatConfig,
      target: { type: "router", name: null },
    });
  }, [availableAgents, chatConfig, onChatConfigChange]);

  /* ---- slash commands palette (/agent /resumen) ---- */
  type SlashKind = "agent" | "summary";
  const SLASH_COMMANDS: Array<{ name: string; desc: string; kind: SlashKind }> = [
    { name: "/agent", desc: "Cambiar agente activo (Router o agente)", kind: "agent" },
    { name: "/resumen", desc: "Resumir la conversación ahora", kind: "summary" },
  ];
  const normalizeSlashCmd = (raw: string): SlashKind | null => {
    const c = raw.toLowerCase();
    if (["/agent", "/agente", "/agents", "/agentes"].includes(c)) return "agent";
    if (c === "/resumen") return "summary";
    return null;
  };
  const slashStarts = input.startsWith("/");
  const slashSpaceIdx = input.indexOf(" ");
  const slashRawCmd = !slashStarts ? "" : slashSpaceIdx === -1 ? input : input.slice(0, slashSpaceIdx);
  const slashQueryRaw = !slashStarts ? "" : slashSpaceIdx === -1 ? "" : input.slice(slashSpaceIdx + 1);
  const slashQuery = slashQueryRaw.trim().toLowerCase();
  const slashKind: SlashKind | null = slashStarts ? normalizeSlashCmd(slashRawCmd) : null;
  // Exactness only applies to /agent (it opens the agent list). /resumen
  // stays in the command list so Enter/Space/click always select it.
  const slashIsExact = slashKind === "agent" && (slashSpaceIdx !== -1 || ["/agent", "/agente", "/agents", "/agentes"].includes(slashRawCmd.toLowerCase()));
  // When typing a partial like "/sk" show filtered command list (autocomplete).
  const slashCommandList = slashStarts && !slashIsExact
    ? SLASH_COMMANDS.filter((c) => c.name.startsWith(slashRawCmd.toLowerCase()) || slashRawCmd === "/")
    : EMPTY_SLASH_COMMAND_LIST;
  const slashShowsCommands = slashCommandList.length > 0;
  // /resumen bloqueado si no hay mensajes (sesión nueva vacía) o si solo hay
  // resumen cargado sin mensajes posteriores.
  const hasMessages = messages.some((m) => m.turn != null);
  const summaryDisabled = !hasMessages || (!!summary?.content && !messages.some((m) => m.turn != null && m.turn > (summary?.turn_number ?? 0)));

  // Solo /agent: no hay prefetch de skills/tools/rag (van por panel Recursos).

  type SlashOption =
    | { key: string; label: string; sub?: string; badge?: string; dataKind: SlashKind; value: string; disabled?: boolean };
  // useMemo: antes se filtraba en cada render (incluso al mover flechas),
  // con muchos agentes/tools eso trababa el keydown (violations 250ms).
  // Además se limita a 80 para no renderizar cientos de filas.
  const slashOptions: SlashOption[] = useMemo(() => {
    const out: SlashOption[] = [];
    if (slashShowsCommands) {
      return slashCommandList.map((c) => ({
        key: c.name, label: c.name, sub: c.desc, dataKind: c.kind, value: c.name,
        disabled: c.kind === "summary" && summaryDisabled,
      }));
    }
    if (slashKind === "agent" && slashIsExact) {
      const agents = availableAgents.filter((item) => {
        if (!slashQuery) return true;
        return item.name.toLowerCase().startsWith(slashQuery);
      });
      if (!slashQuery || "router".startsWith(slashQuery)) {
        out.push({
          key: "router", label: "Router", sub: "Deriva automáticamente al mejor agente",
          badge: chatConfig.target.type === "router" ? "actual" : undefined,
          dataKind: "agent", value: "router",
        });
      }
      for (const a of agents) {
        out.push({
          key: a.name, label: a.name, sub: a.description || undefined,
          badge: chatConfig.target.type === "agent" && chatConfig.target.name === a.name ? "actual" : undefined,
          dataKind: "agent", value: a.name,
        });
        if (out.length >= 80) break;
      }
      return out.slice(0, 80);
    }
    // Solo /agent.
    return out;
  }, [slashShowsCommands, slashCommandList, slashKind, slashIsExact, slashQuery, availableAgents, chatConfig.target, summaryDisabled]);
  const slashEmptyExact = slashStarts && slashIsExact && !slashShowsCommands && slashOptions.length === 0;
  const agentPaletteOpen = slashStarts && (slashOptions.length > 0 || slashEmptyExact);
  const agentPaletteOptions = slashOptions;
  const safePaletteIndex = agentPaletteOptions.length === 0
    ? 0
    : Math.min(Math.max(agentPaletteIndex, 0), agentPaletteOptions.length - 1);
  // Refs frescas para el teclado: evitan closures viejos cuando la lista
  // cambia por fetch async (skills/tools/rag/modelos) entre renders.
  const paletteOpenRef = useRef(false);
  paletteOpenRef.current = agentPaletteOpen;
  const paletteOptionsRef = useRef(agentPaletteOptions);
  paletteOptionsRef.current = agentPaletteOptions;
  const paletteIndexRef = useRef(agentPaletteIndex);
  paletteIndexRef.current = agentPaletteIndex;
  const selectRef = useRef<(index: number) => void>(() => undefined);
  // Marcar siempre lo primero al abrir o filtrar: el índice vuelve a 0
  // cuando cambia el comando o la query, y si la lista se achica.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    setAgentPaletteIndex(0);
  }, [slashRawCmd, slashQuery]);
  useEffect(() => {
    if (agentPaletteIndex >= agentPaletteOptions.length && agentPaletteOptions.length > 0) {
      setAgentPaletteIndex(0);
    }
  }, [agentPaletteOptions.length, agentPaletteIndex]);
  // Mantener visible el item activo al navegar con flechas.
  useEffect(() => {
    if (!agentPaletteOpen) return;
    requestAnimationFrame(() => {
      document
        .querySelector(`[data-palette-idx="${safePaletteIndex}"]`)
        ?.scrollIntoView({ block: "nearest" });
    });
  }, [safePaletteIndex, agentPaletteOpen]);
  // Sin captura global: todo el teclado va por el textarea (foco siempre
  // ahí: filas son div no focuseables, botones con tabIndex -1).
  // Flechas mueven, Espacio/Enter seleccionan agente, Esc cierra.

  // Manual summary: runs the parent handler and surfaces its error here.
  const runSummarize = useCallback(async (): Promise<void> => {
    if (!onSummarize || isStreaming || summarizingRef.current) return;
    summarizingRef.current = true;
    setSummarizing(true);
    try {
      setSummaryError(null);
      const error = await onSummarize();
      if (error) setSummaryError(error);
    } finally {
      summarizingRef.current = false;
      setSummarizing(false);
    }
  }, [onSummarize, isStreaming]);

  const selectAgentPaletteOption = useCallback(
    (index: number): void => {
      const option = agentPaletteOptions[index];
      if (!option || option.disabled) return;
      // /resumen: selecting it runs the summary immediately (never while
      // streaming, and the typed text is kept in that case).
      if (option.dataKind === "summary") {
        if (!isStreaming) {
          setInput("");
          setAgentPaletteIndex(0);
          void runSummarize();
          requestAnimationFrame(() => textareaRef.current?.focus());
        }
        return;
      }
      // Solo /agent: autocomplete "/agent " o selección directa.
      if (option.value.startsWith("/")) {
        setInput(`${option.value} `);
        setAgentPaletteIndex(0);
        requestAnimationFrame(() => textareaRef.current?.focus());
        return;
      }
      if (option.value === "router") {
        onChatConfigChange({ ...chatConfig, target: { type: "router", name: null } });
      } else {
        const ag = availableAgents.find((a) => a.name === option.value);
        if (ag) {
          onChatConfigChange(seedAgentResources({ ...chatConfig, target: { type: "agent", name: ag.name }, resources: chatConfig.resources }, ag));
        } else {
          onChatConfigChange({ ...chatConfig, target: { type: "agent", name: option.value } });
        }
      }
      setAgentPaletteIndex(0);
      setInput("");
      requestAnimationFrame(() => textareaRef.current?.focus());
    },
    [agentPaletteOptions, chatConfig, onChatConfigChange, availableAgents, runSummarize],
  );
  // Asignación síncrona en render (no en efecto): si Space llega entre
  // render y efecto, el ref ya está fresco y no hace "nada".
  selectRef.current = selectAgentPaletteOption;

  const handleAgentInputChange = useCallback(
    (value: string): void => {
      setInput(value);
      setAgentPaletteIndex(0);
    },
    [],
  );

  /* ---- send message ---- */
  const sendMessage = useCallback(
    async (
      text: string,
      telegramChatId?: string | null,
      telegramSessionId?: string | null,
      filesOverride?: File[],
      nativeAudioFilename?: string | null,
      onComposerReset?: () => void,
      telegramChatConfig?: SessionChatConfig | null,
    ) => {
      const _t0 = performance.now();
      // console.log(`[DEBUG_TIEMPO_SSE] sendMessage called — t=${_t0}`);
      const trimmed = text.trim();
      const outgoingFiles = filesOverride ?? files;
      if (!trimmed && outgoingFiles.length === 0) return false;
      if (isStreaming) {
        // Telegram origin (chatId present): queue for after the current
        // stream instead of dropping the message silently. The human path
        // (no chatId) keeps the early-return behavior unchanged.
        if (telegramChatId) {
          if (telegramQueueRef.current.length >= MAX_TELEGRAM_QUEUE) {
            telegramQueueRef.current.shift();
            console.warn(
              "Cola de Telegram llena: se descartó el mensaje más viejo sin enviar.",
            );
          }
          telegramQueueRef.current.push({
            content: text,
            chatId: telegramChatId,
            sessionId: telegramSessionId ?? null,
            files: [...outgoingFiles],
            nativeAudioFilename: nativeAudioFilename ?? null,
            onComposerReset,
            telegramChatConfig: telegramChatConfig ?? null,
          });
          setTelegramQueueVersion((value) => value + 1);
        }
        return false;
      }
      if (outgoingFiles.length > MAX_FILES) return false;
      if (outgoingFiles.reduce((sum, file) => sum + file.size, 0) > MAX_TOTAL_SIZE) return false;
      // Telegram images bypass this gate: the backend OCR-fallbacks images
      // for models without image support (same as POST /api/chat), and the
      // bot pre-validation intentionally lets images through, so dropping
      // them here would lose the Telegram message silently.
      // (La validación visible vive en ChatComposer, que sí tiene fileWarning.)
      if (!telegramChatId && !imageInputSupported && outgoingFiles.some(isSupportedImageFile)) return false;
      if (!videoInputSupported && outgoingFiles.some(isSupportedVideoFile)) return false;
      if (!audioInputSupported && outgoingFiles.some(isSupportedAudioFile)) return false;

      // Ensure we have a session id for this conversation
      let activeSessionId = telegramSessionId || sessionId;
      // Pending config from Telegram (commands before the first message):
      // when this message creates the session it is sent as the chat_config
      // of POST /api/chat (same call the UI makes), and the local config is
      // synced so the panels and the next turns match what was persisted.
      const isNewTelegramSession = !!telegramChatId && !telegramSessionId && !sessionId;
      const effectiveChatConfig =
        isNewTelegramSession && telegramChatConfig ? telegramChatConfig : chatConfig;
      if (isNewTelegramSession && telegramChatConfig) {
        onChatConfigChange(telegramChatConfig);
      }
      if (!activeSessionId) {
        activeSessionId = generateId();
        onSessionStart(activeSessionId);
      } else if (telegramSessionId && telegramSessionId !== sessionId) {
        // A Telegram message arrived for a different (new) session: select it
        // exactly as the "new conversation" button does.
        onSessionStart(telegramSessionId, true);
      }

      const currentFiles = [...outgoingFiles];
      setInput("");
      setFiles([]);
      onComposerReset?.();

      // Add user message with attached files
      const userMessage: Message = {
        id: generateId(),
        type: "user",
        content: trimmed,
        files: currentFiles.map((f) => ({ name: f.name, size: f.size })),
        blocks: createAudioPreviewBlocks(currentFiles),
      };
      setMessages((prev) => [...prev, userMessage]);

    // Create assistant placeholder
    const assistantId = generateId();
    // console.log(`[DEBUG_TIEMPO_SSE] assistantId created: ${assistantId} — t=${performance.now()}, elapsed=${performance.now() - _t0}`);
    const assistantMessage: Message = {
      id: assistantId,
      type: "assistant",
      content: "",
      isStreaming: true,
      blocks: [],
      toolCalls: [],
      toolResults: [],
    };
    // console.log(`[DEBUG_TIEMPO_SSE] assistantMessage id: ${assistantMessage.id} — t=${performance.now()}`);
    setMessages((prev) => [...prev, assistantMessage]);
    const nativeAudioFile = nativeAudioFilename
      ? currentFiles.find((f) => f.name === nativeAudioFilename) ?? null
      : null;
    cancelledTurnRef.current = {
      userId: userMessage.id,
      assistantId,
      text: trimmed,
      sessionId: activeSessionId,
      files: nativeAudioFile ? currentFiles.filter((f) => f !== nativeAudioFile) : currentFiles,
      recordedAudio: nativeAudioFile,
    };
    wheelUpRef.current = false;
    setAutoScrollEnabled(true);
    setIsStreaming(true);

    let accumulatedContent = "";
    let accumulatedReasoning = "";
    let accumulatedBlocks: ContentBlock[] = [];
    const appendCancelledSuffix = (): void => {
      const suffix = "Respuesta cancelada por el usuario.";
      setMessages((prev) =>
        prev.map((m) => {
          if (m.id !== assistantId) return m;
          if (m.content.endsWith(suffix)) return m;
          const content = m.content ? `${m.content}\n\n${suffix}` : suffix;
          const blocks = [...(m.blocks ?? [])];
          const last = blocks[blocks.length - 1];
          if (last && last.type === "text") {
            blocks[blocks.length - 1] = {
              ...last,
              content: last.content.endsWith(suffix)
                ? last.content
                : last.content
                  ? `${last.content}\n\n${suffix}`
                  : suffix,
            };
          } else {
            blocks.push({ type: "text", content: suffix });
          }
          return { ...m, content, blocks, isStreaming: false };
        }),
      );
    };
    let requestAccepted = false;
    let hadRetries = false;
    let sawTerminalError = false;
    let streamedTurn: number | null = null;

    /** Helper: agrega/actualiza el último bloque reasoning con el contenido acumulado */
    function updateReasoningBlock(): void {
      const reasonText = accumulatedReasoning.trim();
      if (!reasonText) return;
      const last = accumulatedBlocks[accumulatedBlocks.length - 1];
      if (last && last.type === "reasoning") {
        // Ya hay un bloque reasoning al final, actualizarlo
        last.content = reasonText;
      } else {
        // No hay bloque reasoning al final, agregarlo
        accumulatedBlocks.push({ type: "reasoning", content: reasonText });
      }
    }

    try {
      const eventStream = chatService.sendMessage({
        message: trimmed,
        files: currentFiles,
        nativeAudioFilename,
        sessionId: activeSessionId,
        chatConfig:
          telegramSessionId && telegramSessionId !== sessionId
            ? undefined
            : effectiveChatConfig,
        telegramChatId,
      });

      let retryActive = false;
      for await (const event of eventStream) {
        requestAccepted = true;
        // console.log(`[DEBUG_TIEMPO_SSE] event received type=${event.type} — t=${performance.now()}, elapsed=${performance.now() - _t0}`);
        // El aviso de reintento es transitorio: desaparece con cualquier otro evento.
        if (retryActive && event.type !== "retry") {
          retryActive = false;
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, retryNotice: null } : m)),
          );
        }
        switch (event.type) {
          case "retry":
            hadRetries = true;
            retryActive = true;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, retryNotice: String(event.content || "") } : m,
              ),
            );
            break;

          case "approval_required": {
            const payload =
              typeof event.content === "object" && event.content !== null
                ? event.content
                : {};
            if (
              typeof payload.approval_id === "string" &&
              payload.kind === "memory"
            ) {
              setPendingMemoryApproval({
                approval_id: payload.approval_id,
                text: typeof payload.command === "string" ? payload.command : "",
              });
            }
            break;
          }

          case "router_status":
          case "reasoning":
            // Normalizar \n en los chunks de reasoning para evitar que se vean en líneas separadas
            accumulatedReasoning += (event.content || '').replace(/\n+/g, ' ');
            updateReasoningBlock();
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, blocks: [...accumulatedBlocks] } : m,
              ),
            );
            break;

          case "tool_call":
            {
              // Validate tool_call payload before storing (always, even if verbose is off)
              const tcPayload =
                typeof event.content === "object" && event.content !== null
                  ? event.content
                  : typeof event.content === "string"
                    ? (() => {
                        try {
                          return JSON.parse(event.content);
                        } catch {
                          return { tool: event.content, parameters: {} };
                        }
                      })()
                    : { tool: String(event.content), parameters: {} };
              const validated: { tool: string; parameters: Record<string, any> } = {
                tool:
                  typeof tcPayload.name === "string"
                    ? tcPayload.name
                    : "unknown",
                parameters:
                  typeof tcPayload.args === "object" && tcPayload.args !== null
                    ? tcPayload.args
                    : typeof tcPayload.parameters === "object" && tcPayload.parameters !== null
                      ? tcPayload.parameters
                      : {},
              };
              accumulatedBlocks.push({
                type: "tool",
                name: validated.tool,
                args: validated.parameters,
                result: undefined,
              });
              // Un nuevo step: el razonamiento siguiente empieza de cero (no acumulado).
              accumulatedReasoning = "";
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id !== assistantId) return m;
                  const tc = Array.isArray(m.toolCalls) ? m.toolCalls : [];
                  return { ...m, blocks: [...accumulatedBlocks], toolCalls: [...tc, validated] };
                }),
              );
              // Brief delay to break React 18's automatic batching between tool_call
              // and tool_result. Without this, consecutive setState calls in the same
              // async handler are batched into one render — the tool block appears
              // already with its result filled in, and the spinner is never visible.
              await new Promise(resolve => setTimeout(resolve, 0));
            }
            break;

          case "tool_result":
            if (event.content) {
              const payload =
                typeof event.content === "object" && event.content !== null
                  ? event.content
                  : { name: "unknown", result: event.content };
              const toolName =
                typeof payload.name === "string" ? payload.name : "unknown";
              const toolResultValue =
                "result" in payload ? payload.result : payload;
              // Update accumulatedBlocks: backend emits results in call order,
              // so assign to first pending (optionally matching name).
              let placed = false;
              for (let i = 0; i < accumulatedBlocks.length; i++) {
                const b = accumulatedBlocks[i] as any;
                if (b.type === "tool" && b.result === undefined && (b.name === toolName || b.name === "unknown" || toolName === "unknown")) {
                  accumulatedBlocks[i] = { ...accumulatedBlocks[i], result: toolResultValue } as any;
                  placed = true;
                  break;
                }
              }
              if (!placed) {
                for (let i = 0; i < accumulatedBlocks.length; i++) {
                  if (accumulatedBlocks[i].type === "tool" && (accumulatedBlocks[i] as any).result === undefined) {
                    accumulatedBlocks[i] = { ...accumulatedBlocks[i], result: toolResultValue } as any;
                    break;
                  }
                }
              }
              requestAccepted = true;
              setMessages((prev) =>
                prev.map((m) => {
                  if (m.id !== assistantId) return m;
                  return {
                    ...m,
                    blocks: [...accumulatedBlocks],
                    toolResults: [
                      ...(Array.isArray(m.toolResults) ? m.toolResults : []),
                      { tool: toolName, result: toolResultValue },
                    ],
                  };
                }),
              );
            }
            break;

          case "subagent_event": {
            const payload =
              typeof event.content === "object" && event.content !== null
                ? event.content
                : {};
            const childId: string = payload.child_session_id || "";
            const agentName: string = payload.agent_name || "";
            const innerEvent: any = payload.event || {};

            if (!childId) break;

            // Surface a sub-agent memory approval in the top-level modal.
            if (
              innerEvent.type === "approval_required" &&
              innerEvent.content?.kind === "memory" &&
              typeof innerEvent.content?.approval_id === "string"
            ) {
              setPendingMemoryApproval({
                approval_id: innerEvent.content.approval_id,
                text:
                  typeof innerEvent.content.command === "string"
                    ? innerEvent.content.command
                    : "",
              });
              break;
            }

            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantId) return m;
                const current = { ...m };
                const events = { ...(current.subagentEvents || {}) };
                if (!events[childId]) {
                  events[childId] = {
                    child_session_id: childId,
                    agent_name: agentName,
                    tool_calls: [],
                    tool_results: [],
                    content: "",
                    reasoning: "",
                    steps: [],
                  };
                }
                const child = events[childId];
                let updatedChild = { ...child };

                switch (innerEvent.type) {
                  case "tool_call":
                    updatedChild.tool_calls = [
                      ...(child.tool_calls || []),
                      {
                        name: innerEvent.content?.name || "unknown",
                        args: innerEvent.content?.args || {},
                      },
                    ];
                    updatedChild.steps = [
                      ...(child.steps || []),
                      {
                        kind: "tool",
                        name: innerEvent.content?.name || "unknown",
                        args: innerEvent.content?.args || {},
                      },
                    ];
                    break;
                  case "tool_result":
                    updatedChild.tool_results = [
                      ...(child.tool_results || []),
                      {
                        name: innerEvent.content?.name || "unknown",
                        result: innerEvent.content?.result || "",
                      },
                    ];
                    {
                      const steps = [...(child.steps || [])];
                      for (let i = steps.length - 1; i >= 0; i--) {
                        const step = steps[i];
                        if (step.kind === "tool" && step.result === undefined) {
                          steps[i] = { ...step, result: innerEvent.content?.result ?? "" };
                          break;
                        }
                      }
                      updatedChild.steps = steps;
                    }
                    break;
                  case "chunk":
                    updatedChild.content = (child.content || "") + (innerEvent.content || "");
                    {
                      const steps = [...(child.steps || [])];
                      const last = steps[steps.length - 1];
                      if (last && last.kind === "text") {
                        steps[steps.length - 1] = { ...last, content: last.content + (innerEvent.content || "") };
                      } else {
                        steps.push({ kind: "text", content: innerEvent.content || "" });
                      }
                      updatedChild.steps = steps;
                    }
                    break;
                  case "reasoning":
                    updatedChild.reasoning = (child.reasoning || "") + (innerEvent.content || "");
                    {
                      const steps = [...(child.steps || [])];
                      const last = steps[steps.length - 1];
                      if (last && last.kind === "reasoning") {
                        steps[steps.length - 1] = { ...last, content: last.content + (innerEvent.content || "") };
                      } else {
                        steps.push({ kind: "reasoning", content: innerEvent.content || "" });
                      }
                      updatedChild.steps = steps;
                    }
                    break;
                  case "image":
                  case "audio":
                  case "video": {
                    const media = innerEvent.content || {};
                    const block: ContentBlock =
                      innerEvent.type === "video"
                        ? {
                            type: "video",
                            url:
                              media.url ||
                              (media.b64
                                ? `data:${media.mime || "video/mp4"};base64,${media.b64}`
                                : null),
                            file_name: media.file_name || null,
                            mime: media.mime || null,
                          }
                        : {
                            type: innerEvent.type,
                            b64: media.b64 || null,
                            url: media.url || null,
                            file_name: media.file_name || null,
                            mime: media.mime || null,
                          };
                    updatedChild.steps = [
                      ...(child.steps || []),
                      { kind: "media", block },
                    ];
                    break;
                  }
                }

                return { ...current, subagentEvents: { ...events, [childId]: updatedChild } };
              }),
            );
            break;
          }

          case "turn":
            if (typeof event.content === "number") {
              const turn = event.content;
              streamedTurn = turn;
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, turn } : m)),
              );
            }
            break;

          case "sources": {
            const parsed = parseRagSources(event.content);
            if (parsed) {
              const snapshot = [...parsed];
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, sources: snapshot } : m,
                ),
              );
            }
            break;
          }

          case "session_title":
            if (activeSessionId && typeof event.content === "string") {
              onSessionTitleUpdate?.(activeSessionId, event.content);
            }
            break;

          case "decision": {
            const action =
              typeof event.content === "object" && event.content !== null
                ? (event.content as any).action
                : null;
            if (action === "discarded") {
              setDecisionNotice(
                "Trabajo anterior descartado: tu mensaje pedía otra cosa."
              );
            } else if (action === "blocked") {
              // Same text and look the message has after reloading the session.
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === userMessage.id
                    ? { ...m, content: "Mensaje bloqueado por el guardrail de seguridad.", blocked: true }
                    : m
                )
              );
            }
            break;
          }

          case "chunk":
            // Abort marker from chatService (e.g. Telegram /detener):
            // roll the turn back instead of appending it as content.
            if (event.content === "*Transmisión cancelada.*") {
              if (keepCancelledRef.current) {
                keepCancelledRef.current = false;
                appendCancelledSuffix();
                break;
              }
              rollbackCancelledTurn();
              break;
            }
            accumulatedContent += event.content;
            {
              const chunk = event.content || "";
              const last = accumulatedBlocks[accumulatedBlocks.length - 1];
              if (last && last.type === "text") {
                accumulatedBlocks[accumulatedBlocks.length - 1] = {
                  ...last,
                  content: last.content + chunk,
                };
              } else {
                accumulatedBlocks.push({ type: "text", content: chunk });
              }
            }
            setMessages((prev) => {
              const matched = prev.some((m) => m.id === assistantId);
              // console.log(`[DEBUG_TIEMPO_SSE] chunk setMessages — assistantId=${assistantId}, matchFound=${matched}, prevLen=${prev.length}, t=${performance.now()}`);
              return prev.map((m) =>
                m.id === assistantId
                  ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks] }
                  : m,
              );
            });
            break;

          case "cancelled":
            if (keepCancelledRef.current) {
              keepCancelledRef.current = false;
              appendCancelledSuffix();
              break;
            }
            rollbackCancelledTurn();
            break;

          case "error": {
            // Terminal failure: show the user-friendly message right away.
            // The backend keeps completed steps and only drops the
            // in-flight attempt, so after the loop the message is
            // reconciled from the DB (see sawTerminalError below) to
            // restore the kept steps above this closing text.
            sawTerminalError = true;
            const errorText = String(event.content || "Error desconocido");
            accumulatedContent = errorText;
            accumulatedReasoning = "";
            accumulatedBlocks = [{ type: "text", content: errorText }];
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks], retryNotice: null, isStreaming: false }
                  : m,
              ),
            );
            break;
          }

          case "token_counter":
            const newContextWindow = event.content?.context_window ?? null;
            const newTokensUsed = event.content?.prompt_tokens ?? null;
            if (newContextWindow != null && newContextWindow > 0) {
              setContextWindow(newContextWindow);
            }
            tokensUsedRef.current = newTokensUsed;
            setTokensUsed(newTokensUsed);
            // Calcular el porcentaje localmente usando el contexto nuevo o el existente
            const effectiveContextWindow = newContextWindow && newContextWindow > 0 ? newContextWindow : contextWindow;
            if (newTokensUsed != null && effectiveContextWindow != null && effectiveContextWindow > 0) {
              setContextPercent((newTokensUsed / effectiveContextWindow) * 100);
            } else {
              setContextPercent(0);
            }
            if (event.content?.total_turns != null) setTotalTurns(event.content.total_turns);
            if (event.content?.loaded_turns != null) setLoadedTurns(event.content.loaded_turns);
            if (event.content?.vram_gb != null) setVramGb(event.content.vram_gb);
            if (event.content?.ollama_default_context != null)
              setOllamaDefaultContext(event.content.ollama_default_context);
            break;

          case "summary_start":
            // Auto-summary started server-side: show "Resumiendo...".
            setSummarizing(true);
            break;

          case "summary_end": {
            setSummarizing(false);
            const summaryErrorText = (event.content as { error?: string } | undefined)?.error;
            if (summaryErrorText) setSummaryError(summaryErrorText);
            break;
          }

          case "summary":
            // Auto-summary done server-side: refresh summary + gauge
            // without touching the in-progress turn rows.
            setSummarizing(false);
            void onSummaryAvailable?.();
            break;

          case "usage":
            break;

          case "image":
          case "audio":
          case "video": {
            const payload =
              typeof event.content === "object" && event.content !== null
                ? event.content
                : {};
            const mediaBlock =
              event.type === "image"
                ? { type: "image" as const, b64: payload.b64 ?? null, url: payload.url ?? null, file_name: payload.file_name ?? null, mime: payload.mime ?? null }
                : event.type === "audio"
                  ? { type: "audio" as const, b64: payload.b64 ?? null, url: payload.url ?? null, file_name: payload.file_name ?? null, mime: payload.mime ?? null }
                  : { type: "video" as const, url: payload.url ?? null, file_name: payload.file_name ?? null, mime: payload.mime ?? null };
            accumulatedBlocks.push(mediaBlock);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, blocks: [...accumulatedBlocks] }
                  : m,
              ),
            );
            break;
          }

          case "done":
            // console.log(`[DEBUG_TIEMPO_SSE] done event — assistantId=${assistantId}, t=${performance.now()}`);
            break;

          case "ask_discount":
            if (event.content) {
              const suffix = `\n\n---\n${event.content}\n---\n\n`;
              accumulatedContent += suffix;
              // Also append to last text block in accumulatedBlocks
              const lastBlock = accumulatedBlocks[accumulatedBlocks.length - 1];
              if (lastBlock && lastBlock.type === "text") {
                accumulatedBlocks[accumulatedBlocks.length - 1] = {
                  ...lastBlock,
                  content: lastBlock.content + suffix,
                };
              } else {
                accumulatedBlocks.push({ type: "text", content: suffix });
              }
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks] }
                    : m,
                ),
              );
            }
            break;

          default:
            // Intentionally ignore unknown event types for forward compatibility
            break;
        }
      }

      if ((hadRetries || sawTerminalError) && activeSessionId && streamedTurn !== null) {
        try {
          const session = await sessionService.getSession(activeSessionId);
          const finalTurn = [...session.messages]
            .reverse()
            .find(
              (message) =>
                message.type === "assistant" &&
                message.turn_number === streamedTurn,
            );
          if (!finalTurn) {
            throw new Error(
              `Session history has no assistant response for turn ${streamedTurn}.`,
            );
          }
          setMessages((previous) =>
            previous.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    content: finalTurn.content,
                    blocks:
                      finalTurn.blocks ??
                      (finalTurn.content
                        ? [{ type: "text", content: finalTurn.content }]
                        : []),
                    reasoning: finalTurn.reasoning ?? undefined,
                    toolCalls: finalTurn.toolCalls?.map((toolCall) => ({
                      tool: toolCall.name ?? "unknown",
                      parameters: toolCall.args ?? {},
                    })),
                    toolResults: finalTurn.toolResults?.map((toolResult) => ({
                      tool: toolResult.tool_name ?? "unknown",
                      result: toolResult.result ?? {},
                    })),
                    subagentEvents: undefined,
                    turn: finalTurn.turn_number ?? streamedTurn ?? undefined,
                    sources: finalTurn.sources ?? undefined,
                    isStreaming: false,
                    retryNotice: null,
                  }
                : message,
            ),
          );
        } catch (error) {
          console.error(
            "Could not reconcile the assistant response after a terminal stream failure.",
            error,
          );
        }
      }
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") return false;
      const errorMsg =
        err instanceof Error ? err.message : "Error desconocido";
      setMessages((prev) =>
        prev.map((m) => {
          if (m.id !== assistantId) return m;
          const blocks = [...(m.blocks || accumulatedBlocks)];
          blocks.push({ type: "text", content: `*Error: ${errorMsg}*` });
          return { ...m, content: `*Error: ${errorMsg}*`, blocks };
        }),
      );
    } finally {
      // console.log(`[DEBUG_TIEMPO_SSE] finally — assistantId=${assistantId}, setIsStreaming(false), t=${performance.now()}, elapsed=${performance.now() - _t0}`);
      cancelledTurnRef.current = null;
      if (keepCancelledRef.current) {
        appendCancelledSuffix();
      }
      keepCancelledRef.current = false;
      setIsStreaming(false);
      setMessages((prev) => {
        const matched = prev.some((m) => m.id === assistantId);
        // console.log(`[DEBUG_TIEMPO_SSE] finally setMessages — assistantId=${assistantId}, matchFound=${matched}, prevLen=${prev.length}, t=${performance.now()}`);
        return prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false, retryNotice: null } : m));
      });
      onSessionEnd?.(
        activeSessionId || undefined,
        !telegramSessionId || telegramSessionId === sessionId,
        requestAccepted,
      );
    }
    return true;
  }, [
    isStreaming,
    files,
    imageInputSupported,
    videoInputSupported,
    audioInputSupported,
    createAudioPreviewBlocks,
    setMessages,
    setIsStreaming,
    sessionId,
    onSessionStart,
    onSessionEnd,
    verboseMode,
    chatConfig,
    onChatConfigChange,
    onSummaryAvailable,
    rollbackCancelledTurn,
  ]);

  const sendMessageRef = useRef(sendMessage);
  sendMessageRef.current = sendMessage;

  /* Dispatch the next queued Telegram message once the stream has reset.
   * Runs after render with a fresh closure, so the normal sendMessage path
   * applies; chaining handles several queued messages one turn at a time.
   * Errors also flow through here (finally always resets streaming state),
   * and the normal path already handles them. When a dispatch is rejected
   * before starting a stream, isStreaming never toggles, so the resolved
   * flag re-triggers this effect to keep draining the rest of the queue. */
  useEffect(() => {
    if (isStreaming) return;
    const next = telegramQueueRef.current.shift();
    if (!next) return;
    void sendMessageRef.current(
      next.content,
      next.chatId,
      next.sessionId,
      next.files,
      next.nativeAudioFilename ?? undefined,
      next.onComposerReset,
      next.telegramChatConfig ?? undefined,
    ).then((started) => {
      if (!started) setTelegramQueueVersion((value) => value + 1);
    });
  }, [isStreaming, telegramQueueVersion]);

  /* ---- expose sendMessage to the parent (Telegram bridge) ---- */
  const applyContextPercent = useCallback((percent: number) => {
    setContextPercent(percent);
  }, []);
  const applyContextInfo = useCallback(
    (info: {
      contextWindow: number | null;
      tokensUsed: number | null;
      percent: number | null;
      totalTurns?: number | null;
      loadedTurns?: number | null;
    }) => {
      if (info.contextWindow != null) setContextWindow(info.contextWindow);
      if (info.tokensUsed != null) {
        tokensUsedRef.current = info.tokensUsed;
        setTokensUsed(info.tokensUsed);
      }
      setContextPercent(info.percent ?? 0);
      if (info.totalTurns !== undefined) setTotalTurns(info.totalTurns);
      if (info.loadedTurns !== undefined) setLoadedTurns(info.loadedTurns);
    },
    [],
  );
  const applyContextLoading = useCallback((loading: boolean) => {
    setContextLoading(loading);
  }, []);
  useImperativeHandle(
    ref,
    () => ({
      sendMessage,
      setContextPercent: applyContextPercent,
      setContextInfo: applyContextInfo,
      setContextLoading: applyContextLoading,
      newConversation: handleNewConversation,
    }),
    [sendMessage, applyContextPercent, applyContextInfo, applyContextLoading, handleNewConversation],
  );

  /* ---- send button / Enter ---- */
  const handleSend = useCallback(() => {
    if (chatBlocked || isStreaming || summarizing || deletingTurn || isRecordingAudio || isProcessingAudio) return;
    // Slash commands are not chat messages: they configure the session.
    // "/resumen" typed in full runs the summary instead of sending.
    if (input.trim().startsWith("/")) {
      if (input.trim().toLowerCase() === "/resumen") {
        setInput("");
        void runSummarize();
      }
      return;
    }
    const recordedAudio = recordedAudioFile;
    if (!recordedAudio) {
      void sendMessage(input);
      return;
    }

    if (audioInputSupported) {
      void sendMessage(
        input,
        undefined,
        undefined,
        [...files, recordedAudio],
        recordedAudio.name,
        () => setRecordedAudioFile(null),
      );
      return;
    }

    setIsProcessingAudio(true);
    void (async () => {
      let transcript = "";
      try {
        transcript = (await chatService.transcribeAudio(recordedAudio)).trim();
      } catch (error: unknown) {
        if (audioComponentMountedRef.current) {
          setFileWarning(
            error instanceof Error ? error.message : "No se pudo transcribir el audio.",
          );
        }
        return;
      } finally {
        if (audioComponentMountedRef.current) setIsProcessingAudio(false);
      }

      if (!audioComponentMountedRef.current) return;
      if (!transcript) {
        setFileWarning("No se detectó voz en la grabación.");
        return;
      }
      if (isStreamingRef.current) {
        setFileWarning("El chat está ocupado; el audio sigue listo para enviarlo cuando termine.");
        return;
      }

      const message = [input.trim(), transcript].filter(Boolean).join("\n");
      try {
        await sendMessageRef.current(
          message,
          undefined,
          undefined,
          undefined,
          undefined,
          () => setRecordedAudioFile(null),
        );
      } catch (error: unknown) {
        if (audioComponentMountedRef.current) {
          setFileWarning(
            error instanceof Error ? error.message : "No se pudo enviar la transcripción.",
          );
        }
      }
    })();
  }, [
    audioInputSupported,
    chatBlocked,
    files,
    input,
    isProcessingAudio,
    isRecordingAudio,
    isStreaming,
    recordedAudioFile,
    runSummarize,
    sendMessage,
    summarizing,
    deletingTurn,
  ]);

  const stopAudioRecording = useCallback(() => {
    const recorder = audioRecorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
  }, []);

  const startAudioRecording = useCallback(async () => {
    if (
      chatBlocked ||
      isStreaming ||
      summarizing ||
      isRecordingAudio ||
      isProcessingAudio ||
      recordedAudioFile
    ) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setFileWarning("Este navegador no permite grabar audio.");
      return;
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error: unknown) {
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      setFileWarning(
        denied
          ? "Permití el acceso al micrófono para grabar audio."
          : "No se pudo acceder al micrófono.",
      );
      return;
    }
    if (!audioComponentMountedRef.current) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }

    const preferredMimeTypes = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/ogg",
      "audio/mp4",
    ];
    const mimeType = preferredMimeTypes.find((type) =>
      MediaRecorder.isTypeSupported(type),
    );

    let recorder: MediaRecorder;
    try {
      recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
    } catch {
      stream.getTracks().forEach((track) => track.stop());
      setFileWarning("No se pudo iniciar la grabación de audio.");
      return;
    }

    audioStreamRef.current = stream;
    audioRecorderRef.current = recorder;
    audioChunksRef.current = [];
    audioBytesRef.current = 0;
    audioTooLargeRef.current = false;
    audioRecordingFailedRef.current = false;

    recorder.ondataavailable = (event: BlobEvent) => {
      if (!event.data.size || audioTooLargeRef.current) return;
      audioBytesRef.current += event.data.size;
      if (audioBytesRef.current > MAX_AUDIO_INPUT_SIZE) {
        audioTooLargeRef.current = true;
        if (recorder.state !== "inactive") recorder.stop();
        return;
      }
      audioChunksRef.current.push(event.data);
    };

    recorder.onerror = () => {
      audioRecordingFailedRef.current = true;
      setFileWarning("Se produjo un error durante la grabación.");
      if (recorder.state !== "inactive") recorder.stop();
    };

    recorder.onstop = () => {
      setIsRecordingAudio(false);
      stopAudioLevelMeter();
      audioStreamRef.current?.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
      if (audioRecorderRef.current === recorder) audioRecorderRef.current = null;

      const chunks = audioChunksRef.current;
      audioChunksRef.current = [];
      if (audioRecordingFailedRef.current) {
        audioRecordingFailedRef.current = false;
        return;
      }
      if (audioTooLargeRef.current) {
        audioTooLargeRef.current = false;
        setFileWarning("La grabación supera el límite de 25 MB.");
        return;
      }

      const recordedBlob = new Blob(chunks, {
        type: recorder.mimeType || "audio/webm",
      });
      if (!recordedBlob.size) {
        setFileWarning("La grabación de audio está vacía.");
        return;
      }

      setIsProcessingAudio(true);
      void (async () => {
        try {
          let audioBlob: Blob;
          try {
            audioBlob = await recordingToWav(recordedBlob);
          } catch (error: unknown) {
            console.error("Could not normalize the audio recording to WAV:", error);
            if (audioComponentMountedRef.current) {
              setFileWarning(
                error instanceof Error
                  ? error.message
                  : "No se pudo preparar la grabación de audio.",
              );
            }
            return;
          }
          if (!audioComponentMountedRef.current) return;
          if (audioBlob.size > MAX_AUDIO_INPUT_SIZE) {
            setFileWarning("La grabación convertida supera el límite de 25 MB.");
            return;
          }

          const audioFile = new File(
            [audioBlob],
            `recording_${Date.now()}.wav`,
            { type: "audio/wav" },
          );
          if (audioInputSupported) {
            if (!getSupportedAudioMimeType(audioFile)) {
              setFileWarning("El formato WAV de la grabación no es compatible.");
              return;
            }
            const outgoingFiles = [...filesRef.current, audioFile];
            if (outgoingFiles.length > MAX_FILES) {
              setFileWarning(`Máximo ${MAX_FILES} archivos permitidos.`);
              return;
            }
            if (
              outgoingFiles.reduce((sum, file) => sum + file.size, 0) > MAX_TOTAL_SIZE
            ) {
              setFileWarning("Los archivos superan el límite total de 100 MB.");
              return;
            }
          }

          setRecordedAudioFile(audioFile);
          setFileWarning(
            isStreamingRef.current
              ? "El chat está ocupado; el audio quedó listo para enviarlo cuando termine."
              : null,
          );
        } finally {
          if (audioComponentMountedRef.current) setIsProcessingAudio(false);
        }
      })();
    };

    startAudioLevelMeter(stream);

    try {
      recorder.start(1000);
      setIsRecordingAudio(true);
    } catch {
      stopAudioLevelMeter();
      audioRecorderRef.current = null;
      audioStreamRef.current?.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
      setFileWarning("No se pudo iniciar la grabación de audio.");
    }
  }, [
    chatBlocked,
    isStreaming,
    isRecordingAudio,
    isProcessingAudio,
    recordedAudioFile,
    audioInputSupported,
    startAudioLevelMeter,
    stopAudioLevelMeter,
    summarizing,
  ]);

  useEffect(() => {
    audioComponentMountedRef.current = true;
    return () => {
      audioComponentMountedRef.current = false;
      const recorder = audioRecorderRef.current;
      if (recorder) {
        recorder.ondataavailable = null;
        recorder.onerror = null;
        recorder.onstop = null;
        if (recorder.state !== "inactive") recorder.stop();
      }
      stopAudioLevelMeter();
      audioStreamRef.current?.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
    };
  }, [stopAudioLevelMeter]);

  /* ---- stop streaming ---- */
  const handleCancel = useCallback(() => {
    setCancelModalOpen(true);
  }, []);

  const handleEliminarMensaje = useCallback(() => {
    setCancelModalOpen(false);
    const pending = cancelledTurnRef.current;
    rollbackCancelledTurn();
    if (pending) {
      void chatService.cancelStreamBySession(pending.sessionId, false);
    }
    chatService.cancelStream();
    // Deny server-side so the loop wakes up immediately instead of
    // waiting for the approval timeout. The loop's wait_approval also
    // watches the cancel event and cuts the turn.
    if (pendingMemoryApproval) {
      void approvalService.resolve(pendingMemoryApproval.approval_id, false).catch(() => {});
    }
    setPendingMemoryApproval(null);
  }, [pendingMemoryApproval, rollbackCancelledTurn]);

  const handleSoloCancelar = useCallback(() => {
    setCancelModalOpen(false);
    const pending = cancelledTurnRef.current;
    keepCancelledRef.current = true;
    if (pending) {
      // Wait for the backend to register the keep choice before the abort
      // fallback fires: aborting earlier can beat the POST and the loop
      // rolls the turn back instead of saving the partial response.
      void chatService.cancelStreamBySession(pending.sessionId, true).then(() => {
        window.setTimeout(() => chatService.cancelStream(), 3000);
      });
    } else {
      window.setTimeout(() => chatService.cancelStream(), 3000);
    }
    if (pendingMemoryApproval) {
      void approvalService.resolve(pendingMemoryApproval.approval_id, false).catch(() => {});
    }
    setPendingMemoryApproval(null);
  }, [pendingMemoryApproval]);

  /* ---- keyboard ---- */
  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      // Usar refs + valor actual del textarea: el callback puede quedar
      // con un closure viejo justo cuando la lista se actualiza por fetch.
      const liveValue = e.currentTarget.value;
      const liveOpen = liveValue.startsWith("/") && paletteOptionsRef.current.length > 0;
      const open = agentPaletteOpen || liveOpen;
      if (open) {
        const len = paletteOptionsRef.current.length || agentPaletteOptions.length;
        // Letra con lista exacta de agentes (/agent ): no se escribe en el
        // textarea, reemplaza la inicial del filtro (b -> los que empiezan
        // con b; después f -> los que empiezan con f). Va antes del chequeo
        // de lista vacía: si la inicial no encontró nada, la siguiente letra
        // igual reemplaza en vez de acumularse (f + j = j, no fj).
        if (
          e.key.length === 1 &&
          !e.ctrlKey && !e.metaKey && !e.altKey &&
          /[a-zA-ZñÑ]/.test(e.key)
        ) {
          const spaceIdx = liveValue.indexOf(" ");
          const rawCmd = spaceIdx === -1 ? liveValue : liveValue.slice(0, spaceIdx);
          if (spaceIdx !== -1 && normalizeSlashCmd(rawCmd) === "agent") {
            e.preventDefault();
            e.stopPropagation();
            setInput(`${rawCmd} ${e.key.toLowerCase()}`);
            setAgentPaletteIndex(0);
            return;
          }
        }
        // Sin opciones: no frenar teclas, que se vea
        // que no hay nada para elegir en vez de parecer muerto.
        if (len === 0) {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            setAgentPaletteIndex(0);
            setInput("");
          }
          return;
        }
        // Flechas: solo mueven el resaltado, nunca tocan recursos.
        if (e.key === "ArrowDown") {
          e.preventDefault();
          e.stopPropagation();
          setAgentPaletteIndex((prev) => (prev + 1) % len);
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          e.stopPropagation();
          setAgentPaletteIndex((prev) => (prev - 1 + len) % len);
          return;
        }
        // Espacio: si hay opciones es del desplegable, nunca del textarea.
        // Hace lo mismo que Enter (toggle/select).
        if (e.key === " " || (e as unknown as { code?: string }).code === "Space") {
          e.preventDefault();
          e.stopPropagation();
          const idx =
            paletteIndexRef.current >= 0 && paletteIndexRef.current < len
              ? paletteIndexRef.current
              : safePaletteIndex;
          selectAgentPaletteOption(idx);
          return;
        }
        if (e.key === "Enter" || e.key === "Tab") {
          e.preventDefault();
          e.stopPropagation();
          const idx =
            paletteIndexRef.current >= 0 && paletteIndexRef.current < len
              ? paletteIndexRef.current
              : safePaletteIndex;
          selectAgentPaletteOption(idx);
          return;
        }
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          setAgentPaletteIndex(0);
          setInput("");
          return;
        }
      }
      if (e.key === "Tab") {
        e.preventDefault();
        cycleChatTarget();
        return;
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [
      agentPaletteOpen,
      agentPaletteOptions.length,
      cycleChatTarget,
      handleSend,
      safePaletteIndex,
      selectAgentPaletteOption,
    ],
  );

  const downloadForFile = useCallback(
    (file: unknown, _m: Message): string | undefined => {
      const name = typeof file === "string" ? file : (file as { name?: unknown })?.name;
      if (!sessionId || typeof name !== "string" || !name) return undefined;
      const f = file as { id?: unknown };
      if (typeof f === "object" && f !== null && f.id != null) {
        return `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/attachments/by-id/${f.id}`;
      }
      return `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/attachments/by-name/${encodeURIComponent(name)}`;
    },
    [sessionId],
  );

  const renderedMessages = useMemo(() => {
    // Turns covered by the summary stay in DB (traces/metrics) but are
    // not rendered: the collapsible below replaces them in the view.
    const summaryTurn = summary?.turn_number ?? null;
    const visibleMessages = summaryTurn != null
      ? messages.filter((m) => m.turn == null || m.turn > summaryTurn)
      : messages;
    const rows = visibleMessages.map((msg) => (
      <MessageRow
        key={msg.id}
        message={msg}
        verboseMode={verboseMode}
        autoCloseBlocks
        feedback={msg.turn != null ? feedback[msg.turn] ?? null : null}
        onFeedback={vote}
        downloadForFile={downloadForFile}
        summarizing={summarizing}
        onDeleteTurn={isStreaming || summarizing || isProcessingAudio ? undefined : handleDeleteTurn}
        deletingTurn={deletingTurn}
      />
    ));
    if (!summary?.content) return rows;
    const handleSaveSummaryEdit = async (): Promise<void> => {
      if (!sessionId || summary.turn_number == null || summaryBusy) return;
      const text = summaryEditRef.current?.innerText ?? "";
      setSummaryBusy(true);
      try {
        await sessionService.updateSummary(sessionId, summary.turn_number, text);
        setSummaryEditing(false);
        await onSummaryAvailable?.();
      } catch (err) {
        console.error("Error guardando el resumen editado:", err);
        setSummaryError(
          err instanceof Error ? err.message : "No se pudo guardar el resumen.",
        );
      } finally {
        setSummaryBusy(false);
      }
    };
    const handleConfirmDeleteSummary = async (): Promise<void> => {
      if (!sessionId || summary.turn_number == null || summaryBusy) return;
      setSummaryBusy(true);
      try {
        await sessionService.deleteSummary(sessionId, summary.turn_number);
        setSummaryConfirmDelete(false);
        setSummaryEditing(false);
        await onSummaryAvailable?.();
      } catch (err) {
        console.error("Error eliminando el resumen:", err);
        setSummaryError(
          err instanceof Error ? err.message : "No se pudo eliminar el resumen.",
        );
      } finally {
        setSummaryBusy(false);
      }
    };
    const summaryBlock = (
      <div key="session-summary">
        <div
          className="rounded-xl border border-app-border bg-app-bg-tertiary"
          onMouseDown={(e) => {
            summaryDragStartRef.current = { x: e.clientX, y: e.clientY };
          }}
          onClick={(e) => {
            if ((e.target as HTMLElement).closest("a, button, input, select, textarea, label, audio, video, [contenteditable]")) return;
            // A drag that ends in a click (e.g. selecting text) must not
            // toggle: only a real click without movement closes/opens.
            const start = summaryDragStartRef.current;
            if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
            if (window.getSelection && window.getSelection()?.toString()) return;
            setSummaryOpen((v) => !v);
          }}
        >
          <div className="flex items-center gap-2 px-4 py-3">
            <button
              type="button"
              onClick={() => {
                if (window.getSelection && window.getSelection()?.toString()) return;
                setSummaryOpen((v) => !v);
              }}
              className="flex flex-1 items-center gap-2 text-left text-sm font-medium text-app-text"
              aria-expanded={summaryOpen}
            >
              <ChevronDown
                className={`h-4 w-4 shrink-0 transition-transform ${summaryOpen ? "rotate-180" : ""}`}
              />
              Resumen
            </button>
          </div>
          {summaryOpen && (
            <div className="px-4 pb-4 text-sm text-app-text-secondary">
              {summaryEditing ? (
                <div>
                  <div
                    ref={summaryEditRef}
                    contentEditable
                    suppressContentEditableWarning
                    className="whitespace-pre-wrap outline-none"
                  />
                  <div className="mt-3 flex gap-2">
                    <button
                      type="button"
                      disabled={summaryBusy}
                      onClick={handleSaveSummaryEdit}
                      className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15 disabled:opacity-50"
                    >
                      Guardar
                    </button>
                    <button
                      type="button"
                      disabled={summaryBusy}
                      onClick={() => setSummaryEditing(false)}
                      className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15 disabled:opacity-50"
                    >
                      Cancelar
                    </button>
                  </div>
                </div>
              ) : (
                <MarkdownRenderer content={summary.content} />
              )}
            </div>
          )}
        </div>
        <div className="mt-2 flex items-stretch gap-2">
          {summaryConfirmDelete ? (
            <>
              <span className="text-[11px] text-app-text-secondary">
                ¿Eliminar resumen?
              </span>
              <button
                type="button"
                disabled={summaryBusy}
                onClick={handleConfirmDeleteSummary}
                className="inline-flex items-center gap-1 rounded-full border border-red-500/30 bg-red-500/10 px-2 py-1 text-[11px] text-red-600 transition-colors hover:bg-red-500/15 disabled:opacity-50"
              >
                Sí
              </button>
              <button
                type="button"
                disabled={summaryBusy}
                onClick={() => setSummaryConfirmDelete(false)}
                className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15 disabled:opacity-50"
              >
                No
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(summary.content || "");
                }}
                className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15"
              >
                <Copy size={12} />
                Copiar
              </button>
              <button
                type="button"
                disabled={summarizing}
                onClick={() => {
                  setSummaryOpen(true);
                  setSummaryEditing(true);
                }}
                className="inline-flex items-center gap-1 rounded-full border border-app-primary/20 bg-app-primary/10 px-2 py-1 text-[11px] text-app-primary transition-colors hover:bg-app-primary/15 disabled:opacity-50"
              >
                <Pencil size={12} />
                Editar
              </button>
              <button
                type="button"
                disabled={summarizing}
                onClick={() => setSummaryConfirmDelete(true)}
                className="inline-flex items-center gap-1 rounded-full border border-red-500/30 bg-red-500/10 px-2 py-1 text-[11px] text-red-600 transition-colors hover:bg-red-500/15 disabled:opacity-50"
              >
                <Trash2 size={12} />
                Eliminar
              </button>
            </>
          )}
        </div>
      </div>
    );
    // The summary block goes below the fixed welcome message (rows[0]).
    return rows.length > 0
      ? [rows[0], summaryBlock, ...rows.slice(1)]
      : [summaryBlock];
  }, [messages, verboseMode, feedback, vote, downloadForFile, summary, summaryOpen, summarizing, summaryEditing, summaryConfirmDelete, summaryBusy, sessionId, onSummaryAvailable, handleDeleteTurn, deletingTurn]);

  /* ---- render ---- */
  return (
    <div className="flex flex-col h-full bg-app-bg transition-colors">
      {/* ========== HEADER (95px) ========== */}
      <header
        className="flex items-center px-6 sm:px-8 shrink-0 border-b border-app-border
                   bg-white"
        style={{ height: "95px" }}
      >
        {/* Left: Ventana de Contexto gauge + info */}
        <div className="flex items-center gap-3 shrink-0 pr-4">
          <div
            className="flex flex-col items-center"
            title="Cuánto espacio de contexto del modelo se está usando"
          >
            <span className="text-sm text-app-text-secondary">
              Ventana de Contexto
            </span>
            {contextLoading ? (
              <div
                className="flex h-[68px] w-[120px] items-center justify-center"
                role="status"
                aria-label="Cargando ventana de contexto"
              >
                <LoaderCircle className="h-6 w-6 animate-spin text-app-primary" />
              </div>
            ) : contextError ? (
              <div
                className="flex h-[68px] w-[120px] items-center justify-center px-2 text-center text-xs text-red-600"
                role="alert"
                title={contextError}
              >
                Error al cargar contexto
              </div>
            ) : (
              <ContextGauge percent={contextPercent} />
            )}
          </div>
          <div className="flex flex-col text-xs text-app-text-secondary leading-tight">
            <span>
              Tokens utilizados:{" "}
              <span className="font-medium text-app-text">
                {tokensUsed != null ? tokensUsed.toLocaleString() : "—"}
              </span>
            </span>
            <span>
              Turnos totales:{" "}
              <span className="font-medium text-app-text">
                {totalTurns != null ? totalTurns.toLocaleString() : "—"}
              </span>
            </span>
            <span>
              Turnos en contexto:{" "}
              <span className="font-medium text-app-text">
                {loadedTurns != null ? loadedTurns.toLocaleString() : "—"}
              </span>
            </span>
          </div>
        </div>

        {/* Center: logo + title */}
        <div className="flex-1 flex items-center justify-center gap-2 sm:gap-3">
          <img
            src={LogoImage}
            alt={"<cliente>nombre_cliente</cliente> Logo"}
            className="h-9 sm:h-[95px] w-auto"
          />
          <h1 className="text-lg sm:text-2xl font-semibold text-app-text">
            {/* @ts-ignore */}
            <nombre>nombre_proyecto</nombre>
          </h1>
        </div>

        {/* Right: Telegram toggle + scheduler + notificaciones + docs + métricas + salir */}
        <div className="flex items-center gap-1 shrink-0">
          {/* Telegram toggle — mismo formato y colores que el toggle de verbose */}
          <button
            type="button"
            role="switch"
            aria-checked={telegramEnabled}
            onClick={() => onTelegramToggle(!telegramEnabled)}
            title={telegramEnabled ? "Telegram activado" : "Telegram desactivado"}
            className="flex items-center gap-2 px-2 h-9 sm:h-10 rounded-md hover:bg-app-bg-tertiary/60 transition-colors"
          >
            <svg
              viewBox="0 0 24 24"
              className="w-6 h-6"
              style={{ color: "#229ED9" }}
              fill="currentColor"
              aria-hidden="true"
            >
              <path d="M9.04 18.65l.28-4.23 7.68-6.92c.34-.31-.07-.46-.52-.19L7.74 13.3 3.64 12c-.88-.25-.89-.86.2-1.3l15.97-6.16c.73-.33 1.43.18 1.15 1.3l-2.72 12.81c-.19.91-.74 1.13-1.5.71l-4.14-3.05-1.99 1.93c-.23.23-.42.42-.83.42z" />
            </svg>
            <span
              className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors focus:outline-none focus:ring-2 focus:ring-app-primary-light ${
                telegramEnabled ? "bg-app-primary" : "bg-app-bg-tertiary"
              }`}
            >
              <span
                className={`pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
                  telegramEnabled ? "translate-x-4" : "translate-x-0"
                }`}
              />
            </span>
          </button>

          {/* Notificaciones de workflows y tareas programadas — campanita con badge */}
          <div className="relative">
            <Button
              variant="ghost"
              size="sm"
              onClick={toggleNotifications}
              className="relative gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
              title="Notificaciones"
            >
              <Bell size={16} />
              {unreadCount > 0 && (
                <span
                  className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full text-[10px] font-semibold leading-4 text-white"
                  style={{ backgroundImage: "linear-gradient(to right, #4f46e5, #8b5cf6)" }}
                >
                  {unreadCount > 9 ? "9+" : unreadCount}
                </span>
              )}
            </Button>

            {showNotifications && (
              <>
                {/* Click-away overlay */}
                <div
                  className="fixed inset-0 z-40"
                  onClick={() => setShowNotifications(false)}
                />
                <div className="absolute right-0 top-full mt-2 z-50 w-80 max-w-[calc(100vw-2rem)] bg-white border border-gray-200 rounded-xl shadow-lg overflow-hidden">
                  <div className="flex items-center justify-between px-4 py-2.5 border-b border-gray-200">
                    <span className="text-sm font-medium text-app-text">
                      Notificaciones
                    </span>
                    {notifications.length > 0 && onClearNotifications && (
                      <button
                        type="button"
                        onClick={onClearNotifications}
                        className="text-xs text-app-text-secondary hover:text-app-primary transition-colors"
                        title="Limpiar notificaciones"
                      >
                        Limpiar
                      </button>
                    )}
                  </div>
                  <div className="max-h-72 overflow-y-auto">
                    {notifications.length === 0 ? (
                      <p className="text-sm text-app-text-secondary px-4 py-6 text-center">
                        Sin notificaciones todavía.
                      </p>
                    ) : (
                      <ul className="divide-y divide-gray-100">
                        {notifications.map((n) => (
                          <li
                            key={n.id}
                            className={`group flex gap-2.5 px-4 py-3 ${
                              freshNotificationIds.includes(n.id) ? "bg-app-primary/5" : ""
                            } ${onSelectNotification ? "cursor-pointer hover:bg-gray-50" : ""}`}
                            onClick={() => {
                              if (onSelectNotification) {
                                onSelectNotification(n);
                                setShowNotifications(false);
                              }
                            }}
                            title="Ver el resultado completo"
                          >
                            {n.status === "success" ? (
                              <CheckCircle2 size={16} className="shrink-0 mt-0.5 text-green-600" />
                            ) : (
                              <XCircle size={16} className="shrink-0 mt-0.5 text-red-500" />
                            )}
                            <div className="min-w-0 flex-1">
                              <p className="text-sm font-medium text-app-text break-words">
                                {n.title}
                              </p>
                              <p className="text-xs text-app-text-secondary">
                                {formatNotificationDate(n.created_at)}
                                {" · "}
                                {n.kind === "workflow" ? "Workflow" : "Tarea programada"}
                                {" · "}
                                {n.status === "success" ? "Ejecutado con éxito" : "Falló"}
                              </p>
                              {n.message && (
                                <p className="text-xs text-app-text-secondary mt-1 line-clamp-6 whitespace-pre-line break-words">
                                  {n.message}
                                </p>
                              )}
                            </div>
                            {onDeleteNotification && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onDeleteNotification(n.id);
                                }}
                                className="shrink-0 self-start rounded p-1 text-app-text-secondary opacity-0 group-hover:opacity-100 hover:bg-red-100 hover:text-app-error transition-all"
                                aria-label="Eliminar notificación"
                                title="Eliminar notificación"
                              >
                                <Trash2 size={14} />
                              </button>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>

          <Button
            variant="ghost"
            size="sm"
            onClick={handleOpenDocs}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
            title="Documentación"
          >
            <BookOpen size={16} />
            <span className="hidden sm:inline">Docs</span>
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={onShowUsage || (() => {})}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
            title="Uso"
          >
            <TrendingUp size={16} />
            <span className="hidden sm:inline">Uso</span>
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={onShowBilling || (() => {})}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
            title="Facturación"
          >
            <DollarSign size={16} />
            <span className="hidden sm:inline">Facturación</span>
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={onShowMetrics}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
          >
            <BarChart3 size={16} />
            <span className="hidden sm:inline">Métricas</span>
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={onShowTraces || (() => {})}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10"
            title="Trazas de ejecución"
          >
            <GitBranch size={16} />
            <span className="hidden sm:inline">Trazas</span>
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={handleShutdown}
            className="gap-1.5 sm:gap-2 text-sm h-9 sm:h-10 text-app-error hover:bg-red-50 hover:text-app-error"
            title="Cerrar aplicación"
          >
            <LogOut size={16} />
            <span className="hidden sm:inline">Salir</span>
          </Button>
        </div>

      </header>

      {/* ========== MESSAGES AREA ========== */}
      <div className="flex-1 min-h-0 relative">
        {showScrollButton && (
          <div className="absolute left-1/2 transform -translate-x-1/2 z-10" style={{ bottom: '30px' }}>
            <button
              type="button"
              onClick={() => {
                wheelUpRef.current = false;
                setAutoScrollEnabled(true);
                scrollToBraintom("smooth");
              }}
              className="w-10 h-10 rounded-full transition-all duration-200 flex items-center justify-center border border-app-primary/20 bg-app-primary/10 text-app-primary hover:bg-app-primary/20 hover:text-app-primary shadow-sm"
              title="Ir al final"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 14l-7 7m0 0l-7-7m7 7V3" />
              </svg>
            </button>
          </div>
        )}

        <div
          ref={messagesContainerRef}
          onScroll={handleMessagesScroll}
          onWheel={handleMessagesWheel}
          onPointerDown={handleMessagesPointerDown}
          className="h-full overflow-y-auto px-3 sm:px-4 py-4 sm:py-6 pr-3 sm:pr-5"
          style={{
            scrollbarWidth: "thin",
            scrollbarColor: "#d9d7d9 transparent",
          }}
        >
          <div className="relative max-w-full sm:max-w-3xl lg:max-w-4xl mx-auto space-y-4 sm:space-y-6">
            {renderedMessages}

            <div ref={messagesEndRef} />
          </div>
        </div>
      </div>

      {/* ========== INPUT AREA ========== */}
      <div
        className="shrink-0 border-t border-app-border bg-white
                   px-3 sm:px-4 py-3 sm:py-4"
      >
        <div className="max-w-full sm:max-w-3xl lg:max-w-4xl mx-auto">
          {/* Blocked banner: no provider/model selected yet (text only) */}
          {chatBlocked && (
            <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5">
              <span className="text-sm text-amber-800">
                Configur&aacute; un proveedor y un modelo para empezar.
              </span>
            </div>
          )}

          {/* Decision notice: continuity gate discarded pending work */}
          {decisionNotice && (
            <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 flex items-center justify-between gap-3">
              <span className="text-sm text-amber-800">{decisionNotice}</span>
              <button
                type="button"
                onClick={() => setDecisionNotice(null)}
                aria-label="Descartar aviso"
                className="shrink-0 text-amber-800 hover:text-amber-900 transition-colors"
              >
                ✕
              </button>
            </div>
          )}

          {/* File warning banner */}
          {fileWarning && (
            <FileWarningBanner
              message={fileWarning}
              onDismiss={() => setFileWarning(null)}
            />
          )}
          {agentLoadError && (
            <p className="mb-2 text-xs text-red-500" role="alert">
              No se pudieron cargar los agentes para el selector: {agentLoadError}
            </p>
          )}
          {configSaveError && (
            <p className="mb-2 text-xs text-red-500" role="alert">
              No se pudo guardar la configuración de esta sesión: {configSaveError}
            </p>
          )}
          {summaryError && (
            <div className="mb-2 flex items-start gap-2 text-xs text-red-500" role="alert">
              <p className="min-w-0 flex-1">{summaryError}</p>
              <button
                type="button"
                onClick={() => setSummaryError(null)}
                className="shrink-0 rounded p-0.5 text-red-400 transition-colors hover:bg-red-50 hover:text-red-600"
                aria-label="Cerrar mensaje de error"
              >
                <X size={14} />
              </button>
            </div>
          )}
          {summarizing && !isStreaming && (
            <div className="mb-2">
              <TypingIndicator label="Resumiendo..." />
            </div>
          )}

          {/* File chips */}
          {files.length > 0 && (
            <div className="flex flex-wrap gap-2 mb-3">
              {files.map((f, i) => (
                <FileChip key={`${f.name}-${i}`} file={f} onRemove={() => removeFile(i)} />
              ))}
            </div>
          )}
          {mediaSupportError && (
            <p className="text-xs text-app-text-secondary mb-2">{mediaSupportError}</p>
          )}
          {isRecordingAudio ? (
            <div className="flex items-center gap-3 text-xs text-app-text-secondary mb-2" role="status">
              <span>Grabando audio; tocá el botón para detener.</span>
              <div
                ref={audioWaveformRef}
                className="flex h-6 items-center gap-1"
                aria-hidden="true"
              >
                {Array.from({ length: 11 }, (_, index) => (
                  <span
                    key={index}
                    data-audio-wave-bar=""
                    className="w-1 rounded-full bg-red-500"
                    style={{ height: "3px" }}
                  />
                ))}
              </div>
            </div>
          ) : isProcessingAudio ? (
            <p className="text-xs text-app-text-secondary mb-2" role="status">
              Procesando audio...
            </p>
          ) : recordedAudioFile ? (
            <p className="text-xs text-app-text-secondary mb-2" role="status">
              Audio listo para enviar. Usá la papelera para descartarlo y grabar de nuevo.
            </p>
          ) : null}

          {/* Hidden file input */}
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={handleFilesSelected}
          />

          <div className="relative min-w-0 rounded-2xl border border-app-border bg-white transition-colors focus-within:border-app-primary focus-within:ring-2 focus-within:ring-app-primary/30">
            {agentPaletteOpen && (
              <div
                role="listbox"
                aria-label="Comandos"
                className="absolute left-2 right-2 bottom-full z-30 mb-2 max-h-64 overflow-y-auto rounded-xl border border-app-border bg-white shadow-lg"
              >
                <p className="px-3 pt-2 text-[11px] font-semibold uppercase tracking-wide text-app-text-secondary">
                  {slashShowsCommands
                    ? "Comandos — escribí para filtrar"
                    : "Agentes — Enter para cambiar"}
                </p>
                {agentPaletteOptions.length === 0 ? (
                  <p className="px-3 py-3 text-sm text-app-text-secondary">
                    Sin resultados para ese filtro.
                  </p>
                ) : (
                <ul className="py-1">
                  {agentPaletteOptions.map((option, index) => {
                    const isActive = index === safePaletteIndex;
                    const isAdded = option.badge === "actual";
                    return (
                      <li key={option.key}>
                        <div
                          role="option"
                          aria-selected={isActive}
                          aria-disabled={option.disabled ? "true" : undefined}
                          data-palette-idx={index}
                          data-active={isActive ? "true" : "false"}
                          onMouseMove={() => {
                            if (agentPaletteIndex !== index) setAgentPaletteIndex(index);
                          }}
                          onClick={() => selectAgentPaletteOption(index)}
                          className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm transition-colors ${option.disabled ? "opacity-50 cursor-not-allowed" : "cursor-pointer"} ${
                            isActive
                              ? "bg-app-primary text-app-primary-text"
                              : isAdded
                                ? "bg-app-primary/5 text-app-text"
                                : "text-app-text"
                          }`}
                        >
                          <span className="min-w-0 flex-1">
                            <span className="block truncate font-medium">
                              {isAdded ? "✓ " : ""}
                              {option.label}
                            </span>
                            {option.sub && (
                              <span
                                className={`block truncate text-xs ${
                                  isActive ? "text-app-primary-text/80" : "text-app-text-secondary"
                                }`}
                              >
                                {option.sub}
                              </span>
                            )}
                          </span>
                          {option.badge && (
                            <span
                              className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${
                                isActive
                                  ? "bg-app-primary-text/20 text-app-primary-text"
                                  : "bg-app-primary/10 text-app-primary"
                              }`}
                            >
                              {option.badge}
                            </span>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
                )}
                <p className="px-3 pb-2 text-[11px] text-app-text-secondary">
                  ↑↓ mueven · letra filtra por inicial · Enter o Espacio elige · Esc cierra
                </p>
              </div>
            )}
            {turnDeleteError && (
              <div className="px-3 pb-1 text-[11px] text-red-600">{turnDeleteError}</div>
            )}
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => handleAgentInputChange(e.target.value)}
              onPaste={handlePaste}
              onKeyDown={handleKeyDown}
              disabled={chatBlocked || summarizing || deletingTurn || isRecordingAudio || isProcessingAudio}
              placeholder={
                chatBlocked
                  ? "Configurá un proveedor y un modelo para empezar..."
                  : deletingTurn
                    ? "Eliminando turno..."
                    : summarizing
                    ? "Resumiendo..."
                    : isRecordingAudio
                    ? "Grabando audio..."
                    : isProcessingAudio
                      ? "Procesando audio..."
                  : "Escribí tu consulta... ( / para cambiar agentes)"
              }
              rows={1}
              className="block w-full resize-none rounded-t-2xl border-0
                         bg-transparent disabled:bg-gray-50 disabled:text-gray-400
                         text-app-text placeholder:text-app-text-secondary
                         focus:outline-none focus:ring-0
                         transition-colors
                         overflow-y-auto px-3 pt-3 pb-2 sm:pt-4
                         min-h-[44px] sm:min-h-[52px]"
              style={{
                maxHeight: `${CHAT_INPUT_MAX_HEIGHT}px`,
              }}
            />

            <div className="flex min-w-0 items-center justify-between gap-2 px-3 pb-2">
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={chatBlocked || deletingTurn || isRecordingAudio || isProcessingAudio}
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full
                             bg-app-primary/10 text-app-primary transition-all duration-150
                             hover:bg-app-primary/20 disabled:cursor-not-allowed disabled:opacity-40
                             sm:h-8 sm:w-8"
                  aria-label="Adjuntar archivos"
                  title="Adjuntar archivos"
                >
                  <Paperclip size={16} />
                </button>

                <button
                  type="button"
                  onClick={cycleChatTarget}
                  disabled={isStreaming || (availableAgents.length === 0 && chatConfig.target.type === "router")}
                  className="min-w-0 max-w-[calc(100%-40px)] truncate rounded-full border bg-white
                             px-2.5 py-1 text-[11px] font-semibold shadow-sm transition-colors
                             disabled:cursor-not-allowed disabled:opacity-60"
                  style={
                    agentColor
                      ? { color: agentColor, borderColor: agentColor }
                      : undefined
                  }
                  aria-label={`Destino actual: ${
                    chatConfig.target.type === "agent"
                      ? chatConfig.target.name || "Agente"
                      : "Router"
                  }. Presioná TAB para cambiar.`}
                  title="Destino del chat. Presioná TAB para cambiar entre agentes y Router."
                >
                  {chatConfig.target.type === "agent"
                    ? chatConfig.target.name || "Agente"
                    : "Router"}
                </button>
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={
                    isRecordingAudio
                      ? stopAudioRecording
                      : recordedAudioFile
                        ? () => {
                            setRecordedAudioFile(null);
                            setFileWarning(null);
                          }
                        : () => void startAudioRecording()
                  }
                  disabled={
                    !isRecordingAudio &&
                    (isProcessingAudio ||
                      (!recordedAudioFile && (chatBlocked || isStreaming || summarizing || deletingTurn)))
                  }
                  className={`flex h-7 w-7 items-center justify-center rounded-full transition-all duration-150
                              disabled:cursor-not-allowed disabled:opacity-40 sm:h-8 sm:w-8
                              ${isRecordingAudio || recordedAudioFile
                                ? "bg-red-100 text-red-600 hover:bg-red-200"
                                : "bg-app-primary/10 text-app-primary hover:bg-app-primary/20"}`}
                  aria-label={
                    isRecordingAudio
                      ? "Detener grabación de audio"
                      : isProcessingAudio
                        ? "Procesando audio"
                        : recordedAudioFile
                          ? "Descartar grabación"
                        : "Grabar audio"
                  }
                  title={
                    isRecordingAudio
                      ? "Detener grabación"
                      : isProcessingAudio
                        ? "Procesando audio..."
                        : recordedAudioFile
                          ? "Descartar grabación y volver a grabar"
                        : "Grabar audio"
                  }
                  aria-pressed={isRecordingAudio}
                >
                  {isRecordingAudio ? (
                    <Square size={13} />
                  ) : isProcessingAudio ? (
                    <LoaderCircle size={16} className="animate-spin" />
                  ) : recordedAudioFile ? (
                    <Trash2 size={15} />
                  ) : (
                    <Mic size={16} />
                  )}
                </button>

                {isStreaming ? (
                  <button
                    type="button"
                    onClick={handleCancel}
                    className="flex h-7 w-7 items-center justify-center rounded-full
                               bg-app-primary/20 text-app-primary shadow-sm transition-all duration-150
                               hover:opacity-90 active:scale-95 sm:h-8 sm:w-8"
                    aria-label="Detener generación"
                  >
                    <Square size={14} />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handleSend}
                    disabled={
                      (!input.trim() && files.length === 0 && !recordedAudioFile) ||
                      input.trim().startsWith("/") ||
                      chatBlocked ||
                      summarizing ||
                      deletingTurn ||
                      isRecordingAudio ||
                      isProcessingAudio
                    }
                    className="flex h-7 w-7 items-center justify-center rounded-full
                               bg-gradient-to-r from-app-primary to-app-gradient-secondary
                               shadow-sm transition-all duration-150 hover:opacity-90 active:scale-95
                               disabled:cursor-not-allowed disabled:opacity-40 sm:h-8 sm:w-8"
                    aria-label="Enviar mensaje"
                  >
                    <Send size={14} className="text-app-primary-text" />
                  </button>
                )}
              </div>
            </div>

            {(isStreaming || summarizing) && (
              <div
                className="activity-bar absolute left-0 right-0 pointer-events-none"
                style={{ bottom: "-4px" }}
                aria-hidden="true"
              />
            )}
          </div>
        </div>
      </div>
      <Dialog open={cancelModalOpen} onOpenChange={setCancelModalOpen}>
        <DialogContent className="max-w-2xl w-[min(640px,calc(100vw-2rem))] max-h-[80vh] flex flex-col overflow-hidden">
          <DialogHeader className="shrink-0 pb-4">
            <DialogTitle>Cancelar respuesta</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto pt-1">
            <p className="text-sm text-app-text-secondary">
              La generación está en curso. ¿Qué querés hacer?
            </p>
          </div>
          <DialogFooter className="shrink-0 pt-4">
            <Button type="button" variant="outline" onClick={handleSoloCancelar}>
              Solo cancelar
            </Button>
            <Button type="button" variant="destructive" onClick={handleEliminarMensaje}>
              Eliminar mensaje
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <MemoryApprovalModal
        approval={pendingMemoryApproval}
        onResolved={(approved) => {
          setPendingMemoryApproval(null);
          // A saved preference must show up in Config immediately, even if
          // the user is sitting there: same focus event refreshAll uses to
          // force every panel to reload.
          if (approved) window.dispatchEvent(new Event("focus"));
        }}
      />
    </div>
  );
  },
);

