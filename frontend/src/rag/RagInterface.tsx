import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Database, Plus, Trash2, Upload, Link2, FolderOpen, FileText, Globe } from "lucide-react";
import { configService } from "../services/configService";
import { API_BASE_URL } from "../config/api";
import { Collapsible } from "../components/ui/collapsible";
import { Button } from "../components/ui/button";
import { TypingIndicator } from "../components/chatBlocks";

const API = API_BASE_URL + "/api";

const ALLOWED_EXTENSIONS = /\.(pdf|txt|md|docx|doc|csv|xlsx|xls|json|xml|yaml|yml|py|png|jpg|jpeg|webp|gif|bmp|mp3|wav|ogg|flac|m4a|mp4|mov)$/i;
const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024;
const MAX_VIDEO_FILE_SIZE_BYTES = 100 * 1024 * 1024;

/** Colección tal como la devuelve el backend. */
interface Collection {
  name: string;
  metadata?: Record<string, any> | null;
  count?: number;
}

/** Fuente de una colección: un archivo, una página web u otro origen. */
interface Source {
  kind: "file" | "url" | "other";
  name: string;
  chunks: number;
}

/** Resultado de procesar un archivo o URL. */
interface ProcessedItem {
  filename?: string;
  url?: string;
  chunks?: number;
  error?: string;
}

/** Progreso de subida por tandas (eventos SSE del backend). */
interface UploadProgress {
  filename: string;
  batch: number;
  total: number;
}

/** Valores por defecto de chunking (en caracteres). */
const DEFAULT_CHUNK_SIZE = 4000;
const DEFAULT_OVERLAP = 400;
const MIN_CHUNK_SIZE = 4000;
const MIN_OVERLAP = 400;
/** Un chunk real mide como máximo tamaño + 2 × overlap (ventana del modelo). */
const MAX_CHUNK_TOTAL_CHARS = 25000;

