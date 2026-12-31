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
import { Paperclip, Download, ShieldCheck } from "lucide-react";
import { FileChip, FileWarningBanner, MessageRow } from "../components/chatBlocks";
import { CreateModelSelector } from "../components/CreateModelSelector";
import { CreatorChatComposer } from "../components/CreatorChatComposer";
import { readCreatorSessionModel } from "../utils/creatorModel";
import type { Message, ContentBlock } from "../App";
import { downloadMarkdownFile, fetchConversationMarkdown, sanitizeTitleForFile } from "../utils/conversationExport";
import { API_BASE_URL } from "../config/api";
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

/** Fonts available in the app (system stack + brand), as CSS font-family values. */
const FONT_OPTIONS: { label: string; value: string }[] = [
  { label: "Sistema (app)", value: 'system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif' },
  { label: "Raleway", value: "'Raleway', sans-serif" },
  { label: "Arial", value: "Arial, Helvetica, sans-serif" },
  { label: "Georgia", value: "Georgia, serif" },
  { label: "Times New Roman", value: '"Times New Roman", Times, serif' },
  { label: "Courier New", value: '"Courier New", Courier, monospace' },
];

const FONT_SIZE_OPTIONS: string[] = ["10pt", "11pt", "12pt", "14pt"];

/** Generate a unique ID with safe fallback when crypto is unavailable. */
function generateId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).substring(2, 11)}`;
}

export function TemplateInterface() {
  /* ---- state ---- */
  const inheritedSessionModel = readCreatorSessionModel();
  const [setupDone, setSetupDone] = useState(false);
  const [nombre, setNombre] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [header, setHeader] = useState("");
  const [footer, setFooter] = useState("");
  const [headerHeight, setHeaderHeight] = useState("");
  const [font, setFont] = useState("");
  const [fontSize, setFontSize] = useState("");
  const [colorH1, setColorH1] = useState("");
  const [colorH2, setColorH2] = useState("");
  const [colorH3, setColorH3] = useState("");
  const [colorTexto, setColorTexto] = useState("");
  const [colorResaltado, setColorResaltado] = useState("");
  const [fileType, setFileType] = useState("documento");
  const [secciones, setSecciones] = useState<Array<{ tipo: string; titulo: string; descripcion: string }>>([]);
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
  const { verifying, verifyToast, verificar } = useCreatorVerify("template");

  /* ---- refs ---- */
  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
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
    // Scroll de usuario (rueda): manda aunque haya un scroll programático en curso.
    if (userInteractionRef.current) {
      // Subiendo con la rueda: el autoscroll queda apagado aunque sea mínimo.
      // Bajando: se reactiva recién al llegar al umbral del fondo.
      setAutoScrollEnabled(wheelUpRef.current ? false : nearBottom);
      return;
    }
    // Scroll programático: no toca autoScroll; se marca como terminado
    // recién cuando llega al fondo o al objetivo pedido.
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

  /* ---- heartbeat (el watchdog del backend mata el server sin heartbeat) ---- */
  useEffect(() => {
    const interval = setInterval(() => {
      fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    }, 10000);
    fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    return () => clearInterval(interval);
  }, []);

  /* ---- file validation ---- */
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

  /* ---- validación del nombre (exacto skill.html) ---- */
  const validarNombre = useCallback((val: string): boolean => {
    if (!val) { setNameError(null); return true; }
    if (val.includes(" ")) { setNameError("No debe contener espacios."); return false; }
    if (val !== val.toLowerCase()) { setNameError("Debe estar todo en minúscula."); return false; }
    if (!/^[a-z0-9-]+$/.test(val)) { setNameError("Solo se permiten minúsculas, números y guiones."); return false; }
    setNameError(null);
    return true;
  }, []);

  /* ---- envío al backend (streaming SSE /api/create/template) ---- */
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

      /** Helper: agrega/actualiza el último bloque reasoning con el contenido acumulado */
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
        if (header.trim()) formData.append("header", header.trim());
        if (footer.trim()) formData.append("footer", footer.trim());
        if (headerHeight.trim()) formData.append("header_height", headerHeight.trim());
if (font) formData.append("font", font);
if (fontSize) formData.append("font_size", fontSize);
        if (colorH1.trim()) formData.append("title_color_h1", colorH1.trim());
        if (colorH2.trim()) formData.append("title_color_h2", colorH2.trim());
        if (colorH3.trim()) formData.append("title_color_h3", colorH3.trim());
        if (colorTexto.trim()) formData.append("text_color", colorTexto.trim());
        if (colorResaltado.trim()) formData.append("highlight_color", colorResaltado.trim());
        formData.append("file_type", fileType);
        const seccionesValidas = secciones.filter((s) => s.titulo.trim() || s.descripcion.trim());
        if (seccionesValidas.length > 0) formData.append("sections", JSON.stringify(seccionesValidas));
        formData.append("creator_id", creatorIdRef.current);
        if (effectiveModel) formData.append("model", effectiveModel);
        if (effectiveProvider) formData.append("provider", effectiveProvider);
        archivos.forEach((f) => formData.append("files", f));

        const resp = await fetch(`${API}/create/template`, {
          method: "POST",
          body: formData,
          signal: abort.signal,
        });
        if (!resp.ok) {
          let detail = "HTTP " + resp.status;
          try {
            const body = await resp.json();
            if (body && typeof body.message === "string" && body.message) detail = body.message;
          } catch { /* keep generic detail */ }
          throw new Error(detail);
        }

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
                  // Normalizar \n en los chunks de reasoning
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
                  // Un nuevo step: el razonamiento siguiente empieza de cero (no acumulado).
                  accumulatedReasoning = "";
                  // flushSync: fuerza el render del bloque con spinner ANTES de que
                  // llegue el resultado (los tools locales son rápidos y React los batch-ea)
                  flushSync(() => {
                    setMessages((prev) =>
                      prev.map((m) => {
                        if (m.id !== assistantId) return m;
                        const tc = Array.isArray(m.toolCalls) ? m.toolCalls : [];
                        return { ...m, blocks: [...accumulatedBlocks], toolCalls: [...tc, validated] };
                      }),
                    );
                  });
                  // Brief delay para que el spinner de la tool sea visible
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

                case "template_result_final": {
                  const data = event.content || {};
                  let finalText = "";
                  if (data.status === "success") {
                    const alreadyExists = !!(data.data && data.data.exist === "Sí" && data.data.template);
                    finalText = data.message || "";
                    if (alreadyExists) {
                      finalText = "Ya existe el template \u00ab" + data.data.template + "\u00bb. " + (data.data.explicacion || data.message);
                    }
                  } else {
                    finalText = "Error: " + (data.message || "Error desconocido");
                  }
                  if (finalText) {
                    accumulatedContent += (accumulatedContent ? "\n\n" : "") + finalText;
                    accumulatedBlocks.push({ type: "text", content: finalText });
                  }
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

        // Stream terminado: finalizar el mensaje del asistente (el texto ya se mostró).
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
      header,
      footer,
      headerHeight,
      font,
      fontSize,
      colorH1,
      colorH2,
      colorH3,
      colorTexto,
      colorResaltado,
      fileType,
      secciones,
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
      if (!nameVal) { setSetupError("El nombre es obligatorio."); return; }
      if (!validarNombre(nameVal)) { setSetupError("Corregí el campo Nombre."); return; }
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
        e.preventDefault();
        const form = (e.target as HTMLElement).closest("form");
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
    setHeader("");
    setFooter("");
    setHeaderHeight("");
    setFont("");
    setFontSize("");
    setColorH1("");
    setColorH2("");
    setColorH3("");
    setColorTexto("");
    setColorResaltado("");
    setFileType("documento");
    setSecciones([]);
    setInput("");
    setChatError(null);
    setFiles([]);
    setRecordedAudioFile(null);
    setFileWarning(null);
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
    const setup = (c.setup ?? {}) as Record<string, any>;
    creatorIdRef.current = c.creator_id;
    setNombre(typeof setup.name === "string" ? setup.name : "");
    setDescripcion(typeof setup.descripcion === "string" ? setup.descripcion : "");
    setHeader(typeof setup.header === "string" ? setup.header : "");
    setFooter(typeof setup.footer === "string" ? setup.footer : "");
    setHeaderHeight(typeof setup.header_height === "string" ? setup.header_height : "");
    setFont(typeof setup.font === "string" ? setup.font : "");
    setFontSize(typeof setup.font_size === "string" ? setup.font_size : "");
    setColorH1(typeof setup.title_color_h1 === "string" ? setup.title_color_h1 : "");
    setColorH2(typeof setup.title_color_h2 === "string" ? setup.title_color_h2 : "");
    setColorH3(typeof setup.title_color_h3 === "string" ? setup.title_color_h3 : "");
    setColorTexto(typeof setup.text_color === "string" ? setup.text_color : "");
    setColorResaltado(typeof setup.highlight_color === "string" ? setup.highlight_color : "");
    setFileType(typeof setup.file_type === "string" && setup.file_type ? setup.file_type : "documento");
    setSecciones(Array.isArray(setup.sections) ? setup.sections : []);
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
    setSetupDone(true);
    setHistoryKey((k) => k + 1);
  }, []);

  /* ---- render ---- */
  return (
    <div className="h-screen bg-app-bg flex flex-col overflow-hidden">
      {/* ========== HEADER skill (95px, hardcodeado — no tocar) ========== */}
      <header
        className="flex items-center shrink-0 bg-white px-4 border-b border-gray-200"
        style={{ height: "95px" }}
      >
        {/* Left: empty to balance center */}
        <div className="sm:w-44"></div>

        {/* Center: logo + title */}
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
            <span className="brand-word">synapseForge</span> — Creador de templates
          </span>
        </div>

        {/* Right: empty to balance center */}
        <div className="sm:w-44"></div>
      </header>

      <div className="flex flex-1 min-h-0 overflow-hidden">
        <CreatorHistory
          kind="template"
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
          <div className="flex-1 overflow-y-auto p-6 bg-app-bg">
            <div className="w-full max-w-lg mx-auto bg-white rounded-xl border border-app-border shadow-sm p-6 space-y-5">
            <div className="text-sm text-gray-600">
              Un <strong>template</strong> es un YAML reutilizable que define el estilo de un documento de empresa (factura, informe, propuesta): fuente, tamaños, colores, logo, header, footer y secciones. Podés subir un yaml, un docx o imágenes de base, o describir las secciones y lo armamos iterando.
            </div>

            {setupError && (
              <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5">
                {setupError}
              </div>
            )}

            {noProviders && (
              <div className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-4 py-2.5">
                No hay proveedores configurados. Configur&aacute; una API key en la
                app principal (Configuraci&oacute;n &rarr; Providers) para poder crear templates.
              </div>
            )}

            <form onSubmit={handleSetupSubmit} className="space-y-4">
              <div>
                <label htmlFor="name" className="block text-sm font-medium text-gray-700 mb-1">
                  Nombre <span className="text-red-500">*</span>
                </label>
                <input
                  id="name"
                  type="text"
                  value={nombre}
                  onChange={(e) => {
                    setNombre(e.target.value);
                    validarNombre(e.target.value);
                  }}
                  onKeyDown={setupKeyDown}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: analisis-competencia"
                />
                <p className="text-xs text-gray-400 mt-1">
                  Solo min&uacute;sculas, n&uacute;meros y guiones. Sin espacios ni may&uacute;sculas.
                </p>
                {nameError && <p className="text-xs text-red-500 mt-1">{nameError}</p>}
              </div>
              <div>
                <label htmlFor="descripcion" className="block text-sm font-medium text-gray-700 mb-1">
                  Describ&iacute; qu&eacute; necesit&aacute;s <span className="text-red-500">*</span>
                </label>
                <textarea
                  id="descripcion"
                  rows={4}
                  value={descripcion}
                  onChange={(e) => setDescripcion(e.target.value)}
                  onPaste={handlePaste}
                  onKeyDown={setupKeyDown}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent resize-y"
                  placeholder="Ej: Template de factura con logo, header de 15mm, secciones de cliente/items/total y footer con datos de la empresa."
                />
              </div>
              <div>
                <label htmlFor="fileType" className="block text-sm font-medium text-gray-700 mb-1">
                  Tipo de archivo
                </label>
                <select
                  id="fileType"
                  value={fileType}
                  onChange={(e) => setFileType(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                >
                  <option value="documento">Documento (PDF/DOCX)</option>
                  <option value="excel">Excel (XLSX)</option>
                  <option value="pptx">Presentación (PPTX)</option>
                </select>
              </div>
              <div>
                <label htmlFor="header" className="block text-sm font-medium text-gray-700 mb-1">
                  Header <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="header"
                  type="text"
                  value={header}
                  onChange={(e) => setHeader(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Texto o HTML del header en cada página"
                />
              </div>
              <div>
                <label htmlFor="footer" className="block text-sm font-medium text-gray-700 mb-1">
                  Footer <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="footer"
                  type="text"
                  value={footer}
                  onChange={(e) => setFooter(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Texto o HTML del footer en cada página"
                />
              </div>
              <div>
                <label htmlFor="headerHeight" className="block text-sm font-medium text-gray-700 mb-1">
                  Alto header (mm) <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="headerHeight"
                  type="text"
                  value={headerHeight}
                  onChange={(e) => setHeaderHeight(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="15"
                />
              </div>
              <div>
                <label htmlFor="font" className="block text-sm font-medium text-gray-700 mb-1">
                  Fuente <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <select
                  id="font"
                  value={font}
                  onChange={(e) => setFont(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                >
                  <option value="">Sin definir (se pregunta al crear)</option>
                  {FONT_OPTIONS.map((f) => (
                    <option key={f.value} value={f.value}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="fontSize" className="block text-sm font-medium text-gray-700 mb-1">
                  Tamaño de fuente <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <select
                  id="fontSize"
                  value={fontSize}
                  onChange={(e) => setFontSize(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                >
                  <option value="">Sin definir</option>
                  {FONT_SIZE_OPTIONS.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="colorH1" className="block text-sm font-medium text-gray-700 mb-1">
                  Color del título h1 <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="colorH1"
                  type="text"
                  value={colorH1}
                  onChange={(e) => setColorH1(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: #1a2b3c"
                />
              </div>
              <div>
                <label htmlFor="colorH2" className="block text-sm font-medium text-gray-700 mb-1">
                  Color de subtítulos h2 <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="colorH2"
                  type="text"
                  value={colorH2}
                  onChange={(e) => setColorH2(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: #1a2b3c"
                />
              </div>
              <div>
                <label htmlFor="colorH3" className="block text-sm font-medium text-gray-700 mb-1">
                  Color de subtítulos h3 <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="colorH3"
                  type="text"
                  value={colorH3}
                  onChange={(e) => setColorH3(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: #1a2b3c"
                />
              </div>
              <div>
                <label htmlFor="colorTexto" className="block text-sm font-medium text-gray-700 mb-1">
                  Color del texto <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="colorTexto"
                  type="text"
                  value={colorTexto}
                  onChange={(e) => setColorTexto(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: #333333"
                />
              </div>
              <div>
                <label htmlFor="colorResaltado" className="block text-sm font-medium text-gray-700 mb-1">
                  Color de resaltado <span className="text-xs text-gray-500">(opcional)</span>
                </label>
                <input
                  id="colorResaltado"
                  type="text"
                  value={colorResaltado}
                  onChange={(e) => setColorResaltado(e.target.value)}
                  className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  placeholder="Ej: #b91c1c"
                />
              </div>
              <p className="text-xs text-gray-400">
                El logo va dentro del header (pegalo como HTML o adjuntá una imagen, que se embebe en base64).
              </p>
              <div>
                <span className="block text-sm font-medium text-gray-700 mb-1">
                  Secciones <span className="text-xs text-gray-500">(opcional)</span>
                </span>
                <div className="space-y-2">
                  {secciones.map((s, i) => (
                    <div key={i} className="border border-gray-200 rounded-lg p-2 space-y-2">
                      <div className="flex gap-2">
                        <select
                          value={s.tipo}
                          onChange={(e) => setSecciones((prev) => prev.map((x, j) => (j === i ? { ...x, tipo: e.target.value } : x)))}
                          className="border border-gray-300 rounded-lg px-2 py-2 text-sm bg-white"
                          aria-label={`Tipo de sección ${i + 1}`}
                        >
                          <option value="h1">h1</option>
                          <option value="h2">h2</option>
                          <option value="h3">h3</option>
                          <option value="p">p</option>
                        </select>
                        <input
                          type="text"
                          value={s.titulo}
                          onChange={(e) => setSecciones((prev) => prev.map((x, j) => (j === i ? { ...x, titulo: e.target.value } : x)))}
                          className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                          placeholder="Título de la sección"
                        />
                        <button
                          type="button"
                          onClick={() => setSecciones((prev) => prev.filter((_, j) => j !== i))}
                          className="text-xs text-red-600 border border-gray-300 rounded-lg px-2 py-2 bg-white"
                        >
                          Quitar
                        </button>
                      </div>
                      <textarea
                        rows={2}
                        value={s.descripcion}
                        onChange={(e) => setSecciones((prev) => prev.map((x, j) => (j === i ? { ...x, descripcion: e.target.value } : x)))}
                        className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent resize-y"
                        placeholder="Descripción / contenido de la sección"
                      />
                    </div>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => setSecciones((prev) => [...prev, { tipo: "h2", titulo: "", descripcion: "" }])}
                  className="mt-2 inline-flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-500 font-medium border border-gray-300 rounded-lg px-3 py-2 bg-white"
                >
                  Agregar sección
                </button>
              </div>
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
                  Archivos adjuntos <span className="text-xs text-gray-500">(opcional)</span>
                </span>
                {mediaSupportError && (
                  <p className="text-xs text-gray-500 mb-2">{mediaSupportError}</p>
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
                  ref={fileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={handleFilesSelected}
                />
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  title="Adjuntar archivos"
                  className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-500 font-medium border border-gray-300 rounded-lg px-3 py-2 bg-white"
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
                className="w-full bg-gradient-to-r from-[#4f46e5] to-[#8b5cf6] text-white text-sm font-medium px-5 py-2.5 rounded-lg transition-colors hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Comenzar
              </button>
            </form>
          </div>
        </div>
      ) : (
        /* ========== CHAT ========== */
        <div className="flex-1 flex flex-col min-h-0">
          {/* ========== MESSAGES AREA ========== */}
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

          {/* ========== INPUT AREA ========== */}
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
                <FileWarningBanner
                  message={fileWarning}
                  onDismiss={() => setFileWarning(null)}
                />
              )}

              {files.length > 0 && (
                <div className="flex flex-wrap gap-2 mb-3">
                  {files.map((f, i) => (
                    <FileChip key={`${f.name}-${i}`} file={f} onRemove={() => removeFile(i)} />
                  ))}
                </div>
              )}

              {mediaSupportError && (
                <p className="text-xs text-gray-400 mb-2">{mediaSupportError}</p>
              )}

              {/* Hidden file input */}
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
                      const fileTitle = `template-${sessionTitle}`;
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

export default TemplateInterface;
