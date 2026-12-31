import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
  type ChangeEvent,
  type FormEvent,
  type ReactElement,
} from "react";
import { flushSync } from "react-dom";
import { Plus, Trash2, Download, Play, ShieldCheck, Paperclip } from "lucide-react";
import { FileChip, FileWarningBanner, MessageRow } from "../components/chatBlocks";
import { CreateModelSelector } from "../components/CreateModelSelector";
import { CreatorChatComposer } from "../components/CreatorChatComposer";
import { readCreatorSessionModel } from "../utils/creatorModel";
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

/** Campo declarado por el usuario en el setup (parámetro o dato externo). */
interface CampoDeclarado {
  name: string;
  type: string;
  description: string;
  required: boolean;
}

const TIPOS_CAMPO = ["string", "number", "boolean", "object", "array"] as const;

export function ToolInterface() {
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

  // Parámetros y datos externos son opcionales: el LLM los puede inferir.
  const [parametros, setParametros] = useState<CampoDeclarado[]>([]);
  const [datos, setDatos] = useState<CampoDeclarado[]>([]);
  const [parametrosAbierto, setParametrosAbierto] = useState(false);
  const [datosAbierto, setDatosAbierto] = useState(false);

  const [messages, setMessages] = useState<Message[]>([]);
  const createAudioPreviewBlocks = useAudioPreviewBlocks(messages);
  /* Conversation of the creator: the history sidebar reopens it later. */
  const creatorIdRef = useRef<string>(newCreatorId());
  const editorDragStartRef = useRef<{ x: number; y: number } | null>(null);
  const [historyKey, setHistoryKey] = useState(0);
  const [input, setInput] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [recordedAudioFile, setRecordedAudioFile] = useState<File | null>(null);
  const [fileWarning, setFileWarning] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  /* Shared verification (decision model verdict) for creator pages. */
  const { verifying, verifyToast, verificar } = useCreatorVerify("tool");
  /* Sandbox: tool recién creada para testing */
  const [createdToolName, setCreatedToolName] = useState<string | null>(null);
  const [sandboxOpen, setSandboxOpen] = useState(false);
  const [sandboxSchema, setSandboxSchema] = useState<Record<string, { type?: string; description?: string; default?: unknown }> | null>(null);
  const [sandboxRequired, setSandboxRequired] = useState<string[]>([]);
  const [sandboxArgs, setSandboxArgs] = useState<Record<string, string>>({});
  const [sandboxResult, setSandboxResult] = useState<string | null>(null);
  const [sandboxLoading, setSandboxLoading] = useState(false);
  const [sandboxError, setSandboxError] = useState<string | null>(null);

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

  /* ---- heartbeat (el watchdog del backend mata el server sin heartbeat) ---- */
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

  /* ---- auto-dismiss file warning after 6 seconds ---- */
  useEffect(() => {
    if (!fileWarning) return;
    const timer = setTimeout(() => setFileWarning(null), 6000);
    return () => clearTimeout(timer);
  }, [fileWarning]);

  /* ---- validación del nombre (igual que skill) ---- */
  const validarNombre = useCallback((val: string): boolean => {
    if (!val) { setNameError(null); return true; }
    if (val.includes(" ")) { setNameError("No debe contener espacios."); return false; }
    if (val !== val.toLowerCase()) { setNameError("Debe estar todo en minúscula."); return false; }
    if (!/^[a-z0-9-]+$/.test(val)) { setNameError("Solo se permiten minúsculas, números y guiones."); return false; }
    setNameError(null);
    return true;
  }, []);

  /* ---- edición de parámetros / datos ---- */
  const actualizarCampo = (
    lista: CampoDeclarado[],
    setLista: (v: CampoDeclarado[]) => void,
    index: number,
    campo: keyof CampoDeclarado,
    valor: string | boolean,
  ): void => {
    const nuevo = lista.map((c, i) => (i === index ? { ...c, [campo]: valor } : c));
    setLista(nuevo);
  };

  const agregarCampo = (lista: CampoDeclarado[], setLista: (v: CampoDeclarado[]) => void): void => {
    setLista([...lista, { name: "", type: "string", description: "", required: false }]);
  };

  const quitarCampo = (
    lista: CampoDeclarado[],
    setLista: (v: CampoDeclarado[]) => void,
    index: number,
  ): void => {
    setLista(lista.filter((_, i) => i !== index));
  };

  /* ---- envío al backend (streaming SSE /api/create/tool) ---- */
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
        const formData = new FormData();
        formData.append("descripcion", texto);
        if (nombre) formData.append("name", nombre);
        formData.append("creator_id", creatorIdRef.current);
        formData.append("parametros", JSON.stringify(parametros.filter((p) => p.name.trim())));
        formData.append("datos", JSON.stringify(datos.filter((d) => d.name.trim())));
        if (effectiveModel) formData.append("model", effectiveModel);
        if (effectiveProvider) formData.append("provider", effectiveProvider);
        archivos.forEach((f) => formData.append("files", f));

        const resp = await fetch(`${API}/create/tool`, {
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
                    for (let i = accumulatedBlocks.length - 1; i >= 0; i--) {
                      if (accumulatedBlocks[i].type === "tool" && (accumulatedBlocks[i] as any).result === undefined) {
                        accumulatedBlocks[i] = { ...accumulatedBlocks[i], result: toolResultValue } as any;
                        break;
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

                case "tool_result_final": {
                  const data = event.content || {};
                  const finalText =
                    data.status === "success"
                      ? data.message || "Tool creada exitosamente."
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
                    const toolName = data.data?.tool || null;
                    if (toolName) setCreatedToolName(toolName);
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
          // Cancelado por el usuario: conservar lo generado hasta acá (como ChatInterface).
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
      parametros,
      datos,
      createModel,
      createProvider,
      effectiveModel,
      effectiveProvider,
      createModelSelectionPending,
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

  /* ---- sandbox: cargar schema y abrir panel ---- */
  const openSandbox = useCallback(async () => {
    if (!createdToolName) return;
    setSandboxOpen(true);
    setSandboxResult(null);
    setSandboxError(null);
    setSandboxLoading(true);
    setTimeout(() => scrollToBottom("smooth"), 50);
    try {
      const res = await fetch(`${API}/agent/tools/${createdToolName}/schema`);
      const json: ApiResponse<{ properties?: Record<string, { default?: unknown }>; required?: string[] }> = await res.json();
      if (json.status === "success" && json.data) {
        setSandboxSchema(json.data?.properties || {});
        setSandboxRequired(json.data?.required || []);
        // Initialize args with defaults
        const initial: Record<string, string> = {};
        const props = (json.data?.properties || {}) as Record<string, { default?: unknown }>;
        for (const [k, v] of Object.entries(props)) {
          initial[k] = v.default != null ? String(v.default) : "";
        }
        setSandboxArgs(initial);
        setTimeout(() => scrollToBottom("smooth"), 50);
      } else {
        setSandboxError(json.message || "No se pudo cargar el schema.");
      }
    } catch (err) {
      setSandboxError(err instanceof Error ? err.message : "Error de conexión.");
    } finally {
      setSandboxLoading(false);
    }
  }, [createdToolName]);

  const runSandbox = useCallback(async () => {
    if (!createdToolName) return;
    setSandboxLoading(true);
    setSandboxResult(null);
    setSandboxError(null);
    try {
      // Parse args: try to infer types from schema
      const parsed: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(sandboxArgs)) {
        const propType = sandboxSchema?.[k]?.type ?? "string";
        const val = v.trim();
        if (val === "") continue;
        if (propType === "integer" || propType === "number") {
          parsed[k] = Number(val);
        } else if (propType === "boolean") {
          parsed[k] = val === "true";
        } else if (propType === "array" || propType === "object") {
          try { parsed[k] = JSON.parse(val); } catch { parsed[k] = val; }
        } else {
          parsed[k] = val;
        }
      }
      const res = await fetch(`${API}/agent/tools/${createdToolName}/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsed),
      });
      const json: ApiResponse = await res.json();
      if (json.status === "success") {
        setSandboxResult(JSON.stringify(json.data, null, 2));
      } else {
        setSandboxError(json.message || "Error ejecutando la tool.");
      }
    } catch (err) {
      setSandboxError(err instanceof Error ? err.message : "Error de conexión.");
    } finally {
      setSandboxLoading(false);
    }
  }, [createdToolName, sandboxArgs, sandboxSchema, sandboxRequired]);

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
      // El nombre es opcional: si lo declara, debe cumplir el formato.
      if (nameVal && !validarNombre(nameVal)) { setSetupError("Corregí el campo Nombre."); return; }
      // Validar campos: si tienen texto en name, deben tener descripción.
      for (const p of parametros) {
        if (p.name.trim() && !p.description.trim()) {
          setSetupError(`El parámetro "${p.name}" necesita una descripción.`);
          return;
        }
      }
      for (const d of datos) {
        if (d.name.trim() && !d.description.trim()) {
          setSetupError(`El dato "${d.name}" necesita una descripción.`);
          return;
        }
      }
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
      setSetupDone(true);
      enviar(desc, files);
    },
    [
      nombre,
      descripcion,
      enviar,
      validarNombre,
      parametros,
      datos,
      files,
      imageInputSupported,
      videoInputSupported,
      textOutputStatus,
      textOutputBlockMessage,
      createModelSelectionPending,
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

  /* ---- editor de campos reutilizable (colapsable, opcional) ---- */
  const renderEditor = (
    titulo: string,
    ayuda: string,
    lista: CampoDeclarado[],
    setLista: (v: CampoDeclarado[]) => void,
    abierto: boolean,
    setAbierto: (v: boolean) => void,
  ): ReactElement => (
    <div
      className="border border-app-border rounded-lg"
      onMouseDown={(e) => {
        editorDragStartRef.current = { x: e.clientX, y: e.clientY };
      }}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a, button, input, select, textarea, label, audio, video, [contenteditable]")) return;
        // A drag that ends in a click (e.g. selecting text) must not
        // toggle: only a real click without movement closes/opens.
        const start = editorDragStartRef.current;
        if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
        if (window.getSelection && window.getSelection()?.toString()) return;
        setAbierto(!abierto);
      }}
    >
      <button
        type="button"
        onClick={() => {
          if (window.getSelection && window.getSelection()?.toString()) return;
          setAbierto(!abierto);
        }}
        className="w-full flex items-center justify-between px-3 py-2 text-left"
        aria-expanded={abierto}
      >
        <div className="flex items-center gap-2">
          <Plus
            size={14}
            className={`text-app-primary transition-transform ${abierto ? "rotate-45" : ""}`}
          />
          <span className="text-sm font-medium text-app-text">{titulo}</span>
          <span className="text-xs text-app-text-secondary">(opcional)</span>
        </div>
        <span className="text-xs text-app-text-secondary">
          {lista.length > 0 ? `${lista.length} declarado${lista.length === 1 ? "" : "s"}` : "inferir por el LLM"}
        </span>
      </button>
      {abierto && (
        <div className="px-3 pb-3 space-y-2 border-t border-app-border pt-3">
          <p className="text-xs text-app-text-secondary">{ayuda}</p>
          <div className="space-y-2">
            {lista.map((campo, i) => (
              <div key={i} className="flex flex-wrap gap-2 items-start">
                <input
                  type="text"
                  value={campo.name}
                  onChange={(e) => actualizarCampo(lista, setLista, i, "name", e.target.value)}
                  placeholder="nombre"
                  className="flex-1 min-w-[120px] border border-app-border rounded-lg px-2 py-1.5 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary"
                />
                <select
                  value={campo.type}
                  onChange={(e) => actualizarCampo(lista, setLista, i, "type", e.target.value)}
                  className="border border-app-border rounded-lg px-2 py-1.5 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary"
                >
                  {TIPOS_CAMPO.map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
                <input
                  type="text"
                  value={campo.description}
                  onChange={(e) => actualizarCampo(lista, setLista, i, "description", e.target.value)}
                  placeholder="descripción"
                  className="flex-[2] min-w-[180px] border border-app-border rounded-lg px-2 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary"
                />
                <label className="flex items-center gap-1 text-xs text-app-text-secondary px-1 py-1.5 select-none">
                  <input
                    type="checkbox"
                    checked={campo.required}
                    onChange={(e) => actualizarCampo(lista, setLista, i, "required", e.target.checked)}
                    className="rounded text-app-primary focus:ring-app-primary-light"
                  />
                  req
                </label>
                <button
                  type="button"
                  onClick={() => quitarCampo(lista, setLista, i)}
                  className="p-1.5 text-app-text-secondary hover:text-red-500 hover:bg-red-50 rounded transition-colors"
                  aria-label="Quitar campo"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
          <button
            type="button"
            onClick={() => agregarCampo(lista, setLista)}
            className="inline-flex items-center gap-1 text-xs text-app-primary hover:text-app-primary-light font-medium"
          >
            <Plus size={12} />
            Agregar campo
          </button>
        </div>
      )}
    </div>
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
    setParametros([]);
    setDatos([]);
    setCreatedToolName(null);
    setSandboxOpen(false);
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
    setParametros(Array.isArray(setup.parametros) ? setup.parametros : []);
    setDatos(Array.isArray(setup.datos) ? setup.datos : []);
    setCreatedToolName(
      c.result?.status === "success" && c.result.action !== "question" ? c.result.item_name : null,
    );
    setSandboxOpen(false);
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
    setInput("");
    setChatError(null);
    setFileWarning(null);
    setSetupDone(true);
    setHistoryKey((k) => k + 1);
  }, []);

  /* ---- render ---- */
  return (
    <div className="h-screen bg-app-bg flex flex-col overflow-hidden">
      {/* ========== HEADER (95px, hardcodeado — no tocar) ========== */}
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
            <span className="brand-word">synapseForge</span> — Creador de tools
          </span>
        </div>

        <div className="sm:w-44"></div>
      </header>

      <div className="flex flex-1 min-h-0 overflow-hidden">
        <CreatorHistory
          kind="tool"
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
              Una <strong>tool externa</strong> es una función que el asistente puede invocar para hacer algo concreto: consultar una API, leer un archivo, mandar un mensaje. Acá la armás paso a paso: le decís qué hace, qué parámetros recibe del LLM y qué datos externos necesita (env vars, secrets, endpoints).
            </div>

            {setupError && (
              <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5">
                {setupError}
              </div>
            )}

            {noProviders && (
              <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-4 py-2.5">
                No hay proveedores configurados. Configur&aacute; una API key en la
                app principal (Configuraci&oacute;n &rarr; Providers) para poder crear tools.
              </div>
            )}

            <form onSubmit={handleSetupSubmit} className="space-y-4">
              <div>
                <label htmlFor="tool-name" className="block text-sm font-medium text-gray-700 mb-1">
                  Nombre <span className="text-xs text-app-text-secondary">(opcional)</span>
                </label>
                <input
                  id="tool-name"
                  type="text"
                  value={nombre}
                  onChange={(e) => {
                    setNombre(e.target.value);
                    validarNombre(e.target.value);
                  }}
                  onKeyDown={setupKeyDown}
                  className="w-full border border-app-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary"
                  placeholder="Ej: consultar-clima"
                />
                <p className="text-xs text-app-text-secondary mt-1">
                  Si lo dejás vacío, el LLM infiere un nombre. Si lo escribís, debe tener solo minúsculas, números y guiones.
                </p>
                {nameError && <p className="text-xs text-red-500 mt-1">{nameError}</p>}
              </div>

              <div>
                <label htmlFor="tool-descripcion" className="block text-sm font-medium text-gray-700 mb-1">
                  ¿Qué tiene que hacer la tool? <span className="text-red-500">*</span>
                </label>
                <textarea
                  id="tool-descripcion"
                  rows={4}
                  value={descripcion}
                  onChange={(e) => setDescripcion(e.target.value)}
                  onPaste={handlePaste}
                  className="w-full border border-app-border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-app-primary-light focus:border-app-primary resize-y"
                  placeholder="Ej: Una tool que reciba una ciudad y devuelva el clima actual usando la API de OpenWeather."
                />
              </div>

              {renderEditor(
                "Parámetros (lo que el LLM le pasa al invocarla)",
                "Cada parámetro es un dato que el modelo completa cuando llama a la tool. Describilo bien para que el LLM sepa qué mandar.",
                parametros,
                setParametros,
                parametrosAbierto,
                setParametrosAbierto,
              )}

              {renderEditor(
                "Datos externos (env vars, secrets, endpoints)",
                "Cosas que la tool lee del entorno: API keys, URLs, configuración fija. NO los valores: solo declaralos para que el agente sepa qué necesita.",
                datos,
                setDatos,
                datosAbierto,
                setDatosAbierto,
              )}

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
                            {sandboxOpen && (
                      <div className="mt-3 rounded-2xl border border-app-border bg-white p-4 sm:p-5 text-left">
                        <div className="flex items-center justify-between mb-3">
                          <h3 className="text-sm font-semibold text-app-text">
                            Sandbox — {createdToolName}
                          </h3>
                          <button
                            onClick={() => setSandboxOpen(false)}
                            className="text-app-text-secondary hover:text-app-text text-xs"
                          >
                            Cerrar
                          </button>
                        </div>

                        {sandboxLoading && (
                          <p className="text-xs text-app-text-secondary animate-pulse">Cargando...</p>
                        )}
                        {sandboxError && (
                          <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2 mb-2">
                            {sandboxError}
                          </p>
                        )}

                        {sandboxSchema && !sandboxLoading && (
                          <div className="space-y-2">
                            {Object.entries(sandboxSchema).map(([key, prop]) => (
                              <div key={key}>
                                <label className="block text-xs font-medium text-app-text mb-0.5 text-left">
                                  {key}
                                  {sandboxRequired.includes(key) ? (
                                    <span className="text-red-500 ml-0.5">*</span>
                                  ) : (
                                    <span className="text-app-text-secondary ml-1 font-normal">(opcional)</span>
                                  )}
                                  {prop.description && (
                                    <span className="text-app-text-secondary ml-1">
                                      — {prop.description}
                                    </span>
                                  )}
                                </label>
                                <input
                                  type="text"
                                  value={sandboxArgs[key] ?? ""}
                                  onChange={(e) =>
                                    setSandboxArgs((prev) => ({ ...prev, [key]: e.target.value }))
                                  }
                                  placeholder={prop.type}
                                  className="w-full text-sm rounded-lg border border-app-border px-3 py-1.5
                                             bg-app-bg text-app-text placeholder:text-app-text-secondary
                                             focus:outline-none focus:ring-1 focus:ring-app-primary/30 focus:border-app-primary"
                                />
                              </div>
                            ))}
                            <button
                              onClick={runSandbox}
                              disabled={sandboxLoading}
                              className="mt-2 w-full text-sm font-medium text-white bg-gradient-to-r from-app-primary to-app-gradient-secondary
                                         py-2 rounded-lg hover:opacity-90 transition-colors disabled:opacity-50"
                            >
                              Ejecutar
                            </button>
                          </div>
                        )}

                        {sandboxResult && (
                          <div className="mt-3 rounded-lg bg-app-bg border border-app-border p-3">
                            <p className="text-xs font-medium text-app-text mb-1">Resultado:</p>
                            <pre className="text-xs text-app-text whitespace-pre-wrap break-all overflow-auto max-h-60">
                              {sandboxResult}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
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

                  <div className="flex gap-2 mb-2">
                    <button
                      type="button"
                      onClick={openSandbox}
                      disabled={!createdToolName}
                      title={createdToolName ? `Probar ${createdToolName}` : "Todavía no hay tool creada"}
                      className="flex items-center gap-1 bg-app-bg-tertiary text-app-text text-sm font-medium px-4 py-2 rounded-lg hover:bg-app-bg-secondary transition-colors border border-app-border disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      <Play size={14} />
                      Probar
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
                        const fileTitle = `tool-${sessionTitle}`;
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

export default ToolInterface;