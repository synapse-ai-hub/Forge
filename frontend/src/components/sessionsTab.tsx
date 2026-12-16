import { useState } from "react";
import { Plus, MessageSquare, Trash2, Download } from "lucide-react";
import { Button } from "./ui/button";
import sessionService, { type ChatSession } from "../services/sessionService";
import {
  fetchConversationMarkdown,
  downloadMarkdownFile,
  sanitizeTitleForFile,
} from "../utils/conversationExport";
import type { Message } from "../App";

type SidebarTab = "sessions" | "config" | "agent" | "create";

interface SidebarProps {
  activeSessionId: string | null;
  onSelectSession: (id: string) => void;
  onNewChat: () => void;
  refreshTrigger: number;
}

function formatTimestamp(value: string): string {
  try {
    const d = new Date(value);
    if (isNaN(d.getTime())) return "";
    return d.toLocaleString("es-AR", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function SessionsTab({
  activeSessionId,
  onSelectSession,
  onNewChat,
  refreshTrigger,
  sessions,
  isLoading,
  deletingId,
  handleDelete,
}: {
  activeSessionId: string | null;
  onSelectSession: (id: string) => void;
  onNewChat: () => void;
  refreshTrigger: number;
  sessions: ChatSession[];
  isLoading: boolean;
  deletingId: string | null;
  handleDelete: (id: string, e: React.MouseEvent) => Promise<void>;
}) {
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  /**
   * Download a session as Markdown.
   *
   * Fetches the full history and reuses the generic export helpers
   * (same format as the creators).
   *
   * @param sessionId - Session to download.
   * @param title - Session title for the file.
   * @param e - Click event (stopped so the card is not selected).
   */
  const handleDownload = async (
    sessionId: string,
    title: string,
    e: React.MouseEvent,
  ): Promise<void> => {
    e.stopPropagation();
    if (downloadingId) return;
    try {
      setDownloadError(null);
      setDownloadingId(sessionId);
      const data = await sessionService.getSession(sessionId);
      const sessionTitle = title || "Conversación";
      const md = await fetchConversationMarkdown(
        (data.messages ?? []) as unknown as Message[],
        sessionTitle,
      );
      const safeTitle = sanitizeTitleForFile(sessionTitle, sessionId.slice(0, 8));
      downloadMarkdownFile(md, safeTitle);
    } catch (err) {
      setDownloadError(
        err instanceof Error
          ? err.message
          : "No se pudo descargar la conversación.",
      );
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* New chat */}
      <div className="p-3 border-b border-app-border bg-white">
        <Button onClick={onNewChat} className="w-full gap-2" variant="gradient">
          <Plus size={16} />
          Nuevo Chat
        </Button>
      </div>

      {/* Session list*/}
      <div className="flex-1 flex flex-col min-h-0">
        {/* History - scrollable list that uses the full available height */}
        <div className="flex-1 overflow-y-auto px-3 py-3 space-y-1.5 min-h-0">
          {isLoading ? (
            <div className="text-center py-4 text-sm text-app-text-secondary">
              Cargando...
            </div>
          ) : sessions.length === 0 ? (
            <div className="text-center py-4 text-sm text-app-text-secondary">
              No hay conversaciones todavía.
            </div>
          ) : (
            sessions.map((s) => {
              const isActive = activeSessionId === s.session_id;
              return (
                <div
                  key={s.session_id}
                  onClick={() => onSelectSession(s.session_id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectSession(s.session_id);
                    }
                  }}
                  className={`group w-full text-left p-2.5 rounded-lg border cursor-pointer transition-colors ${
                    isActive
                      ? "ring-2 ring-app-primary-light border-transparent bg-white"
                      : "border-transparent bg-white hover:bg-app-bg-tertiary"
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <MessageSquare
                      size={14}
                      className="mt-0.5 shrink-0 text-app-primary"
                    />
                    <div className="flex-1 min-w-0 pr-1">
                      <div className="text-xs font-medium text-app-text truncate">
                        {s.title}
                      </div>
                      {s.preview ? (
                        <div className="text-[11px] text-app-text-secondary truncate mt-0.5">
                          {s.preview}
                        </div>
                      ) : null}
                      <div className="text-[11px] text-app-text-secondary mt-0.5">
                        {formatTimestamp(s.updated_at)}
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-col items-center gap-1">
                      <button
                        type="button"
                        onClick={(e) =>
                          void handleDownload(s.session_id, s.title, e)
                        }
                        disabled={
                          downloadingId === s.session_id ||
                          deletingId === s.session_id ||
                          (s.message_count ?? 0) === 0
                        }
                        className="shrink-0 rounded p-1 text-app-text-secondary opacity-0 group-hover:opacity-100 hover:bg-app-primary/10 hover:text-app-primary transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                        aria-label="Descargar conversación en Markdown"
                        title="Descargar conversación en Markdown"
                      >
                        {downloadingId === s.session_id ? (
                          <div
                            style={{ width: "14px", height: "14px", border: "2px solid #9ca3af", borderTop: "2px solid #4f46e5", borderRadius: "50%", animation: "spin 1s linear infinite" }}
                          />
                        ) : (
                          <Download size={14} />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={(e) => handleDelete(s.session_id, e)}
                        disabled={deletingId === s.session_id}
                        className="shrink-0 rounded p-1 text-app-text-secondary opacity-0 group-hover:opacity-100 hover:bg-red-100 hover:text-app-error transition-all"
                        aria-label="Eliminar conversación"
                      >
                        {deletingId === s.session_id ? (
                          <div
                            style={{ width: "14px", height: "14px", border: "2px solid #9ca3af", borderTop: "2px solid #C2413D", borderRadius: "50%", animation: "spin 1s linear infinite" }}
                          />
                        ) : (
                          <Trash2 size={14} />
                        )}
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
        {downloadError ? (
          <p className="px-3 pb-2 text-xs text-red-600" role="alert">
            {downloadError}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export default SessionsTab;