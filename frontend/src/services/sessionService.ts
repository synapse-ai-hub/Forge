import { API_BASE_URL } from "../config/api";

export interface ChatSession {
  session_id: string;
  title: string;
  preview: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface SessionResources {
  agentes: string[];
  tools: string[];
  skills: string[];
  rag: string[];
  templates: string[];
  mcp: string[];
}

export interface SessionChatConfig {
  version: 1;
  target: { type: "router" | "agent"; name: string | null };
  context_window: {
    max_turns: number;
    summary_mode: "auto" | "manual";
    summary_percent: number;
  };
  model: {
    provider: string;
    model: string;
    parameters: {
      temperature: number | null;
      top_p: number | null;
      reasoning: string | null;
      budget_tokens: number | null;
      max_tokens: number | null;
      response_format: string | null;
      output: string | null;
      voice: string | null;
      voice_speed: number | null;
      voice_instructions: string | null;
      voice_format: string | null;
    };
  };
  resources: SessionResources;
  agent_resources?: Record<string, SessionResources>;
  max_iterations: number;
}

export const DEFAULT_SESSION_CHAT_CONFIG: SessionChatConfig = {
  version: 1,
  target: { type: "router", name: null },
  context_window: { max_turns: -1, summary_mode: "manual", summary_percent: 70 },
  model: {
    provider: "google",
    model: "gemini-3.5-flash-lite",
    parameters: {
      temperature: null,
      top_p: null,
      reasoning: null,
      budget_tokens: null,
      max_tokens: null,
      response_format: null,
      output: null,
      voice: null,
      voice_speed: null,
      voice_instructions: null,
      voice_format: null,
    },
  },
  resources: { agentes: [], tools: [], skills: [], rag: [], templates: [], mcp: [] },
  max_iterations: 30,
};

export interface TextBlock {
  type: "text";
  content: string;
}

export interface ReasoningBlock {
  type: "reasoning";
  content: string;
}

export interface ToolBlock {
  type: "tool";
  name: string;
  args: Record<string, any>;
  result?: any;
}

export interface ImageBlock {
  type: "image";
  b64?: string | null;
  url?: string | null;
  file_name?: string | null;
  mime?: string | null;
}

export interface AudioBlock {
  type: "audio";
  b64?: string | null;
  url?: string | null;
  file_name?: string | null;
  mime?: string | null;
}

export interface VideoBlock {
  type: "video";
  url?: string | null;
  file_name?: string | null;
  mime?: string | null;
}

export type ContentBlock = TextBlock | ReasoningBlock | ToolBlock | ImageBlock | AudioBlock | VideoBlock;

/** Single RAG source backing an ASCII citation (matched by source_number). */
export interface RagSource {
  id: string;
  /** Collection the chunk belongs to (used to fetch its text on demand). */
  collection: string | null;
  url: string | null;
  filename: string;
  chunk_number: number;
  /** Per-collection citable number ([N]); null when the chunk predates numbering. */
  source_number?: number | null;
  /** Legacy inline text (old turns); new turns fetch the text from the backend. */
  excerpt?: string;
}

export interface SessionMessage {
  id: string;
  type: "user" | "assistant";
  content: string;
  /** Turn of the session the message belongs to. */
  turn_number?: number | null;
  reasoning?: string | null;
  toolCalls?: Array<{ id?: string; name: string; args: Record<string, any> }> | null;
  toolResults?: Array<{ tool_call_id?: string; tool_name: string; result: any }> | null;
  blocks?: ContentBlock[] | null;
  /** RAG sources for assistant turns (empty when the turn did not use rag). */
  sources?: RagSource[] | null;
  /** Attached files for user messages (shown as chips) */
  files?: Array<{ id?: number; name: string; size?: number; mime_type?: string | null }> | null;
  /** User message the guardrail blocked (its content is the fixed blocked text). */
  blocked?: boolean;
}

export interface SessionContext {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  context_window: number | null;
  percent: number | null;
  total_turns: number | null;
  loaded_turns: number | null;
}

export interface SessionSummary {
  turn_number: number | null;
  content: string | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  created_at: string | null;
}

export interface SessionMessages {
  session_id: string;
  messages: SessionMessage[];
  summary?: SessionSummary | null;
  context?: SessionContext;
  chat_config: SessionChatConfig;
}

export interface SessionListResponse {
  status: string;
  message: string;
  data: ChatSession[];
}

export interface SessionDetailResponse {
  status: string;
  message: string;
  data: SessionMessages;
}

export const sessionService = {
  /** List all chat sessions ordered by most recent activity. */
  async listSessions(): Promise<ChatSession[]> {
    const response = await fetch(`${API_BASE_URL}/api/sessions`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const result = (await response.json()) as SessionListResponse;
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al obtener las sesiones");
    }
    return Array.isArray(result.data) ? result.data : [];
  },

  /** Load the full message history of a session. */
  async getSession(sessionId: string): Promise<SessionMessages> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}`,
      { method: "GET" },
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const result = (await response.json()) as SessionDetailResponse;
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al obtener la sesión");
    }
    return result.data;
  },

  /** Persist the chat configuration owned by a session. */
  async saveSessionConfig(
    sessionId: string,
    chatConfig: SessionChatConfig,
  ): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/config`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(chatConfig),
      },
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`,
      );
    }
  },

  /** Generate or refresh the summary of a session on demand. */
  async summarizeSession(sessionId: string): Promise<Record<string, unknown>> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/summary`,
      { method: "POST" },
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`,
      );
    }
    return (result?.data ?? {}) as Record<string, unknown>;
  },

  /** Update only the text of a stored summary (manual in-place edit). */
  async updateSummary(
    sessionId: string,
    turnNumber: number,
    content: string,
  ): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/summary/${turnNumber}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      },
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`,
      );
    }
  },

  /** Delete a stored summary and its trace row. Spend is untouched. */
  async deleteSummary(sessionId: string, turnNumber: number): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/summary/${turnNumber}`,
      { method: "DELETE" },
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`,
      );
    }
  },

  /** Delete one conversation turn; later turns are renumbered server-side. */
  async deleteTurn(
    sessionId: string,
    turnNumber: number,
  ): Promise<{ chroma_warning?: string } | null> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/turns/${turnNumber}`,
      { method: "DELETE" },
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`,
      );
    }
    return (result && result.data) || null;
  },

  /** Delete a session and all its messages. */
  async deleteSession(sessionId: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" },
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
  },
};

export default sessionService;
