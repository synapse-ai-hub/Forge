import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
  type ChangeEvent,
  type FormEvent,
} from "react";
import { flushSync } from "react-dom";
import { Download, Play, ShieldCheck, Paperclip } from "lucide-react";
import { FileChip, FileWarningBanner, MessageRow } from "../components/chatBlocks";
import { CreateModelSelector } from "../components/CreateModelSelector";
import { CreatorChatComposer } from "../components/CreatorChatComposer";
import { readCreatorSessionModel } from "../utils/creatorModel";
import { ResourceCards } from "../components/ResourceCards";
import { SchedulePicker, type ScheduleSlot } from "../components/SchedulePicker";
import {
  EMPTY_SELECTION,
  selectionFromSetup,
  selectionToRequest,
  type ResourceSelection,
} from "../utils/resourceSelection";
import type { Message, ContentBlock } from "../App";
import { downloadMarkdownFile, fetchConversationMarkdown, sanitizeTitleForFile } from "../utils/conversationExport";
import { API_BASE_URL, type ApiResponse } from "../config/api";
import { Button } from "../components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { CreatorHistory } from "../components/CreatorHistory";
import { newCreatorId, type CreatorConversation } from
"../services/creatorHistoryService";
import { useCreatorVerify, VerifyToastBanner } from "../hooks/useCreatorVerify";
import {
  getTextOutputBlockMessage,
  useMediaInputSupport,
} from "../hooks/useMediaInputSupport";
import {
  getPastedImageFiles,
  isSupportedImageFile,
  isSupportedVideoFile,
} from "../utils/fileAttachments";
import { useAudioPreviewBlocks } from "../hooks/useAudioPreviewBlocks";
import workflowService from "../services/workflowService";

const API = API_BASE_URL + "/api";

const MAX_FILES = 10;
const MAX_FILE_SIZE = 10 * 1024 * 1024;
const MAX_TOTAL_SIZE = 25 * 1024 * 1024;

