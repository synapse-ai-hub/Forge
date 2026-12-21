import { API_BASE_URL } from "../config/api";

export interface ModelsResponse {
  status: string;
  provider: string;
  provider_label?: string;
  models: string[];
  model: string | null;
}

export interface ContextWindowResponse {
  status: string;
  max_turns: number;
  context_window_tokens: number | null;
  vram_gb: number | null;
  ollama_default_context: number | null;
}

export interface ProvidersResponse {
  status: string;
  providers: Array<{ provider: string; label: string }>;
}

export interface SkillInfo {
  name: string;
  description: string;
}

export interface TemplateInfo {
  name: string;
  description: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  /** JSON Schema of the arguments of the tool, as the router receives it. */
  parameters?: {
    type?: string;
    properties?: Record<string, { type?: string; description?: string }>;
    required?: string[];
  };
}

export interface AgentInfo {
  name: string;
  description: string;
  color?: string | null;
  model?: string | null;
  provider?: string | null;
  resources: {
    agentes: string[];
    tools: string[];
    skills: string[];
    rag: string[];
    templates: string[];
    mcp: string[];
  };
}

export interface McpServerStatus {
  label: string;
  status: "connected" | "failed" | "disabled" | "not_configured";
  transport?: "stdio" | "http" | "sse";
  error?: string;
}

export interface McpListing {
  servers: McpServerStatus[];
  /** Set when mcp.json is not a valid array (the list is empty because of the file). */
  error: string | null;
}

export interface ProviderKeyStatus {
  provider: string;
  configured: boolean;
}

export interface ProviderKeysResponse {
  status: string;
  keys: ProviderKeyStatus[];
}

export interface EnvironmentVariableEntry {
  name: string;
  value: string;
  updated_at: string;
}

export interface SecretEntry {
  name: string;
  updated_at: string;
}

export interface CredentialsResponse {
  status: string;
  environment_variables: EnvironmentVariableEntry[];
  secrets: SecretEntry[];
}

export interface EmailAccount {
  alias: string;
  email: string;
  provider: string;
  last_status: string;
}

export interface EmailsResponse {
  status: string;
  emails: EmailAccount[];
}

export interface SetupCompletedResponse {
  status: string;
  completed: boolean;
}

/** Advanced parameters (null = "default": use the agent's frontmatter value). */
export interface AdvancedParams {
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
}

export interface ParametersResponse {
  status: string;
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
  model: string | null;
  provider: string;
  /** Whether the current model declaratively supports reasoning (null = unknown). */
  reasoning_supported: boolean | null;
  /** Whether the current model declaratively supports structured output (null = unknown). */
  response_format_supported: boolean | null;
  /** Output modalities from models.dev (e.g. ["text", "image"]). */
  output_modalities?: string[] | null;
  /** Model family type from models.dev (e.g. "chat", "image", "speech"). */
  model_type?: string | null;
}

export interface ModelCapabilitiesResponse {
  status: string;
  found?: boolean;
  reasoning_supported: boolean | null;
  response_format_supported?: boolean | null;
  reasoning_options: Array<{ value: string; label: string }>;
  /** The model's exposed default reasoning value, when it exposes one. */
  reasoning_default?: string | null;
  reasoning_param: string | null;
  reasoning_type: string | null;
  budget_min: number | null;
  budget_max: number | null;
  context_window: number | null;
  input_limit: number | null;
  output_limit: number | null;
  input_modalities: string[] | null;
  output_modalities: string[] | null;
  model_type?: string | null;
  cost_input: number | null;
  cost_output: number | null;
}

/** Voice options for a TTS-capable model (drives the voice panel). */
export interface VoicesResponse {
  status: string;
  model: string | null;
  provider: string;
  voices: string[];
  supports_speed: boolean;
  supports_instructions: boolean;
  formats: string[];
  fixed_voice: boolean;
  applicable: boolean;
  /** Voice used when none is selected (model default). */
  default_voice?: string | null;
  /** Format used when none is selected; null when the model has a fixed format. */
  default_format?: string | null;
  /**
   * Per-voice metadata. Google: name + documented style + live
   * gender/pitch/accent/persona/description from the Voice Library
   * (empty strings when unavailable). OpenAI: name + recommended flag.
   */
  voice_details?: Array<{
    name: string;
    style?: string;
    gender?: string;
    pitch?: string;
    accent?: string;
    persona?: string;
    description?: string;
    recommended?: boolean;
  }>;
}