export function RagInterface() {
  /* ---- state ---- */
  const [collections, setCollections] = useState<Collection[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Crear colección
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  // Colección seleccionada
  const [selected, setSelected] = useState<string | null>(null);

  // Editar nombre/descripción de la colección seleccionada
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editing, setEditing] = useState(false);

  // Fuentes de la colección seleccionada
  const [sources, setSources] = useState<Source[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(false);
  const [sourcesError, setSourcesError] = useState<string | null>(null);

  // Archivos
  const [files, setFiles] = useState<File[]>([]);
  const [fileWarning, setFileWarning] = useState<string | null>(null);

  // URL
  const [url, setUrl] = useState("");

  // Procesamiento
  const [processing, setProcessing] = useState(false);
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [resultType, setResultType] = useState<"success" | "error" | null>(null);
  const [uploadProgress, setUploadProgress] = useState<UploadProgress | null>(null);
  const [uploadId, setUploadId] = useState<string | null>(null);
  // Subida en curso (true desde el click hasta que termina el stream,
  // incluso antes del primer evento: permite cancelar en todo momento).
  const [uploading, setUploading] = useState(false);
  // Controla el fetch de subida para abortarlo al cancelar: el backend
  // puede estar trabado en extracción y el botón debe responder ya mismo.
  const uploadAbortRef = useRef<AbortController | null>(null);
  // Guardia contra doble Subir: dos clicks antes del re-render disparan
  // dos corridas que comparten el estado y solo una puede cancelarse.
  const uploadBusyRef = useRef(false);
  // Cronómetro de la subida (segundos, HH:MM:SS). Corre mientras el botón
  // no es "Subir archivos" y se congela al terminar.
  const [uploadElapsed, setUploadElapsed] = useState(0);
  const uploadTimerRef = useRef<number | null>(null);
  const uploadStartRef = useRef(0);
  // Segundos finales de la última subida exitosa (null: sin resumen).
  const [lastUploadSecs, setLastUploadSecs] = useState<number | null>(null);

  /** Formatea segundos como HH:MM:SS. */
  const formatElapsed = (totalSecs: number): string => {
    const s = Math.max(0, Math.floor(totalSecs));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    const pad = (n: number): string => String(n).padStart(2, "0");
    return `${pad(h)}:${pad(m)}:${pad(sec)}`;
  };

  /* Limpia el intervalo del cronómetro si se desmonta a mitad de subida. */
  useEffect(() => () => {
    if (uploadTimerRef.current !== null) {
      window.clearInterval(uploadTimerRef.current);
      uploadTimerRef.current = null;
    }
  }, []);

  // Configuración de chunking (aplica a archivos y URLs).
  // Los borradores solo toman efecto al presionar "Aplicar".
  const [chunkDraft, setChunkDraft] = useState(String(DEFAULT_CHUNK_SIZE));
  const [overlapDraft, setOverlapDraft] = useState(String(DEFAULT_OVERLAP));
  const [appliedChunk, setAppliedChunk] = useState(DEFAULT_CHUNK_SIZE);
  const [appliedOverlap, setAppliedOverlap] = useState(DEFAULT_OVERLAP);

  const handleApplyChunking = useCallback(() => {
    const size = Number(chunkDraft);
    const ov = Number(overlapDraft);
    if (!Number.isInteger(size) || size < MIN_CHUNK_SIZE) {
      setResultType("error");
      setResultMsg("El tamaño de chunk debe ser un entero mayor o igual a 4000.");
      return;
    }
    if (!Number.isInteger(ov) || ov < MIN_OVERLAP) {
      setResultType("error");
      setResultMsg("El overlap debe ser un entero mayor o igual a 400.");
      return;
    }
    if (size + 2 * ov > MAX_CHUNK_TOTAL_CHARS) {
      setResultType("error");
      setResultMsg(
        "El chunk total (tamaño + 2 × overlap) no puede superar 25.000 caracteres (ventana del modelo de embeddings)."
      );
      return;
    }
    setAppliedChunk(size);
    setAppliedOverlap(ov);
    setResultType(null);
    setResultMsg(null);
  }, [chunkDraft, overlapDraft]);

  /* Borrador válido, dentro del límite y distinto de lo aplicado. */
  const draftSize = Number(chunkDraft);
  const draftOverlap = Number(overlapDraft);
  const draftValid =
    Number.isInteger(draftSize) &&
    draftSize >= MIN_CHUNK_SIZE &&
    Number.isInteger(draftOverlap) &&
    draftOverlap >= MIN_OVERLAP;
  const draftOverLimit =
    draftValid && draftSize + 2 * draftOverlap > MAX_CHUNK_TOTAL_CHARS;
  const chunkingDirty =
    draftValid &&
    !draftOverLimit &&
    (draftSize !== appliedChunk || draftOverlap !== appliedOverlap);

  /* ---- bloqueo: la fuente de conocimiento necesita la clave de Google Gemini ---- */
  const [ragBlocked, setRagBlocked] = useState<boolean | null>(null);
  useEffect(() => {
    let cancelled = false;
    configService
      .getProviderKeys()
      .then((data) => {
        if (cancelled) return;
        const google = (data.keys || []).find((k) => k.provider === "google");
        setRagBlocked(!(google && google.configured));
      })
      .catch(() => {
        if (!cancelled) setRagBlocked(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /* ---- heartbeat (el watchdog del backend mata el server sin heartbeat) ---- */
  useEffect(() => {
    const interval = setInterval(() => {
      fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    }, 10000);
    fetch(`${API}/heartbeat`, { method: "POST", keepalive: true }).catch(() => {});
    return () => clearInterval(interval);
  }, []);

  /* ---- cargar colecciones ---- */
  const loadCollections = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const resp = await fetch(`${API}/rag/collections`);
      const data = await resp.json();
      if (data.status === "success") {
        setCollections(data.data?.collections || []);
      } else if (!silent) {
        setError(data.message || "Error al listar colecciones.");
      }
    } catch (e) {
      if (!silent) {
        setError("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadCollections();
  }, [loadCollections]);

  /* ---- fuentes de la colección seleccionada ----
     Carga inicial al cambiar de colección (con spinner). Las
     actualizaciones posteriores (mutaciones y vivo durante la subida)
     usan fetchSources + setSources directo, sin spinner. */
  const fetchSources = useCallback(async (name: string): Promise<Source[] | null> => {
    try {
      const resp = await fetch(`${API}/rag/collections/${encodeURIComponent(name)}/sources`);
      const data = await resp.json();
      if (data.status === "success") {
        return (data.data?.sources || []) as Source[];
      }
      return null;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    if (!selected) {
      setSources([]);
      setSourcesError(null);
      return;
    }
    let cancelled = false;
    setSourcesLoading(true);
    fetchSources(selected)
      .then((result) => {
        if (cancelled) return;
        if (result !== null) {
          setSources(result);
          setSourcesError(null);
        } else {
          setSources([]);
          setSourcesError("Error al listar las fuentes.");
        }
      })
      .finally(() => {
        if (!cancelled) setSourcesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected, fetchSources]);

  // Generación de la subida en curso: invalida refrescos vivos tardíos
  // para que no pisen el estado final (done/cancel/error).
  const uploadRunRef = useRef(0);
  // Espejo de la colección visible: evita que el vivo de una subida
  // escriba Fuentes de otra colección si el usuario cambia en el medio.
  const selectedRef = useRef<string | null>(selected);
  selectedRef.current = selected;

  /* Recarga Fuentes sin spinner (null = error: se conserva lo previo).
     Solo aplica si la corrida sigue vigente y la colección sigue
     siendo la visible. */
  const reloadSources = useCallback(async (name: string, run?: number) => {
    if (selectedRef.current !== name) return;
    if (run !== undefined && uploadRunRef.current !== run) return;
    const srcs = await fetchSources(name);
    if (selectedRef.current !== name) return;
    if (run !== undefined && uploadRunRef.current !== run) return;
    if (srcs === null) return;
    setSources(srcs);
    setSourcesError(null);
  }, [fetchSources]);

  /* Refresco silencioso (sin spinners) del sidebar y Fuentes durante
     la subida. Cada setState se aplica solo si la corrida sigue vigente
     y la colección sigue visible: un GET tardío nunca pisa el estado
     final ni la vista de otra colección. */
  const refreshLiveCounts = useCallback(async (name: string, run: number) => {
    if (uploadRunRef.current !== run) return;
    try {
      const resp = await fetch(`${API}/rag/collections`);
      const data = await resp.json();
      if (uploadRunRef.current !== run) return;
      if (data.status === "success") {
        setCollections(data.data?.collections || []);
      }
    } catch {
      // Vivo: si falla, se reintenta en la próxima tanda.
    }
    if (uploadRunRef.current !== run) return;
    await reloadSources(name, run);
  }, [reloadSources]);

  /* ---- eliminar una fuente ---- */
  const handleDeleteSource = useCallback(
    async (source: Source) => {
      if (!selected) return;
      const label = source.kind === "other" ? "las fuentes sin origen" : `"${source.name}"`;
      if (!window.confirm(`¿Eliminar ${label} (${source.chunks} chunks) de "${selected}"?`)) return;
      try {
        const query = new URLSearchParams({ kind: source.kind, source: source.name });
        const resp = await fetch(
          `${API}/rag/collections/${encodeURIComponent(selected)}/sources?${query.toString()}`,
          { method: "DELETE" },
        );
        const data = await resp.json();
        if (data.status === "success") {
          setResultType("success");
          setResultMsg(data.message || "Fuente eliminada.");
          await loadCollections();
          await reloadSources(selected);
        } else {
          setResultType("error");
          setResultMsg(data.message || "Error al eliminar la fuente.");
        }
      } catch (e) {
        setResultType("error");
        setResultMsg("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
      }
    },
    [selected, loadCollections, reloadSources],
  );

  /* ---- crear colección ---- */
  const handleCreate = useCallback(
    async (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      if (ragBlocked) return;
      setCreateError(null);
      const name = newName.trim();
      if (!name) {
        setCreateError("El nombre de la colección es obligatorio.");
        return;
      }
      setCreating(true);
      try {
        const resp = await fetch(`${API}/rag/collections`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, description: newDescription.trim() || null }),
        });
        const data = await resp.json();
        if (data.status === "success") {
          setNewName("");
          setNewDescription("");
          await loadCollections();
          setSelected(name);
        } else {
          setCreateError(data.message || "Error al crear la colección.");
        }
      } catch (e) {
        setCreateError("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
      } finally {
        setCreating(false);
      }
    },
    [newName, newDescription, loadCollections, ragBlocked],
  );

  /* ---- editar nombre/descripción de la colección seleccionada ---- */
  const selectedMeta = collections.find((c) => c.name === selected) || null;
  const selectedDescription =
    typeof selectedMeta?.metadata?.description === "string" ? selectedMeta.metadata.description : "";
  // El botón solo se habilita si hay cambios respecto a lo guardado.
  const editChanged =
    editName.trim() !== (selected || "") || editDescription !== selectedDescription;
  const handleEditCollection = useCallback(async () => {
    if (ragBlocked) return;
    if (!selected) return;
    const name = editName.trim();
    if (!name) {
      setResultType("error");
      setResultMsg("El nombre de la colección es obligatorio.");
      return;
    }
    setEditing(true);
    try {
      const resp = await fetch(`${API}/rag/collections/${encodeURIComponent(selected)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ new_name: name, description: editDescription }),
      });
      const data: { status?: string; message?: string; data?: { name?: string } } = await resp.json();
      if (data.status === "success") {
        setResultType("success");
        setResultMsg(data.message || "Colección actualizada.");
        await loadCollections();
        setSelected(data.data?.name || name);
      } else {
        setResultType("error");
        setResultMsg(data.message || "Error al actualizar la colección.");
      }
    } catch (e) {
      setResultType("error");
      setResultMsg("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
    } finally {
      setEditing(false);
    }
  }, [selected, editName, editDescription, loadCollections, ragBlocked]);

  /* Sincronizar el formulario de edición al cambiar de colección. */
  useEffect(() => {
    setEditName(selected || "");
    const meta = collections.find((c) => c.name === selected)?.metadata;
    setEditDescription(typeof meta?.description === "string" ? meta.description : "");
  }, [selected, collections]);

  /* ---- eliminar colección ---- */
  const handleDelete = useCallback(
    async (name: string) => {
      if (!window.confirm(`¿Eliminar la colección "${name}" y todos sus datos?`)) return;
      try {
        const resp = await fetch(`${API}/rag/collections/${encodeURIComponent(name)}`, {
          method: "DELETE",
        });
        const data = await resp.json();
        if (data.status === "success") {
          if (selected === name) setSelected(null);
          await loadCollections();
        } else {
          setError(data.message || "Error al eliminar la colección.");
        }
      } catch (e) {
        setError("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
      }
    },
    [selected, loadCollections],
  );

  /* ---- selección de archivos ---- */
  const addFiles = useCallback((incoming: File[]) => {
    const valid: File[] = [];
    let warning: string | null = null;
    for (const f of incoming) {
      if (!ALLOWED_EXTENSIONS.test(f.name)) {
        warning = `Tipo de archivo no soportado: ${f.name}. Permitidos: PDF, TXT, MD, DOCX, DOC, CSV, XLSX, XLS, JSON, XML, YAML, PY, imágenes, audio y video.`;
        continue;
      }
      const maxFileSize = /\.(mp4|mov)$/i.test(f.name)
        ? MAX_VIDEO_FILE_SIZE_BYTES
        : MAX_FILE_SIZE_BYTES;
      if (f.size > maxFileSize) {
        warning = `Archivo demasiado grande: ${f.name} (máx ${maxFileSize / (1024 * 1024)} MB).`;
        continue;
      }
      valid.push(f);
    }
    if (warning) setFileWarning(warning);
    setFiles((prev) => [...prev, ...valid]);
  }, []);

  const handleFilesSelected = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      addFiles(Array.from(e.target.files || []));
      e.target.value = "";
    },
    [addFiles],
  );

  const removeFile = useCallback((index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  /* ---- auto-dismiss warning ---- */
  useEffect(() => {
    if (!fileWarning) return;
    const timer = setTimeout(() => setFileWarning(null), 6000);
    return () => clearTimeout(timer);
  }, [fileWarning]);

  /* ---- subir archivos (SSE: un evento por tanda) ---- */
  const handleUploadFiles = useCallback(async () => {
    if (ragBlocked) return;
    if (!selected || files.length === 0) return;
    // Segunda corrida superpuesta: se ignora (el botón se deshabilita,
    // pero un doble click llega antes del re-render).
    if (uploadBusyRef.current) return;
    uploadBusyRef.current = true;
    uploadRunRef.current += 1;
    const run = uploadRunRef.current;
    // Reinicia cronómetro y resumen anterior.
    setLastUploadSecs(null);
    setUploadElapsed(0);
    uploadStartRef.current = Date.now();
    if (uploadTimerRef.current !== null) {
      window.clearInterval(uploadTimerRef.current);
    }
    uploadTimerRef.current = window.setInterval(() => {
      setUploadElapsed(Math.floor((Date.now() - uploadStartRef.current) / 1000));
    }, 1000);
    setProcessing(true);
    setResultMsg(null);
    setResultType(null);
    setUploadProgress(null);
    // El frontend genera el upload_id y lo manda en el request: el cancel
    // funciona desde el segundo cero, antes del primer evento SSE.
    const newUploadId = crypto.randomUUID();
    setUploadId(newUploadId);
    setUploading(true);
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    // Fuera del try para que el catch sepa si ya hubo evento final.
    let terminal = false;
    try {
      const form = new FormData();
      files.forEach((f) => form.append("files", f));
      form.append("chunk_size", String(appliedChunk));
      form.append("overlap", String(appliedOverlap));
      form.append("upload_id", newUploadId);
      const resp = await fetch(`${API}/rag/collections/${encodeURIComponent(selected)}/files`, {
        method: "POST",
        body: form,
        signal: controller.signal,
      });
      if (!resp.ok || !resp.body) {
        const text = await resp.text().catch(() => "");
        setResultType("error");
        setResultMsg(text || "Error al subir archivos.");
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finished = false;
      try {
        while (!finished) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const parts = buffer.split("\n\n");
          buffer = parts.pop() || "";
          for (const part of parts) {
            for (const line of part.split("\n")) {
              if (!line.startsWith("data: ")) continue;
              const data = line.slice(6);
              if (data === "[DONE]") {
                finished = true;
                break;
              }
              let evt: Record<string, unknown>;
              try {
                evt = JSON.parse(data) as Record<string, unknown>;
              } catch {
                continue;
              }
              if (evt.type === "file" || evt.type === "progress") {
                if (evt.type === "file" && evt.upload_id) {
                  setUploadId(String(evt.upload_id));
                }
                setUploadProgress({
                  filename: String(evt.filename || ""),
                  batch: Number(evt.batch || 0),
                  total: Number(evt.type === "file" ? evt.batches || 0 : evt.total || 0),
                });
                if (evt.type === "progress") {
                  // Vivo: sidebar y Fuentes con lo ya guardado en Chroma.
                  await refreshLiveCounts(selected, run);
                }
              } else if (evt.type === "cancelled") {
                terminal = true;
                uploadRunRef.current += 1;
                setResultType("success");
                const deleted = Number(evt.deleted || 0);
                setResultMsg(
                  deleted > 0
                    ? `Subida cancelada. Se descartaron ${deleted} fragmento(s) parcial(es) de esta subida.`
                    : "Subida cancelada. No se guardó contenido.",
                );
                setUploadProgress(null);
                setUploadId(null);
                await loadCollections();
                await reloadSources(selected);
              } else if (evt.type === "done") {
                terminal = true;
                uploadRunRef.current += 1;
                const processed = (evt.processed as ProcessedItem[]) || [];
                const errors = (evt.errors as ProcessedItem[]) || [];
                const okCount = processed.length;
                const errCount = errors.length;
                setResultType(errCount > 0 ? "error" : "success");
                setResultMsg(
                  errCount > 0
                    ? `${okCount} archivo(s) procesado(s), ${errCount} con error.`
                    : `${okCount} archivo(s) procesado(s) en "${selected}".`,
                );
                setFiles([]);
                setUploadProgress(null);
                setUploadId(null);
                setLastUploadSecs(Math.floor((Date.now() - uploadStartRef.current) / 1000));
                await loadCollections();
                await reloadSources(selected);
              } else if (evt.type === "error") {
                terminal = true;
                uploadRunRef.current += 1;
                setResultType("error");
                setResultMsg(String(evt.message || "Error al subir archivos."));
                setUploadProgress(null);
                setUploadId(null);
              }
            }
          }
        }
      } finally {
        reader.releaseLock();
      }
      if (!terminal) {
        // El stream se cortó sin evento final: no dejar el botón en "Cancelar".
        setUploadProgress(null);
        setUploadId(null);
      }
    } catch (e) {
      uploadRunRef.current += 1;
      if ((e as Error)?.name === "AbortError") {
        // Cancel del usuario: el stream se cortó a propósito. El backend
        // ya recibió el flag y borra lo parcial de esta subida en fondo.
        // Si el done/error ya había llegado, no se pisa el mensaje final.
        if (!terminal) {
          setResultType("success");
          setResultMsg("Subida cancelada.");
        }
        setUploadProgress(null);
        setUploadId(null);
        await loadCollections();
        if (selected) await reloadSources(selected);
      } else {
        setResultType("error");
        setResultMsg("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
        setUploadProgress(null);
        setUploadId(null);
      }
    } finally {
      if (uploadTimerRef.current !== null) {
        window.clearInterval(uploadTimerRef.current);
        uploadTimerRef.current = null;
      }
      setProcessing(false);
      setUploading(false);
      uploadAbortRef.current = null;
      uploadBusyRef.current = false;
    }
  }, [selected, files, loadCollections, refreshLiveCounts, reloadSources, ragBlocked, appliedChunk, appliedOverlap]);

  /* ---- cancelar subida en curso ---- */
  const handleCancelUpload = useCallback(async () => {
    if (!selected || !uploadId) return;
    if (!window.confirm("¿Cancelar la subida? Se borrará lo que ya se subió en esta tanda.")) return;
    // 1. Avisar al backend para que borre lo parcial de esta subida.
    // Sin await: el abort no espera al POST.
    fetch(
      `${API}/rag/collections/${encodeURIComponent(selected)}/uploads/${encodeURIComponent(uploadId)}/cancel`,
      { method: "POST" },
    ).catch(() => {
      // Igual se aborta: el backend detecta la desconexión y no guarda
      // nada nuevo (lo parcial previo queda para retomar con reintento).
    });
    // 2. Cortar el stream ya mismo: el botón vuelve al estado original
    // sin esperar a que el backend termine la extracción en curso.
    uploadAbortRef.current?.abort();
  }, [selected, uploadId]);

  /* ---- agregar URL ---- */
  const handleAddUrl = useCallback(async () => {
    if (ragBlocked) return;
    const trimmed = url.trim();
    if (!selected || !trimmed) return;
    setProcessing(true);
    setResultMsg(null);
    setResultType(null);
    try {
      const resp = await fetch(`${API}/rag/collections/${encodeURIComponent(selected)}/urls`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: trimmed, chunk_size: appliedChunk, overlap: appliedOverlap }),
      });
      const data = await resp.json();
      if (data.status === "success") {
        setResultType("success");
        setResultMsg(`Página web agregada a "${selected}" (${data.data?.chunks ?? 0} chunks).`);
        setUrl("");
        await loadCollections();
        await reloadSources(selected);
      } else {
        setResultType("error");
        setResultMsg(data.message || "Error al agregar la URL.");
      }
    } catch (e) {
      setResultType("error");
      setResultMsg("Error de conexión: " + ((e as Error)?.message || "Error desconocido"));
    } finally {
      setProcessing(false);
    }
  }, [selected, url, loadCollections, reloadSources, ragBlocked, appliedChunk, appliedOverlap]);

  /* ---- render ---- */
  return (
    <div className="h-screen bg-app-bg flex flex-col overflow-hidden">
      {/* ========== HEADER (mismo estilo que SkillInterface) ========== */}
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
            <span className="brand-word">synapseForge</span> — Base de conocimiento
          </span>
        </div>
        <div className="sm:w-44"></div>
      </header>

      <div className="flex-1 flex min-h-0">
        {/* ========== COLUMNA IZQUIERDA: colecciones ========== */}
        <aside className="w-72 shrink-0 border-r border-app-border bg-app-bg-secondary overflow-y-auto p-4 space-y-4">
          <div className="text-sm font-semibold text-app-text flex items-center gap-2">
            <Database size={15} className="text-app-primary" />
            Colecciones
          </div>

          {/* Crear colección */}
          <form onSubmit={handleCreate} className="space-y-2">
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Nombre (minúsculas, guiones)"
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
            />
            <input
              type="text"
              value={newDescription}
              onChange={(e) => setNewDescription(e.target.value)}
              placeholder="Descripción (opcional)"
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
            />
            {createError && (
              <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                {createError}
              </div>
            )}
            <button
              type="submit"
              disabled={creating || ragBlocked === true}
              className="w-full flex items-center justify-center gap-2 bg-gradient-to-r from-[#4f46e5] to-[#8b5cf6] text-white text-sm font-medium px-4 py-2 rounded-lg hover:opacity-90 disabled:opacity-50"
            >
              <Plus size={14} />
              {creating ? "Creando..." : "Crear colección"}
            </button>
          </form>

          {/* Lista de colecciones */}
          <div className="space-y-1">
            {loading && <p className="text-xs text-app-text-secondary">Cargando...</p>}
            {!loading && collections.length === 0 && (
              <p className="text-xs text-app-text-secondary">No hay colecciones todavía.</p>
            )}
            {collections.map((c) => (
              <div
                key={c.name}
                className={`group flex items-center gap-2 px-3 py-2 rounded-lg cursor-pointer border text-sm transition-colors ${
                  selected === c.name
                    ? "bg-app-primary/10 border-app-primary/30 text-app-primary"
                    : "bg-white border-app-border text-app-text hover:bg-app-bg-tertiary"
                }`}
                onClick={() => setSelected(c.name)}
              >
                <FolderOpen size={14} className="shrink-0" />
                <div className="flex-1 min-w-0">
                  <div className="truncate font-medium">{c.name}</div>
                  <div className="text-[11px] text-app-text-secondary">
                    {c.count ?? 0} chunk(s)
                  </div>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleDelete(c.name);
                  }}
                  className="opacity-0 group-hover:opacity-100 text-red-500 hover:text-red-700"
                  title="Eliminar colección"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        </aside>

        {/* ========== COLUMNA DERECHA: detalle de la colección ========== */}
        <main className="flex-1 min-w-0 overflow-y-auto p-6">
          {error && (
            <div className="mb-4 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5">
              {error}
            </div>
          )}

          {ragBlocked && (
            <div className="mb-4 text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-4 py-3 leading-relaxed">
              La <strong>fuente de conocimiento</strong> necesita una clave de{" "}
              <strong>Google Gemini</strong> para funcionar. Pod&eacute;s sacarla gratis en{" "}
              <a
                href="https://aistudio.google.com/apikey"
                target="_blank"
                rel="noopener noreferrer"
                className="text-app-primary underline"
              >
                aistudio.google.com/apikey
              </a>{" "}
              y cargarla en la app principal (Configuraci&oacute;n &rarr; Providers). Mientras no la cargues, esta secci&oacute;n queda deshabilitada.
            </div>
          )}

          {!selected ? (
            <div className="h-full flex items-center justify-center text-sm text-app-text-secondary">
              Seleccioná una colección para agregar contenido, o creá una nueva.
            </div>
          ) : (
            <div className="max-w-2xl mx-auto space-y-6">
              <div className="space-y-2">
                <h2 className="text-lg font-semibold text-app-text">{selected}</h2>
                {typeof selectedMeta?.metadata?.description === "string" &&
                  selectedMeta.metadata.description && (
                    <p className="text-sm text-app-text-secondary">
                      {selectedMeta.metadata.description}
                    </p>
                  )}
                <p className="text-xs text-app-text-secondary">
                  Agregá archivos o páginas web. El contenido de texto se chunkea y se guarda en la colección. Podés ver y eliminar cada fuente abajo.
                </p>
              </div>

              {/* Editar nombre y descripción de la colección */}
              <Collapsible title="Editar colección">
                <div className="space-y-3">
                  <div>
                    <label htmlFor="edit-collection-name" className="text-xs text-app-text">Nombre</label>
                    <input
                      id="edit-collection-name"
                      type="text"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      title="Nombre de la colección (minúsculas, números y guiones)."
                      className="w-full rounded-lg border border-app-border bg-white px-2 py-1 text-xs text-app-text focus:outline-none focus:ring-2 focus:ring-app-primary-light"
                    />
                  </div>
                  <div>
                    <label htmlFor="edit-collection-description" className="text-xs text-app-text">Descripción</label>
                    <input
                      id="edit-collection-description"
                      type="text"
                      value={editDescription}
                      onChange={(e) => setEditDescription(e.target.value)}
                      title="Descripción de la colección."
                      className="w-full rounded-lg border border-app-border bg-white px-2 py-1 text-xs text-app-text focus:outline-none focus:ring-2 focus:ring-app-primary-light"
                    />
                  </div>
                  <Button type="button" onClick={handleEditCollection} variant="gradient" className="w-full" disabled={editing || !editChanged}>
                    {editing ? "Guardando..." : "Guardar cambios"}
                  </Button>
                </div>
              </Collapsible>

              {/* Configuración de chunking (archivos y páginas web) */}
              <Collapsible title="Configuración de chunking">
                <p className="text-[11px] text-app-text-secondary mb-2">
                  Solo aplica a texto (archivos de texto y páginas web) al presionar "Aplicar". Sin aplicar, se usan los valores por defecto ({DEFAULT_CHUNK_SIZE} / {DEFAULT_OVERLAP}). Las imágenes generan un único chunk; los audios y videos se dividen por tiempo, no por estos valores.
                </p>
                <div className="space-y-3">
                  <div>
                    <label htmlFor="chunk-size" className="text-xs text-app-text">Chunk</label>
                    <input
                      id="chunk-size"
                      type="number"
                      min={1}
                      step={1}
                      value={chunkDraft}
                      onChange={(e) => setChunkDraft(e.target.value)}
                      title="Tamaño de cada fragmento en caracteres. Por defecto 500."
                      className="w-full rounded-lg border border-app-border bg-white px-2 py-1 text-xs text-app-text focus:outline-none focus:ring-2 focus:ring-app-primary-light"
                    />
                  </div>
                  <div>
                    <label htmlFor="chunk-overlap" className="text-xs text-app-text">Overlap</label>
                    <input
                      id="chunk-overlap"
                      type="number"
                      min={0}
                      step={1}
                      value={overlapDraft}
                      onChange={(e) => setOverlapDraft(e.target.value)}
                      title="Caracteres que se repiten entre fragmentos consecutivos para no cortar el contexto. Por defecto 60."
                      className="w-full rounded-lg border border-app-border bg-white px-2 py-1 text-xs text-app-text focus:outline-none focus:ring-2 focus:ring-app-primary-light"
                    />
                  </div>
                  <Button type="button" onClick={handleApplyChunking} variant="gradient" className="w-full" disabled={!chunkingDirty}>
                    Aplicar
                  </Button>
                  {draftOverLimit && (
                    <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                      El chunk total (tamaño + 2 × overlap) no puede superar 25.000 caracteres (ventana del modelo de embeddings).
                    </p>
                  )}
                </div>
              </Collapsible>

              {resultMsg && (
                <div
                  className={`text-sm rounded-lg px-4 py-2.5 border ${
                    resultType === "error"
                      ? "text-red-600 bg-red-50 border-red-200"
                      : "text-green-800 bg-green-50 border-green-200"
                  }`}
                >
                  {resultMsg}
                </div>
              )}

              {/* Fuentes de la colección */}
              <section className="space-y-2">
                <h3 className="text-sm font-medium text-app-text flex items-center gap-2">
                  <FolderOpen size={14} className="text-app-primary" />
                  Fuentes
                  {!sourcesLoading && (
                    <span className="text-xs font-normal text-app-text-secondary">({sources.length})</span>
                  )}
                </h3>
                {sourcesLoading && <p className="text-xs text-app-text-secondary">Cargando...</p>}
                {sourcesError && (
                  <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                    {sourcesError}
                  </div>
                )}
                {!sourcesLoading && !sourcesError && sources.length === 0 && (
                  <p className="text-xs text-app-text-secondary">
                    Esta colección todavía no tiene fuentes. Agregá archivos o páginas web.
                  </p>
                )}
                {sources.length > 0 && (
                  <ul className="space-y-1">
                    {sources.map((s) => (
                      <li
                        key={`${s.kind}:${s.name}`}
                        className="flex items-center gap-2 px-3 py-1.5 bg-white border border-gray-200 rounded-lg text-sm"
                      >
                        {s.kind === "url" ? (
                          <Globe size={14} className="shrink-0 text-app-primary" />
                        ) : (
                          <FileText size={14} className="shrink-0 text-app-primary" />
                        )}
                        <span className="truncate font-medium text-app-text" title={s.name}>
                          {s.kind === "other" ? "(sin origen)" : s.name}
                        </span>
                        <span className="shrink-0 text-gray-400 text-xs">{s.chunks} chunk(s)</span>
                        <button
                          type="button"
                          onClick={() => handleDeleteSource(s)}
                          className="ml-auto shrink-0 text-red-500 hover:text-red-700"
                          title="Eliminar fuente"
                        >
                          <Trash2 size={14} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* Archivos */}
              <section className="space-y-2">
                <h3 className="text-sm font-medium text-app-text flex items-center gap-2">
                  <Upload size={14} className="text-app-primary" />
                  Archivos
                </h3>
                <label
                  className="block border-2 border-dashed border-gray-300 rounded-lg p-6 text-center cursor-pointer hover:border-indigo-400 transition-colors"
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    addFiles(Array.from(e.dataTransfer.files));
                  }}
                >
                  <p className="text-sm text-gray-500">
                    Arrastrá archivos acá o{" "}
                    <span className="text-indigo-600 font-medium">seleccioná</span>
                  </p>
                  <p className="text-xs text-gray-400 mt-1">PDF, TXT, MD, DOCX, CSV, XLSX, JSON, XML · Imágenes, audio y video</p>
                  <input
                    type="file"
                    multiple
                    accept=".pdf,.txt,.md,.docx,.doc,.csv,.xlsx,.xls,.json,.xml,.yaml,.yml,.py,.png,.jpg,.jpeg,.webp,.gif,.bmp,.mp3,.wav,.ogg,.flac,.m4a,.mp4,.mov"
                    className="hidden"
                    onChange={handleFilesSelected}
                  />
                </label>

                {fileWarning && (
                  <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
                    {fileWarning}
                  </div>
                )}

                {files.length > 0 && (
                  <ul className="space-y-1">
                    {files.map((f, i) => (
                      <li
                        key={`${f.name}-${i}`}
                        className="flex items-center gap-2 px-3 py-1.5 bg-white border border-gray-200 rounded-lg text-sm"
                      >
                        <span className="text-indigo-600 font-medium truncate">{f.name}</span>
                        <span className="text-gray-400 text-xs">({(f.size / 1024).toFixed(1)} KB)</span>
                        <button
                          type="button"
                          onClick={() => removeFile(i)}
                          className="ml-auto text-red-500 hover:text-red-700 text-xs font-medium"
                        >
                          Quitar
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                <button
                  type="button"
                  onClick={uploading ? handleCancelUpload : handleUploadFiles}
                  disabled={uploading ? false : processing || files.length === 0 || ragBlocked === true}
                  className={
                    uploading
                      ? "w-full bg-[#f97316] hover:bg-[#ea580c] text-white text-sm font-medium px-4 py-2 rounded-lg disabled:opacity-50"
                      : "w-full bg-gradient-to-r from-[#4f46e5] to-[#8b5cf6] text-white text-sm font-medium px-4 py-2 rounded-lg hover:opacity-90 disabled:opacity-50"
                  }
                >
                  {uploading ? "Cancelar subida" : processing ? "Procesando..." : "Subir archivos"}
                </button>

                {(uploading || processing) && !uploadProgress && (
                  <div className="space-y-1 bg-white border border-gray-200 rounded-lg px-3 py-2">
                    <div className="flex items-center justify-between gap-2">
                      <TypingIndicator label="Preparando archivos…" />
                      <span className="text-xs text-app-text-secondary tabular-nums">
                        {formatElapsed(uploadElapsed)}
                      </span>
                    </div>
                  </div>
                )}
                {/* La barra solo existe mientras el botón no es "Subir
                    archivos": se oculta exactamente cuando el botón vuelve
                    (cancel, done, error o corte), aunque quede progreso
                    rancio de una corrida superpuesta. */}
                {(uploading || processing) && uploadProgress && (
                  <div className="space-y-1 bg-white border border-gray-200 rounded-lg px-3 py-2">
                    <p className="text-xs text-gray-600 truncate">
                      {uploadProgress.filename} — tanda {uploadProgress.batch} de {uploadProgress.total}
                    </p>
                    <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-[#4f46e5] to-[#8b5cf6] transition-all"
                        style={{
                          width: `${uploadProgress.total > 0 ? Math.round((uploadProgress.batch / uploadProgress.total) * 100) : 0}%`,
                        }}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <TypingIndicator label="Procesando…" />
                      <span className="text-xs text-app-text-secondary tabular-nums">
                        {formatElapsed(uploadElapsed)}
                      </span>
                    </div>
                  </div>
                )}
                {!(uploading || processing) && lastUploadSecs !== null && (
                  <div className="space-y-1 bg-white border border-gray-200 rounded-lg px-3 py-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-app-text-secondary ml-1">
                        Procesado
                      </span>
                      <span className="text-xs text-app-text-secondary tabular-nums">
                        {formatElapsed(lastUploadSecs)}
                      </span>
                    </div>
                  </div>
                )}
              </section>

              {/* Páginas web */}
              <section className="space-y-2">
                <h3 className="text-sm font-medium text-app-text flex items-center gap-2">
                  <Link2 size={14} className="text-app-primary" />
                  Páginas web
                </h3>
                <div className="flex gap-2">
                  <input
                    type="url"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="https://ejemplo.com/documento"
                    className="flex-1 border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:border-transparent"
                  />
                  <button
                    type="button"
                    onClick={handleAddUrl}
                    disabled={processing || !url.trim() || ragBlocked === true}
                    className="bg-gray-100 hover:bg-gray-200 text-gray-700 text-sm font-medium px-4 py-2 rounded-lg transition-colors border border-gray-300 disabled:opacity-50"
                  >
                    Agregar
                  </button>
                </div>
              </section>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

export default RagInterface;