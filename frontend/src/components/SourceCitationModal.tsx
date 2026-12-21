import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { ExternalLink, FileText } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "./ui/dialog";
import type { RagSource } from "../services/sessionService";
import { API_BASE_URL } from "../config/api";

/**
 * Check that a source URL uses a safe HTTP(S) scheme before rendering it.
 *
 * @param url - Raw URL from the RAG source payload.
 * @returns True only for `http://` or `https://` URLs.
 */
export function isSafeHttpUrl(url: string | null | undefined): boolean {
  try {
    if (typeof url !== "string") return false;
    const trimmed = url.trim();
    if (!trimmed) return false;
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

interface SourceCitationModalProps {
  /** Source to show; `null` keeps the modal closed. */
  source: RagSource | null;
  /** 1-based citation number shown in the title. */
  index: number | null;
  /** Called when the modal closes. */
  onClose: () => void;
}

/**
 * Modal with the full content of a RAG citation.
 *
 * @param source - Source backing the citation, or null to keep it closed.
 * @param index - 1-based citation number for the title.
 * @param onClose - Called when the modal closes.
 * @returns The citation modal, or nothing when there is no source.
 */
export function SourceCitationModal({ source, index, onClose }: SourceCitationModalProps): ReactElement | null {
  const open = source !== null;
  const referenceLabel = source
    ? [
        source.filename,
        source.chunk_number != null ? `chunk ${source.chunk_number}` : null,
      ]
        .filter(Boolean)
        .join(" · ")
    : "";
  const hasSafeUrl = isSafeHttpUrl(source?.url);
  const [chunkText, setChunkText] = useState<string | null>(null);
  const [loadingChunk, setLoadingChunk] = useState(false);

  // The agent context only carries reference-only sources, so the full
  // chunk text is fetched on demand from Chroma when the modal opens.
  // Legacy turns may still carry an inline excerpt: use it as fallback.
  useEffect(() => {
    if (!open || hasSafeUrl) return;
    if (source?.excerpt) {
      setChunkText(source.excerpt);
      return;
    }
    const collection = source?.collection;
    const chunkId = source?.id;
    if (!collection || !chunkId) {
      setChunkText(null);
      return;
    }
    const controller = new AbortController();
    setLoadingChunk(true);
    setChunkText(null);
    fetch(
      `${API_BASE_URL}/api/rag/collections/${encodeURIComponent(collection)}/chunks/${encodeURIComponent(chunkId)}`,
      { signal: controller.signal }
    )
      .then((response) => {
        if (!response.ok) throw new Error(`Chunk request failed: ${response.status}`);
        return response.json();
      })
      .then((payload) => {
        const document = payload?.data?.document;
        setChunkText(typeof document === "string" && document ? document : null);
      })
      .catch((err) => {
        if (err?.name !== "AbortError") setChunkText(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingChunk(false);
      });
    return () => {
      controller.abort();
    };
  }, [open, hasSafeUrl, source?.collection, source?.id]);

  return (
    <Dialog open={open} onOpenChange={(nextOpen) => { if (!nextOpen) onClose(); }}>
      <DialogContent className="max-w-2xl w-[min(640px,calc(100vw-2rem))] max-h-[80vh] flex flex-col overflow-hidden">
        <DialogHeader className="shrink-0 pb-4">
          <DialogTitle>
            <FileText size={16} className="inline mr-2" />
            {index != null ? `Fuente ${index}` : "Fuente"}
          </DialogTitle>
          <DialogDescription>
            {referenceLabel}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto pt-1">
        {hasSafeUrl && source?.url ? (
          <div className="space-y-3">
            <a
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
              title={`Abrir ${source.url}`}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium
                         bg-app-primary/10 border border-app-primary/20 text-app-primary
                         hover:bg-app-primary/20 hover:underline transition-colors"
            >
              <ExternalLink size={14} className="shrink-0" aria-hidden="true" />
              <span className="truncate max-w-[420px]">Abrir enlace</span>
            </a>
            <p className="text-xs text-app-text-secondary break-all">{source.url}</p>
            <iframe
              src={source.url}
              title={referenceLabel || "Vista previa de la fuente"}
              referrerPolicy="no-referrer"
              className="w-full h-80 rounded-lg border border-app-border bg-white"
              sandbox="allow-popups"
            />
          </div>
        ) : (
          <div className="space-y-2">
            <div className="bg-app-bg-tertiary p-3 rounded-lg overflow-x-auto whitespace-pre-wrap break-words text-sm text-app-text border border-app-border">
              {loadingChunk
                ? "Cargando contenido de la fuente…"
                : chunkText || "Sin contenido disponible para esta fuente."}
            </div>
          </div>
        )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export default SourceCitationModal;