/** One cross-provider model search hit. */
export interface ModelSearchResult {
  provider: string;
  model_id: string;
  type: string | null;
}

export interface ModelSearchResponse {
  status: string;
  results: ModelSearchResult[];
}

export interface DecisionProvider {
  provider: string;
  label: string;
  key_url?: string;
  models: string[];
}

export interface DecisionModelsResponse {
  status: string;
  providers: DecisionProvider[];
  provider: string | null;
  model: string | null;
  enabled: boolean;
}

/** Message of a failed response: the backend's ``message``, else the HTTP status (the body may not be JSON). */
async function errorMessage(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (data && data.message) return data.message;
  } catch {
    // body is not JSON (e.g. a plain 500)
  }
  return `HTTP ${response.status}`;
}

export const configService = {
  /** List available models and the currently selected one. */
  async getModels(provider?: string): Promise<ModelsResponse> {
    const url = provider
      ? `${API_BASE_URL}/api/config/models?provider=${encodeURIComponent(provider)}`
      : `${API_BASE_URL}/api/config/models`;
    const response = await fetch(url, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Search models by text and type across providers with a stored key. */
  async searchModels(q: string, type: string, signal?: AbortSignal): Promise<ModelSearchResponse> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/models/search?q=${encodeURIComponent(q)}&type=${encodeURIComponent(type)}`,
      { method: "GET", signal }
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Get model capabilities (reasoning options, etc.) for a specific model/provider. */
  async getModelCapabilities(model: string, provider: string): Promise<ModelCapabilitiesResponse> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/models/capabilities?model=${encodeURIComponent(model)}&provider=${encodeURIComponent(provider)}`,
      { method: "GET" }
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Select a model for the running agent, together with the advanced parameters. */
  async selectModel(
    model: string,
    provider: string,
    params?: AdvancedParams
  ): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/models/select`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model,
        provider,
        temperature: params ? params.temperature : null,
        top_p: params ? params.top_p : null,
        reasoning: params ? params.reasoning : null,
        budget_tokens: params ? params.budget_tokens : null,
        max_tokens: params ? params.max_tokens : null,
        response_format: params ? params.response_format : null,
        output: params ? params.output : null,
        voice: params ? params.voice : null,
        voice_speed: params ? params.voice_speed : null,
        voice_instructions: params ? params.voice_instructions : null,
        voice_format: params ? params.voice_format : null,
      }),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`
      );
    }
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al seleccionar el modelo");
    }
  },

  /** Get the persisted advanced parameters (null = default). */
  async getParameters(): Promise<ParametersResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/parameters`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Get the voice options for a model (drives the voice panel). */
  async getVoices(model: string, provider: string): Promise<VoicesResponse> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/voices?model=${encodeURIComponent(model)}&provider=${encodeURIComponent(provider)}`,
      { method: "GET" }
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Get the current context-window turn limit. */
  async getContextWindow(): Promise<ContextWindowResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/context-window`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Set the context-window turn limit (-1 = all turns). */
  async setContextWindow(maxTurns: number): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/context-window`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_turns: maxTurns }),
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const result = await response.json();
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al guardar el contexto");
    }
  },

  /** Get the current verbose-mode flag. */
  async getVerbose(): Promise<boolean> {
    const response = await fetch(`${API_BASE_URL}/api/config/verbose-mode`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const result = await response.json();
    return result.verbose_mode === true;
  },

  /** Set the verbose-mode flag. */
  async setVerbose(verboseMode: boolean): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/verbose-mode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verbose_mode: verboseMode }),
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const result = await response.json();
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al guardar verbose mode");
    }
  },

  /** List providers that are currently available (curated cloud providers, Ollama, …). */
  async getProviders(): Promise<ProvidersResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/providers`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** List which providers have an API key configured (no key material). */
  async getProviderKeys(): Promise<ProviderKeysResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/providers/keys`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Store (encrypted) the API key for a provider. */
  async saveProviderKey(provider: string, apiKey: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/providers/${encodeURIComponent(provider)}/key`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey }),
      }
    );
    const result = await response.json();
    if (!response.ok || result.status === "error") {
      throw new Error(result.message || `HTTP ${response.status}`);
    }
  },

  /** Remove the stored API key for a provider. */
  async deleteProviderKey(provider: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/providers/${encodeURIComponent(provider)}/key`,
      { method: "DELETE" }
    );
    const result = await response.json();
    if (!response.ok || result.status === "error") {
      throw new Error(result.message || `HTTP ${response.status}`);
    }
  },

  /** List visible environment variables and secret metadata without secret values. */
  async getCredentials(): Promise<CredentialsResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/credentials`, {
      method: "GET",
    });
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
    return result;
  },

  /** Create or edit an environment variable. */
  async saveEnvironmentVariable(originalName: string, name: string, value: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/credentials/environment-variables/${encodeURIComponent(originalName)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, value }),
      }
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },

  /** Delete an environment variable. */
  async deleteEnvironmentVariable(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/credentials/environment-variables/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },

  /** Create or replace an encrypted secret; the stored value is never returned. */
  async saveSecret(originalName: string, name: string, value: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/credentials/secrets/${encodeURIComponent(originalName)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, value }),
      }
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },

  /** Delete an encrypted secret. */
  async deleteSecret(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/credentials/secrets/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },

  /** List configured email accounts (no passwords). */
  async getEmails(): Promise<EmailsResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/emails`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Save an email account (email + password + optional alias). */
  async saveEmail(email: string, password: string, alias?: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/emails`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, alias: alias || "" }),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },

  /** Delete an email account by alias. */
  async deleteEmail(alias: string): Promise<void> {
    const cleaned = (alias || "").trim();
    if (!cleaned) {
      throw new Error("Alias requerido.");
    }
    const response = await fetch(
      `${API_BASE_URL}/api/config/emails/${encodeURIComponent(cleaned)}`,
      { method: "DELETE" }
    );
    const result = await response.json().catch(() => null);
    if (!response.ok || !result || result.status === "error") {
      throw new Error((result && result.message) || `HTTP ${response.status}`);
    }
  },



  /** Whether the initial provider-setup screen was already completed/skipped. */
  async getSetupCompleted(): Promise<SetupCompletedResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/setup-completed`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Mark the initial provider-setup screen as completed (or skipped). */
  async markSetupCompleted(): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/setup-completed`, {
      method: "POST",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
  },

  /** List available skills (name + description). */
  async getSkills(): Promise<SkillInfo[]> {
    const response = await fetch(`${API_BASE_URL}/api/config/skills`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.skills || [];
  },

  /** List all available tools (native + external, no MCP unless asked). */
  async getTools(includeMcp = false): Promise<ToolInfo[]> {
    const url = includeMcp
      ? `${API_BASE_URL}/api/config/tools?include_mcp=true`
      : `${API_BASE_URL}/api/config/tools`;
    const response = await fetch(url, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.tools || [];
  },

  /** List available document templates (name + description). */
  async getTemplates(): Promise<TemplateInfo[]> {
    const response = await fetch(`${API_BASE_URL}/api/config/templates`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.templates || [];
  },

  /** Delete a document template by name. */
  async deleteTemplate(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/templates/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** Router selection picked in the sidebar panel + where it comes from. */
  async getRouter(): Promise<{
    status: string;
    selection: { agentes: string[]; tools: string[]; skills: string[]; rag: string[]; templates: string[] };
    source: "db" | "floor";
  }> {
    const response = await fetch(`${API_BASE_URL}/api/config/router`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Save the router selection picked in the sidebar panel. */
  async saveRouter(selection: {
    agentes: string[];
    tools: string[];
    skills: string[];
    rag: string[];
    templates: string[];
  }): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/router`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(selection),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok || (result && result.status === "error")) {
      const detail = result && Array.isArray(result.detail)
        ? result.detail.map((d: { loc?: string[]; msg?: string }) => `${(d.loc || []).join(".")}: ${d.msg || ""}`).join("; ")
        : null;
      throw new Error((result && result.message) || detail || `HTTP ${response.status}`);
    }
  },

  /** Force rebuild of the tools registry and return updated list. */
  async refresh(): Promise<ToolInfo[]> {
    const response = await fetch(`${API_BASE_URL}/api/config/tools/refresh`, {
      method: "POST",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.tools || [];
  },

  /** List available sub-agents. */
  async getAgents(): Promise<AgentInfo[]> {
    const response = await fetch(`${API_BASE_URL}/api/config/agents`, {
      method: "GET",
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return data.agents || [];
  },

  /** List MCP servers with connection status. */
  async getMcp(): Promise<McpListing> {
    const response = await fetch(`${API_BASE_URL}/api/config/mcp`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    const data = await response.json();
    return { servers: data.servers || [], error: data.error || null };
  },

  /** Switch an MCP server on or off (writes mcp.json and rebuilds the tools registry). */
  async setMcpEnabled(label: string, enabled: boolean): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/mcp/${encodeURIComponent(label)}/enabled`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  // ── Delete endpoints ─────────────────────────────────────────────

  /** Delete a skill by name. */
  async deleteSkill(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/skills/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** Delete an external tool by name. */
  async deleteTool(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/tools/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** Delete an agent by name. */
  async deleteAgent(name: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/agents/${encodeURIComponent(name)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** Delete an MCP server by label. */
  async deleteMcp(label: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/mcp/${encodeURIComponent(label)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** List knowledge collections. */
  async listKnowledge(): Promise<string[]> {
    const response = await fetch(`${API_BASE_URL}/api/agent/knowledge`, {
      method: "GET",
    });
    if (!response.ok) {
      return [];
    }
    const data = await response.json();
    return data.collections || [];
  },

  /** Delete a knowledge collection by name. */
  async deleteKnowledge(collection: string): Promise<void> {
    const response = await fetch(
      `${API_BASE_URL}/api/agent/knowledge/${encodeURIComponent(collection)}`,
      { method: "DELETE" }
    );
    if (!response.ok) {
      throw new Error(await errorMessage(response));
    }
  },

  /** Validate workflow YAML without saving (dry-run). */
  async validateWorkflow(yaml: string): Promise<{ ok: boolean; message: string }> {
    const response = await fetch(`${API_BASE_URL}/api/config/workflows/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yaml }),
    });
    const data = await response.json();
    return { ok: data.status === "success", message: data.message || "" };
  },

  /** Save workflow YAML (validated server-side). */
  async saveWorkflow(name: string, yaml: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/workflows/save`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, yaml }),
    });
    const data = await response.json();
    if (!response.ok || data.status === "error") {
      throw new Error(data.message || `HTTP ${response.status}`);
    }
  },

  /** List decision providers (from the decision_catalog table) + current selection. */
  async getDecisionModels(): Promise<DecisionModelsResponse> {
    const response = await fetch(`${API_BASE_URL}/api/config/models/decision`, {
      method: "GET",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Select a decision provider + model (must exist in the decision catalog). */
  async selectDecisionModel(model: string, provider: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/models/decision/select`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model, provider }),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`
      );
    }
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al seleccionar el modelo de decisión");
    }
  },

  /** Get catalog info for a decision model (same layout as chat model info). */
  async getDecisionCapabilities(model: string, provider: string): Promise<{
    status: string;
    found?: boolean;
    context_window: number | null;
    input_limit: number | null;
    output_limit: number | null;
    input_modalities: string[] | null;
    output_modalities: string[] | null;
    cost_input: number | null;
    cost_output: number | null;
  }> {
    const response = await fetch(
      `${API_BASE_URL}/api/config/models/decision/capabilities?model=${encodeURIComponent(model)}&provider=${encodeURIComponent(provider)}`,
      { method: "GET" }
    );
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
    return response.json();
  },

  /** Enable or disable the decision section. */
  async setDecisionEnabled(enabled: boolean): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/config/models/decision/enabled`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(
        (result && result.message) || `HTTP ${response.status}: ${response.statusText}`
      );
    }
    if (result && result.status === "error") {
      throw new Error(result.message || "Error al guardar el estado de decisión");
    }
  },
};

export default configService;