/** Generate a unique ID with safe fallback when crypto is unavailable. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).substring(2, 11)}`;
}

export function WorkflowInterface() {
  /* ---- state ---- */
  const inheritedSessionModel = readCreatorSessionModel();
  const [setupDone, setSetupDone] = useState(false);
  const [nombre, setNombre] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [nameError, setNameError] = useState<string | null>(null);
  const [setupError, setSetupError] = useState<string | null>(null);
  /* Selección efímera de modelo cloud para esta tarea (no se persiste) */
  const [createModel, setCreateModel] = useState<string | null>(null);
  const [createProvider, setCreateProvider] = useState<string | null>(null);
  const [draftCreateModel, setDraftCreateModel] = useState<string | null>(null);
  const [draftCreateProvider, setDraftCreateProvider] = useState<string | null>(null);
  const [createModelSelectionPending, setCreateModelSelectionPending] = useState(false);
  const handleCreateModelSelectionChange = useCallback(
    (model: string | null, provider: string | null, pending: boolean): void => {
      setDraftCreateModel(model);
      setDraftCreateProvider(provider);
      setCreateModelSelectionPending(pending);
      if (!pending && !model && !provider) {
        setCreateModel(null);
        setCreateProvider(null);
      }
    },
    [],
  );
  const effectiveModel = createModel ?? inheritedSessionModel.model;
  const effectiveProvider = createProvider ?? inheritedSessionModel.provider;
  const capabilityModel = createModelSelectionPending ? draftCreateModel : effectiveModel;
  const capabilityProvider = createModelSelectionPending ? draftCreateProvider : effectiveProvider;
  const {
    imageInputSupported,
    videoInputSupported,
    textOutputStatus,
    mediaSupportError,
  } = useMediaInputSupport(
    capabilityModel,
    capabilityProvider,
    true,
  );
  const textOutputBlockMessage = getTextOutputBlockMessage(textOutputStatus);
  /* Sin proveedores cloud configurados: la creación queda bloqueada */
  const [noProviders, setNoProviders] = useState(false);

  /* Recursos que el usuario eligió en las tarjetas de permisos: son obligatorios para el creador */
  const [seleccion, setSeleccion] = useState<ResourceSelection>(EMPTY_SELECTION);

  /* Programación opcional del workflow: apagada = ejecución manual */
  const [scheduleEnabled, setScheduleEnabled] = useState(false);
  const [scheduleTime, setScheduleTime] = useState("09:00");
  const [scheduleDays, setScheduleDays] = useState<number[]>([0, 1, 2, 3, 4, 5, 6]);
  const [scheduleSlots, setScheduleSlots] = useState<ScheduleSlot[]>([]);

  const [messages, setMessages] = useState<Message[]>([]);
  const createAudioPreviewBlocks = useAudioPreviewBlocks(messages);
  /* Conversation of the creator: the history sidebar reopens it later. */
  const creatorIdRef = useRef<string>(newCreatorId());
  const [historyKey, setHistoryKey] = useState(0);
  const [input, setInput] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [recordedAudioFile, setRecordedAudioFile] = useState<File | null>(null);
  const [fileWarning, setFileWarning] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  /* Shared verification (decision model verdict) for creator pages. */
  const { verifying, verifyToast, verificar } = useCreatorVerify("workflow");
  /* Workflow recién creado para probar */
  const [createdWorkflowName, setCreatedWorkflowName] = useState<string | null>(null);
  const [runMsg, setRunMsg] = useState<string | null>(null);
  const [runLoading, setRunLoading] = useState(false);
  const [createdWorkflowInputs, setCreatedWorkflowInputs] = useState<string[]>([]);
  const [createdWorkflowInputValues, setCreatedWorkflowInputValues] = useState<Record<string, string>>({});
  const [createdWorkflowInputsLoading, setCreatedWorkflowInputsLoading] = useState(false);
  const [createdWorkflowInputsError, setCreatedWorkflowInputsError] = useState(false);
  const [createdWorkflowInputsLoaded, setCreatedWorkflowInputsLoaded] = useState(false);

  /* ---- refs ---- */
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const setupFileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const cancelledTurnRef = useRef<{ userId: string; assistantId: string; text: string } | null>(null);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const keepCancelledRef = useRef(false);

  /* ---- auto scroll ---- */
  const [autoScrollEnabled, setAutoScrollEnabled] = useState(true);
  const [showScrollButton, setShowScrollButton] = useState(false);
  const userInteractionRef = useRef(false);
  const wheelUpRef = useRef(false);
  const isProgrammaticScrollRef = useRef(false);
  const programmaticScrollTargetRef = useRef<number | null>(null);
  const scrollFrameRef = useRef<number | null>(null);

  useEffect(() => {
    if (!createdWorkflowName) {
      setCreatedWorkflowInputs([]);
      setCreatedWorkflowInputValues({});
      setCreatedWorkflowInputsLoading(false);
      setCreatedWorkflowInputsError(false);
      setCreatedWorkflowInputsLoaded(false);
      return;
    }

    let active = true;
    setCreatedWorkflowInputsLoading(true);
    setCreatedWorkflowInputsError(false);
    setCreatedWorkflowInputsLoaded(false);
    setCreatedWorkflowInputs([]);
    setCreatedWorkflowInputValues({});
    void workflowService.list()
      .then((items) => {
        if (!active) return;
        const workflow = items.find((item) => item.name === createdWorkflowName);
        if (!workflow) throw new Error("No se encontró el workflow creado en la lista.");
        setCreatedWorkflowInputs(workflow.inputs || []);
        setCreatedWorkflowInputsLoaded(true);
      })
      .catch((err) => {
        if (!active) return;
        setCreatedWorkflowInputsError(true);
        setRunMsg(
          "Error cargando los argumentos del workflow: " +
          (err instanceof Error ? err.message : "Error desconocido"),
        );
      })
      .finally(() => {
        if (active) setCreatedWorkflowInputsLoading(false);
      });

    return () => { active = false; };
  }, [createdWorkflowName]);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    const el = messagesContainerRef.current;
    if (!el) return;
    isProgrammaticScrollRef.current = true;
    programmaticScrollTargetRef.current = el.scrollHeight;
    el.scrollTo({ top: el.scrollHeight, behavior });
  }, []);

  useEffect(() => {
    if (!autoScrollEnabled) return;
    if (scrollFrameRef.current !== null) cancelAnimationFrame(scrollFrameRef.current);
    scrollFrameRef.current = requestAnimationFrame(() => {
      scrollFrameRef.current = null;
      scrollToBottom(isStreaming ? "auto" : "smooth");
    });
    return () => {
      if (scrollFrameRef.current !== null) {
        cancelAnimationFrame(scrollFrameRef.current);
        scrollFrameRef.current = null;
      }
    };
  }, [messages, autoScrollEnabled, isStreaming, scrollToBottom]);

  const handleMessagesScroll = useCallback(() => {
    const el = messagesContainerRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
    setShowScrollButton(!nearBottom);
    if (userInteractionRef.current) {
      setAutoScrollEnabled(wheelUpRef.current ? false : nearBottom);
      return;
    }
    if (isProgrammaticScrollRef.current) {
      const target = programmaticScrollTargetRef.current;
      const reachedTarget = target != null && el.scrollTop + el.clientHeight >= target - 1;
      if (nearBottom || reachedTarget) {
        isProgrammaticScrollRef.current = false;
        programmaticScrollTargetRef.current = null;
      }
      return;
    }
    setAutoScrollEnabled(nearBottom);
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
    userInteractionRef.current = true;
    setTimeout(() => {
      userInteractionRef.current = false;
    }, 300);

    if (e.deltaY < 0) {
      wheelUpRef.current = true;
      setAutoScrollEnabled(false);
    } else {
      wheelUpRef.current = false;
    }
  }, []);

  /* ---- heartbeat ---- */
  useEffect(() => {
    const interval = setInterval(() => {
      fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    }, 10000);
    fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    return () => clearInterval(interval);
  }, []);

  /* ---- file validation (igual que chat principal y skill) ---- */
  const addFiles = useCallback(
    (selected: File[]) => {
      const valid: File[] = [];
      let warning: string | null = null;
      let currentTotalSize = files.reduce((sum, f) => sum + f.size, 0);
      for (const f of selected) {
        const isImage = isSupportedImageFile(f);
        const isVideo = isSupportedVideoFile(f);
        if (isImage && !imageInputSupported) {
          warning = `El modelo seleccionado no admite imágenes: ${f.name}.`;
          continue;
        }
        if (isVideo && !videoInputSupported) {
          warning = `El modelo seleccionado no admite videos: ${f.name}.`;
          continue;
        }
        if (f.size > MAX_FILE_SIZE) {
          warning = `Archivo demasiado grande: ${f.name} (máx 10 MB).`;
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
      return valid.length > 0;
    },
    [files, imageInputSupported, videoInputSupported],
  );

  const handleRecordedAudio = useCallback(
    (file: File): boolean => {
      if (!addFiles([file])) return false;
      setRecordedAudioFile(file);
      return true;
    },
    [addFiles],
  );

  const discardRecordedAudio = useCallback((): void => {
    if (!recordedAudioFile) return;
    setFiles((prev) => prev.filter((file) => file !== recordedAudioFile));
    setRecordedAudioFile(null);
  }, [recordedAudioFile]);

  const handleFilesSelected = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      addFiles(Array.from(e.target.files || []));
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (setupFileInputRef.current) setupFileInputRef.current.value = "";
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
    const removedFile = files[index];
    setFiles((prev) => prev.filter((_, i) => i !== index));
    setRecordedAudioFile((current) => current === removedFile ? null : current);
  }, [files]);

  useEffect(() => {
    if (!fileWarning) return;
    const timer = setTimeout(() => setFileWarning(null), 6000);
    return () => clearTimeout(timer);
  }, [fileWarning]);

  /* ---- validación del nombre ---- */
  const validarNombre = useCallback((val: string): boolean => {
    if (!val) { setNameError(null); return true; }
    if (val.includes(" ")) { setNameError("No debe contener espacios."); return false; }
    if (val !== val.toLowerCase()) { setNameError("Debe estar todo en minúscula."); return false; }
    if (!/^[a-z0-9-_]+$/.test(val)) { setNameError("Solo se permiten minúsculas, números, guiones y guion bajo."); return false; }
    setNameError(null);
    return true;
  }, []);

  /* ---- envío al backend (streaming SSE /api/create/workflow) ---- */
  const enviar = useCallback(
    async (texto: string, archivos: File[]) => {
      if (isStreaming) return;
      if (createModelSelectionPending) {
        setChatError("Aplicá la selección de modelo antes de iniciar.");
        return;
      }
      if (textOutputStatus !== "supported") {
        setChatError(
          textOutputBlockMessage ?? "No se puede iniciar con el modelo seleccionado.",
        );
        return;
      }
      if (!imageInputSupported && archivos.some(isSupportedImageFile)) {
        setFileWarning("El modelo seleccionado no admite imágenes; quitá las imágenes adjuntas antes de enviar.");
        return;
      }
      if (!videoInputSupported && archivos.some(isSupportedVideoFile)) {
        setFileWarning("El modelo seleccionado no admite videos; quitá los videos adjuntos antes de enviar.");
        return;
      }
      setInput("");
      setFiles([]);
      setRecordedAudioFile(null);
      setChatError(null);

      const audioBlocks = createAudioPreviewBlocks(archivos);
      const userMessage: Message = {
        id: generateId(),
        type: "user",
        content: texto,
        files: archivos.map((f) => ({ name: f.name, size: f.size })),
        blocks: audioBlocks.length ? audioBlocks : undefined,
      };
      const assistantId = generateId();
      const assistantMessage: Message = {
        id: assistantId,
        type: "assistant",
        content: "",
        isStreaming: true,
        blocks: [],
        toolCalls: [],
        toolResults: [],
      };
      setMessages((prev) => [...prev, userMessage, assistantMessage]);
      keepCancelledRef.current = false;
      cancelledTurnRef.current = { userId: userMessage.id, assistantId, text: texto };
      setAutoScrollEnabled(true);
      setIsStreaming(true);
      setRunMsg(null);

      let accumulatedContent = "";
      let accumulatedReasoning = "";
      let accumulatedBlocks: ContentBlock[] = [];

      const updateReasoningBlock = (): void => {
        const reasonText = accumulatedReasoning.trim();
        if (!reasonText) return;
        const last = accumulatedBlocks[accumulatedBlocks.length - 1];
        if (last && last.type === "reasoning") {
          last.content = reasonText;
        } else {
          accumulatedBlocks.push({ type: "reasoning", content: reasonText });
        }
      };

      const abort = new AbortController();
      abortRef.current = abort;

      try {
        const sel = selectionToRequest(seleccion) as Record<string, unknown>;
        const formData = new FormData();
        formData.append("descripcion", texto);
        if (nombre) formData.append("name", nombre);
        formData.append("creator_id", creatorIdRef.current);
        if (effectiveModel) formData.append("model", effectiveModel);
        if (effectiveProvider) formData.append("provider", effectiveProvider);
        for (const [k, v] of Object.entries(sel)) {
          formData.append(k, typeof v === "string" ? v : JSON.stringify(v ?? []));
        }
        if (scheduleEnabled) {
          formData.append(
            "schedule",
            JSON.stringify({
              enabled: true,
              slots: [{ time: scheduleTime, days: scheduleDays }, ...scheduleSlots],
            }),
          );
        }
        archivos.forEach((f) => formData.append("files", f));
        const resp = await fetch(`${API}/create/workflow`, {
          method: "POST",
          body: formData,
          signal: abort.signal,
        });
        if (!resp.ok) throw new Error("HTTP " + resp.status);

        const reader = resp.body!.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let retryActive = false;

        while (true) {
          const { done, value } = await reader.read();
          if (done) { buffer += decoder.decode(); break; }
          buffer += decoder.decode(value, { stream: true });

          const parts = buffer.split("\n\n");
          buffer = parts.pop() || "";
          for (const part of parts) {
            const lines = part.split("\n");
            for (const line of lines) {
              if (!line.startsWith("data: ")) continue;
              const data = line.slice(6);
              if (data === "[DONE]") break;
              let event: any;
              try { event = JSON.parse(data); } catch { continue; }

              // Transient retry notice (as in ChatInterface): cleared on the next event.
              if (retryActive && event.type !== "retry") {
                retryActive = false;
                setMessages((prev) =>
                  prev.map((m) => (m.id === assistantId ? { ...m, retryNotice: null } : m)),
                );
              }

              switch (event.type) {
                case "user_message": {
                  // Primer turno: el backend manda el formulario completo
                  // renderizado (mismo texto que se persiste y se ve al
                  // refrescar); reemplaza el mensaje optimista, que solo
                  // traía la descripción.
                  const renderedUserMessage = String(event.content || "");
                  if (renderedUserMessage) {
                    setMessages((prev) =>
                      prev.map((m) =>
                        m.id === userMessage.id ? { ...m, content: renderedUserMessage } : m,
                      ),
                    );
                  }
                  break;
                }

                case "retry":
                  retryActive = true;
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId ? { ...m, retryNotice: String(event.content || "") } : m,
                    ),
                  );
                  break;

                case "cancelled": {
                  if (keepCancelledRef.current) {
                    keepCancelledRef.current = false;
                    setMessages((prev) =>
                      prev.map((m) => {
                        if (m.id !== assistantId) return m;
                        const suffix = "Respuesta cancelada por el usuario.";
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
                  }
                  break;
                }

                case "chunk": {
                  accumulatedContent += event.content || "";
                  const last = accumulatedBlocks[accumulatedBlocks.length - 1];
                  if (last && last.type === "text") {
                    accumulatedBlocks[accumulatedBlocks.length - 1] = {
                      ...last,
                      content: last.content + (event.content || ""),
                    };
                  } else {
                    accumulatedBlocks.push({ type: "text", content: event.content || "" });
                  }
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId
                        ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks] }
                        : m,
                    ),
                  );
                  break;
                }

                case "reasoning": {
                  accumulatedReasoning += (event.content || "").replace(/\n+/g, " ");
                  updateReasoningBlock();
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId ? { ...m, blocks: [...accumulatedBlocks] } : m,
                    ),
                  );
                  break;
                }

                case "tool_call": {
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
                  accumulatedReasoning = "";
                  flushSync(() => {
                    setMessages((prev) =>
                      prev.map((m) => {
                        if (m.id !== assistantId) return m;
                        const tc = Array.isArray(m.toolCalls) ? m.toolCalls : [];
                        return { ...m, blocks: [...accumulatedBlocks], toolCalls: [...tc, validated] };
                      }),
                    );
                  });
                  await new Promise((resolve) => setTimeout(resolve, 0));
                  break;
                }

                case "tool_result": {
                  if (event.content) {
                    const payload =
                      typeof event.content === "object" && event.content !== null
                        ? event.content
                        : { name: "unknown", result: event.content };
                    const toolName =
                      typeof payload.name === "string" ? payload.name : "unknown";
                    const toolResultValue =
                      "result" in payload ? payload.result : payload;
                    // Backend emits results in call order: first pending wins.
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
                }

                case "workflow_result_final": {
                  const data = event.content || {};
                  const finalText =
                    data.status === "success"
                      ? data.message || "Workflow creado exitosamente."
                      : "Error: " + (data.message || "Error desconocido");
                  accumulatedContent += (accumulatedContent ? "\n\n" : "") + finalText;
                  accumulatedBlocks.push({ type: "text", content: finalText });
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId
                        ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks], isStreaming: false }
                        : m,
                    ),
                  );
                  setIsStreaming(false);
                  if (data.status === "success") {
                    const itemName = data?.data?.workflow;
                    if (typeof itemName === "string" && itemName) {
                      setCreatedWorkflowName(itemName);
                    }
                  }
                  break;
                }

                case "error": {
                  const errorText = String(event.content || "Error desconocido");
                  accumulatedContent = errorText;
                  accumulatedReasoning = "";
                  accumulatedBlocks = [{ type: "text", content: errorText }];
                  setMessages((prev) =>
                    prev.map((m) =>
                      m.id === assistantId
                        ? { ...m, content: accumulatedContent, blocks: [...accumulatedBlocks], isStreaming: false }
                        : m,
                    ),
                  );
                  setIsStreaming(false);
                  break;
                }

                case "aborted":
                  setMessages((prev) =>
                    prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m)),
                  );
                  setIsStreaming(false);
                  break;
              }
            }
          }
        }

        setMessages((prev) =>
          prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m)),
        );
      } catch (err: unknown) {
        if ((err as Error)?.name === "AbortError") {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m)),
          );
        } else {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m)),
          );
          setChatError("Error de conexión: " + ((err as Error)?.message || "Error desconocido"));
        }
      } finally {
        if (keepCancelledRef.current) {
          keepCancelledRef.current = false;
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantId) return m;
              const suffix = "Respuesta cancelada por el usuario.";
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
        }
        setIsStreaming(false);
        abortRef.current = null;
        setHistoryKey((k) => k + 1);
      }
    },
    [
      isStreaming,
      nombre,
      createModel,
      createProvider,
      effectiveModel,
      effectiveProvider,
      createModelSelectionPending,
      seleccion,
      scheduleEnabled,
      scheduleTime,
      scheduleDays,
      scheduleSlots,
      imageInputSupported,
      videoInputSupported,
      createAudioPreviewBlocks,
      textOutputStatus,
      textOutputBlockMessage,
    ],
  );

  /* ---- enviar desde el chat ---- */
  const handleSend = useCallback(() => {
    const text = input.trim();
    if ((!text && files.length === 0) || isStreaming) return;
    enviar(text, files);
  }, [input, files, isStreaming, enviar]);

  /* ---- detener streaming ---- */
  const handleCancel = useCallback(() => {
    setCancelModalOpen(true);
  }, []);

  const handleEliminarMensaje = useCallback(() => {
    setCancelModalOpen(false);
    const pending = cancelledTurnRef.current;
    cancelledTurnRef.current = null;
    if (pending) {
      setMessages((prev) =>
        prev.filter((m) => m.id !== pending.userId && m.id !== pending.assistantId),
      );
      setInput(pending.text);
    }
    void fetch(`${API}/chat/cancel-stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: creatorIdRef.current, keep: false }),
      keepalive: true,
    }).catch(() => {});
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);

  const handleSoloCancelar = useCallback(() => {
    setCancelModalOpen(false);
    keepCancelledRef.current = true;
    void fetch(`${API}/chat/cancel-stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: creatorIdRef.current, keep: true }),
      keepalive: true,
    })
      .catch(() => {})
      .then(() => {
        window.setTimeout(() => abortRef.current?.abort(), 3000);
      });
  }, []);

  /* ---- keyboard ---- */
  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [handleSend],
  );

  /* ---- setup: submit inicial ---- */
  const handleSetupSubmit = useCallback(
    (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      setSetupError(null);
      const nameVal = nombre.trim();
      const desc = descripcion.trim();
      if (!desc) { setSetupError("Completá la descripción."); return; }
      if (nameVal && !validarNombre(nameVal)) { setSetupError("Corregí el campo Nombre."); return; }
      if (createModelSelectionPending) {
        setSetupError("Aplicá la selección de modelo antes de iniciar.");
        return;
      }
      if (textOutputStatus !== "supported") {
        setSetupError(
          textOutputBlockMessage ?? "No se puede iniciar con el modelo seleccionado.",
        );
        return;
      }
      if (!imageInputSupported && files.some(isSupportedImageFile)) {
        setSetupError("El modelo seleccionado no admite imágenes. Quitá las imágenes adjuntas.");
        return;
      }
      if (!videoInputSupported && files.some(isSupportedVideoFile)) {
        setSetupError("El modelo seleccionado no admite videos. Quitá los videos adjuntos.");
        return;
      }
      if (scheduleEnabled) {
        if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(scheduleTime)) {
          setSetupError("Horario de programación inválido (formato HH:MM).");
          return;
        }
        if (scheduleDays.length === 0) {
          setSetupError("Seleccioná al menos un día para la programación.");
          return;
        }
        for (const slot of scheduleSlots) {
          if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(slot.time)) {
            setSetupError("Horario adicional inválido (formato HH:MM).");
            return;
          }
          if (slot.days.length === 0) {
            setSetupError("Cada horario adicional necesita al menos un día.");
            return;
          }
        }
      }
      setSetupDone(true);
      enviar(desc, files);
    },
    [
      nombre,
      descripcion,
      enviar,
      validarNombre,
      files,
      imageInputSupported,
      videoInputSupported,
      textOutputStatus,
      textOutputBlockMessage,
      createModelSelectionPending,
      scheduleEnabled,
      scheduleTime,
      scheduleDays,
      scheduleSlots,
    ],
  );

  const setupKeyDown = useCallback(
    (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        const target = e.target as HTMLElement;
        if (target.tagName === "TEXTAREA") return;
        e.preventDefault();
        const form = target.closest("form");
        form?.requestSubmit();
      }
    },
    [],
  );

  /* ---- historial del creador: empezar una conversación nueva o reabrir una ---- */
  /** Start a new conversation of the creator: stop the stream and clear the page. */
  const resetConversation = useCallback((): void => {
    abortRef.current?.abort();
    creatorIdRef.current = newCreatorId();
    setMessages([]);
    setSetupDone(false);
    setNombre("");
    setDescripcion("");
    setInput("");
    setChatError(null);
    setFiles([]);
    setRecordedAudioFile(null);
    setFileWarning(null);
    setSeleccion(EMPTY_SELECTION);
    setScheduleEnabled(false);
    setScheduleTime("09:00");
    setScheduleDays([0, 1, 2, 3, 4, 5, 6]);
    setScheduleSlots([]);
    setCreatedWorkflowName(null);
    setRunMsg(null);
    setRunLoading(false);
    setHistoryKey((k) => k + 1);
  }, []);

  /**
   * Reopen a stored conversation of the creator to keep modifying what was created.
   *
   * @param c - Conversation loaded from the history.
   */
  const restoreConversation = useCallback((c: CreatorConversation): void => {
    abortRef.current?.abort();
    wheelUpRef.current = false;
    setAutoScrollEnabled(true);
    const setup = c.setup as Record<string, any>;
    creatorIdRef.current = c.creator_id;
    setNombre(typeof setup.name === "string" ? setup.name : "");
    setDescripcion(typeof setup.descripcion === "string" ? setup.descripcion : "");
    setSeleccion(selectionFromSetup(setup));
    /* Schedule of the stored setup: off when there is none (manual run). */
    const storedSchedule = setup.schedule as { enabled?: boolean; slots?: Array<{ time?: string; days?: number[] }> } | null;
    const storedSlots = Array.isArray(storedSchedule?.slots) ? storedSchedule.slots : [];
    setScheduleEnabled(Boolean(storedSchedule?.enabled) && storedSlots.length > 0);
    setScheduleTime(storedSlots[0]?.time ?? "09:00");
    setScheduleDays(
      Array.isArray(storedSlots[0]?.days) && storedSlots[0].days.length > 0
        ? storedSlots[0].days
        : [0, 1, 2, 3, 4, 5, 6],
    );
    setScheduleSlots(
      storedSlots.slice(1).map((s) => ({
        time: typeof s.time === "string" ? s.time : "09:00",
        days: Array.isArray(s.days) ? s.days : [0, 1, 2, 3, 4, 5, 6],
      })),
    );
    setFiles([]);
    setRecordedAudioFile(null);
    const setupFiles = Array.isArray(setup.files) ? setup.files : [];
    let filesAttached = false;
    setMessages(c.messages.map((m) => {
      const base = { ...m, id: generateId(), isStreaming: false } as Message;
      if (!filesAttached && (m as any).type === "user" && setupFiles.length > 0) {
        (base as any).files = setupFiles;
        filesAttached = true;
      }
      return base;
    }));
    setCreatedWorkflowName(
      c.result?.status === "success" && c.result.action !== "question" ? c.result.item_name : null,
    );
    setRunMsg(null);
    setRunLoading(false);
    setInput("");
    setChatError(null);
    setFileWarning(null);
    setSetupDone(true);
    setHistoryKey((k) => k + 1);
  }, []);

  /* ---- render ---- */
  return (
    <div className="h-screen bg-app-bg flex flex-col overflow-hidden">
      {/* ========== HEADER ========== */}
      <header
        className="flex items-center shrink-0 bg-white px-4 border-b border-gray-200"
        style={{ height: "95px" }}
      >
        <div className="sm:w-44"></div>

        <div className="flex-1 flex items-center justify-center gap-2 sm:gap-3">
          <img
            src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png"
            alt="Logo"
            className="h-9 sm:h-[95px] w-auto"
            onError={(e) => {
              (e.currentTarget as HTMLImageElement).style.display = "none";
            }}
          />
          <span className="text-lg sm:text-2xl font-semibold" style={{ color: "#111827" }}>
            <span className="brand-word">synapseForge</span> — Creador de workflows
          </span>
        </div>

        <div className="sm:w-44"></div>
      </header>

      <div className="flex flex-1 min-h-0 overflow-hidden">
        <CreatorHistory
          kind="workflow"
          activeId={creatorIdRef.current}
          refreshKey={historyKey}
          onSelect={restoreConversation}
          onNew={resetConversation}
          onDeletedActive={resetConversation}
          disabled={isStreaming}
        />
        <div className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden">

      {!setupDone ? (
        /* ========== SETUP FORM ========== */
        <div className="flex-1 flex items-start justify-center p-6 bg-app-bg overflow-y-auto">
          <div className="w-full max-w-2xl bg-white rounded-xl border border-app-border shadow-sm p-6 space-y-5 my-6">
            <div className="text-sm text-gray-600">
              Un <strong>workflow</strong> es un flujo determinista de nodos (agentes, tools o RAG) que se ejecutan en steps: mismo step en paralelo, distinto step en secuencia. Describí qué tiene que hacer y el agente lo va a diseñar como YAML válido.
            </div>

            {setupError && (
              <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5">
                {setupError}
              </div>
            )}

            {noProviders && (
              <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-4 py-2.5">
                No hay proveedores configurados. Configur&aacute; una API key en la
                app principal (Configuraci&oacute;n &rarr; Providers) para poder crear workflows.
              </div>
            )}

            <form onSubmit={handleSetupSubmit} className="space-y-4">
              <div>
                <label htmlFor="workflow-name" className="block text-sm font-medium text-gray-700 mb-1">
                  Nombre <span className="text-xs text-app-text-secondary">(opcional)</span>
                </label>
                <input
                  id="workflow-name"
                  type="text"
                  value={nombre}
                  onChange={(e) => {
                    setNombre(e.target.value);
                    validarNombre(e.target.value);
                  }}
                  onKeyDown={setupKeyDown}
                  className="w-full border border-app-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary"
                  placeholder="Ej: reporte-diario"
                />
                <p className="text-xs text-app-text-secondary mt-1">
                  Si lo dejás vacío, el LLM infiere un nombre. Si lo escribís, debe tener solo minúsculas, números y guiones.
                </p>
                {nameError && <p className="text-xs text-red-500 mt-1">{nameError}</p>}
              </div>

              <div>
                <label htmlFor="workflow-descripcion" className="block text-sm font-medium text-gray-700 mb-1">
                  ¿Qué tiene que hacer el workflow? <span className="text-red-500">*</span>
                </label>
                <textarea
                  id="workflow-descripcion"
                  rows={4}
                  value={descripcion}
                  onChange={(e) => setDescripcion(e.target.value)}
                  onPaste={handlePaste}
                  className="w-full border border-app-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary resize-y"
                  placeholder="Ej: Un workflow que busque ventas del día con una tool, las analice con un agente y guarde el resumen. Dos steps: búsqueda y análisis."
                />
                <p className="text-xs text-app-text-secondary mt-1">
                  Describí los pasos, qué agentes/tools usa y cuál es el resultado final. El LLM va a diseñar los nodos y steps.
                </p>
              </div>

              <ResourceCards
                kinds={["agentes", "tools", "rag", "templates"]}
                selection={seleccion}
                onChange={setSeleccion}
                idPrefix="workflow"
              />

              <SchedulePicker
                idPrefix="workflow"
                enabled={scheduleEnabled}
                onEnabledChange={setScheduleEnabled}
                time={scheduleTime}
                onTimeChange={setScheduleTime}
                days={scheduleDays}
                onDaysChange={setScheduleDays}
                slots={scheduleSlots}
                onSlotsChange={setScheduleSlots}
              />

              <CreateModelSelector
                onApply={(m, p) => {
                  setCreateModel(m);
                  setCreateProvider(p);
                }}
                onSelectionChange={handleCreateModelSelectionChange}
                onProvidersChange={(count) => setNoProviders(count === 0)}
              />
              {createModelSelectionPending && textOutputStatus === "supported" ? (
                <p className="text-xs text-app-text-secondary mt-2" role="status">
                  Aplicá la selección de modelo antes de iniciar.
                </p>
              ) : textOutputBlockMessage ? (
                <p className="text-xs text-app-text-secondary mt-2" role="status">
                  {textOutputBlockMessage}
                </p>
              ) : null}

              <div>
                <span className="block text-sm font-medium text-gray-700 mb-1">
                  Archivos adjuntos <span className="text-xs text-app-text-secondary">(opcional)</span>
                </span>
                {mediaSupportError && (
                  <p className="text-xs text-app-text-secondary mb-2">{mediaSupportError}</p>
                )}
                {fileWarning && (
                  <FileWarningBanner message={fileWarning} onDismiss={() => setFileWarning(null)} />
                )}
                {files.length > 0 && (
                  <div className="flex flex-wrap gap-2 mb-2">
                    {files.map((f, i) => (
                      <FileChip key={`${f.name}-${i}`} file={f} onRemove={() => removeFile(i)} />
                    ))}
                  </div>
                )}
                <input
                  ref={setupFileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={handleFilesSelected}
                />
                <button
                  type="button"
                  onClick={() => setupFileInputRef.current?.click()}
                  title="Adjuntar archivos"
                  className="inline-flex items-center gap-1 text-xs text-app-primary hover:text-app-primary-light font-medium border border-app-border rounded-lg px-3 py-2 bg-white"
                >
                  <Paperclip size={14} />
                  Adjuntar archivos
                </button>
              </div>

              <button
                type="submit"
                disabled={
                  noProviders
                  || createModelSelectionPending
                  || textOutputStatus !== "supported"
                }
                className="w-full bg-gradient-to-r from-app-primary to-app-gradient-secondary text-white text-sm font-medium px-5 py-2.5 rounded-lg transition-colors hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Comenzar
              </button>
            </form>
          </div>
        </div>
      ) : (
        /* ========== CHAT ========== */
        <div className="flex-1 flex flex-col min-h-0">
          <div className="flex-1 min-h-0 relative">
            {showScrollButton && (
              <div className="absolute left-1/2 transform -translate-x-1/2 z-10" style={{ bottom: "30px" }}>
                <button
                  type="button"
                  onClick={() => {
                    wheelUpRef.current = false;
                    setAutoScrollEnabled(true);
                    scrollToBottom("smooth");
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
                {messages.map((msg) => (
                  <MessageRow
                    key={msg.id}
                    message={msg}
                    verboseMode={true}
                    showCopyButton={false}
                    autoCloseBlocks
                    downloadForFile={(file) => {
                      const name = typeof file === "string" ? file : file?.name;
                      const cid = creatorIdRef.current;
                      if (!cid || !name) return undefined;
                      return `${API}/create/history/${encodeURIComponent(cid)}/attachments/${encodeURIComponent(name)}`;
                    }}
                  />
                ))}
              </div>
            </div>
          </div>

          <div
            className="shrink-0 border-t border-app-border bg-white
                       px-3 sm:px-4 py-3 sm:py-4"
          >
            <div className="max-w-full sm:max-w-3xl lg:max-w-4xl mx-auto">
                            <>
                  {chatError && (
                    <div className="mb-2 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5">
                      {chatError}
                    </div>
                  )}

                  {fileWarning && (
                    <FileWarningBanner message={fileWarning} onDismiss={() => setFileWarning(null)} />
                  )}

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

                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    className="hidden"
                    onChange={handleFilesSelected}
                  />

                  {createdWorkflowName && createdWorkflowInputsLoading && (
                    <p className="text-xs text-app-text-secondary mb-2">Cargando argumentos del workflow...</p>
                  )}
                  {createdWorkflowInputs.length > 0 && (
                    <div className="grid gap-2 mb-2">
                      {createdWorkflowInputs.map((argument) => (
                        <label key={argument} className="block text-xs text-app-text-secondary">
                          <span className="mb-1 block">{argument}</span>
                          <input
                            type="text"
                            required
                            value={createdWorkflowInputValues[argument] || ""}
                            onChange={(event) => setCreatedWorkflowInputValues((previous) => ({
                              ...previous,
                              [argument]: event.target.value,
                            }))}
                            disabled={runLoading}
                            className="w-full rounded-lg border border-app-border px-3 py-2 text-sm text-app-text"
                            aria-label={`Argumento obligatorio ${argument} de ${createdWorkflowName}`}
                          />
                        </label>
                      ))}
                    </div>
                  )}

                  <div className="flex gap-2 mb-2">
                    <button
                      type="button"
                      disabled={
                        !createdWorkflowName ||
                        runLoading ||
                        createdWorkflowInputsLoading ||
                        createdWorkflowInputsError ||
                        !createdWorkflowInputsLoaded ||
                        createdWorkflowInputs.some(
                          (argument) => !(createdWorkflowInputValues[argument] || "").trim(),
                        )
                      }
                      title={createdWorkflowName ? `Probar ${createdWorkflowName}` : "Todavía no hay workflow creado"}
                      onClick={async () => {
                        if (
                          !createdWorkflowName ||
                          !createdWorkflowInputsLoaded ||
                          createdWorkflowInputsError ||
                          createdWorkflowInputs.some(
                            (argument) => !(createdWorkflowInputValues[argument] || "").trim(),
                          )
                        ) return;
                        try {
                          setRunLoading(true);
                          setRunMsg(null);
                          await workflowService.run(createdWorkflowName, createdWorkflowInputValues);
                          setRunMsg(`Workflow «${createdWorkflowName}» en ejecución.`);
                        } catch (err) {
                          setRunMsg("Error: " + (err instanceof Error ? err.message : "No se pudo ejecutar el workflow."));
                        } finally {
                          setRunLoading(false);
                        }
                      }}
                      className="flex items-center gap-1 bg-app-bg-tertiary text-app-text text-sm font-medium px-4 py-2 rounded-lg hover:bg-app-bg-secondary transition-colors border border-app-border disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      <Play size={14} />
                      {runLoading ? "Ejecutando..." : "Probar"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void verificar(creatorIdRef.current, isStreaming || messages.length === 0)}
                      disabled={verifying || isStreaming || messages.length === 0}
                      title="Verificar si el trabajo cumple con lo pedido"
                      className="flex items-center gap-1 bg-app-bg-tertiary text-app-text text-sm font-medium px-4 py-2 rounded-lg hover:bg-app-bg-secondary transition-colors border border-app-border disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      <ShieldCheck size={14} />
                      {verifying ? "Verificando..." : "Verificar"}
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          setDownloadError(null);
                          const firstUser = messages.find((m) => m.type === "user")?.content?.trim().replace(/\s+/g, " ").slice(0, 60) || "";
                          const sessionTitle = (nombre?.trim() || firstUser || creatorIdRef.current.slice(0, 8));
                          const fileTitle = `workflow-${sessionTitle}`;
                          const md = await fetchConversationMarkdown(messages, fileTitle);
                          downloadMarkdownFile(md, sanitizeTitleForFile(fileTitle, creatorIdRef.current.slice(0, 8)));
                        } catch (err) {
                          setDownloadError(err instanceof Error ? err.message : "No se pudo descargar la conversación.");
                        }
                      }}
                      className="flex items-center gap-1 bg-app-bg-tertiary text-app-text text-sm font-medium px-4 py-2 rounded-lg hover:bg-app-bg-secondary transition-colors border border-app-border"
                    >
                      <Download size={14} />
                      Descargar conversación
                    </button>
                  </div>
                  {runMsg && (
                    <p className="text-sm text-app-text-secondary mb-2">{runMsg}</p>
                  )}
                  {downloadError && (
                    <p className="text-sm text-red-600 mb-2">{downloadError}</p>
                  )}
                  <VerifyToastBanner toast={verifyToast} />

                  <CreatorChatComposer
                    input={input}
                    onInputChange={setInput}
                    onPaste={handlePaste}
                    onKeyDown={handleKeyDown}
                    onAttach={() => fileInputRef.current?.click()}
                    isStreaming={isStreaming}
                    onCancel={handleCancel}
                    onSend={handleSend}
                    sendDisabled={(!input.trim() && files.length === 0) || createModelSelectionPending}
                    recordedAudioFile={recordedAudioFile}
                    onRecordedAudio={handleRecordedAudio}
                    onDiscardRecordedAudio={discardRecordedAudio}
                    model={effectiveModel}
                    provider={effectiveProvider}
                    onModelApply={(model, provider) => {
                      setCreateModel(model);
                      setCreateProvider(provider);
                    }}
                    onModelSelectionChange={handleCreateModelSelectionChange}
                  />
              </>
            </div>
          </div>
        </div>
      )}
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
    </div>
  );
}

export default WorkflowInterface;
