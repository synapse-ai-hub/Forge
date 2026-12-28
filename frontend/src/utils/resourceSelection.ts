/** What the creators and the scheduled tasks receive from the permission cards. */

/** What the user picked in the permission cards. Everything picked is mandatory for the creator. */
export interface ResourceSelection {
  agentes: string[];
  tools: string[];
  /** Arguments the user filled for each picked tool (tool name → argument → value). */
  toolArgs: Record<string, Record<string, unknown>>;
  skills: string[];
  rag: string[];
  templates: string[];
  /** MCP server labels picked (all-or-nothing: every tool of the server). */
  mcp: string[];
}

/** Nothing picked: the creator decides. */
export const EMPTY_SELECTION: ResourceSelection = {
  agentes: [],
  tools: [],
  toolArgs: {},
  skills: [],
  rag: [],
  templates: [],
  mcp: [],
};

/** Kind of resource a card list can offer. */
export type ResourceKind = "agentes" | "tools" | "skills" | "rag" | "templates" | "mcp";

/**
 * Rebuild the selection from the setup stored with a creator conversation.
 *
 * @param setup - The request the conversation started with.
 * @returns The selection it had (empty where it had none).
 */
export function selectionFromSetup(setup: Record<string, unknown>): ResourceSelection {
  const list = (value: unknown): string[] => (Array.isArray(value) ? (value as string[]) : []);
  const args = setup.tool_args;
  return syncShellTool(syncTaskTool(syncRagTool({
    agentes: list(setup.agentes),
    tools: list(setup.tools),
    toolArgs: args && typeof args === "object" ? (args as ResourceSelection["toolArgs"]) : {},
    skills: list(setup.skills),
    rag: list(setup.rag),
    templates: list(setup.templates),
    mcp: list(setup.mcp),
  })));
}

/**
 * Keep the `rag` tool coupled to the selected collections.
 *
 * Picking at least one RAG collection auto-enables the `rag` tool inside
 * the tools array; with no collections the tool is removed. The tool is
 * never offered in the UI: it follows the collections silently, so the
 * creator (and the runtime) sees it as selected without showing it.
 *
 * @param selection - Current resource selection.
 * @returns A copy with the `rag` tool synced to the collections.
 */
export function syncRagTool(selection: ResourceSelection): ResourceSelection {
  const tools = selection.tools.filter((t) => t !== "rag");
  if (selection.rag.some((c) => c)) tools.push("rag");
  const toolArgs = { ...selection.toolArgs };
  delete toolArgs["rag"];
  return { ...selection, tools, toolArgs };
}

/**
 * Keep the `task` tool coupled to the selected subagents.
 *
 * Picking at least one subagent auto-enables the `task` tool inside
 * the tools array; with no subagents the tool is removed. The tool is
 * never offered in the UI: it follows the agents silently, so the
 * creator (and the runtime) sees it as selected without showing it.
 *
 * @param selection - Current resource selection.
 * @returns A copy with the `task` tool synced to the subagents.
 */
export function syncTaskTool(selection: ResourceSelection): ResourceSelection {
  const tools = selection.tools.filter((t) => t !== "task");
  if (selection.agentes.some((a) => a)) tools.push("task");
  const toolArgs = { ...selection.toolArgs };
  delete toolArgs["task"];
  return { ...selection, tools, toolArgs };
}

/** Skills that a tool locks in: shown blocked in the UI while the tool is picked. */
export const TOOL_LOCKED_SKILLS: Record<string, string[]> = {};

/**
 * Skills locked by the picked tools.
 *
 * Display-only: they are not added to the selection, so the saved
 * selection does not change. Removing the tool unlocks them.
 *
 * @param tools - The picked tool names.
 * @returns The locked skill names (empty when no picked tool locks skills).
 */
export function lockedSkillsForTools(tools: string[]): string[] {
  const locked: string[] = [];
  for (const tool of tools) {
    for (const skill of TOOL_LOCKED_SKILLS[tool] ?? []) {
      if (!locked.includes(skill)) locked.push(skill);
    }
  }
  return locked;
}

/**
 * Skills that also require the `shell` tool: their work cannot be done
 * with the `script` tool alone. While any of them is picked, `shell`
 * activates automatically and stays locked in the UI. To make another
 * skill require shell, add its name here (mirrors SHELL_REQUIRED_SKILLS
 * in the backend skill loader).
 */
export const SHELL_REQUIRED_SKILLS: string[] = ["docx", "pdf", "pptx", "xlsx"];

/**
 * Tools locked by the picked skills.
 *
 * Display-only: they are not added to the selection, so the saved
 * selection does not change. Removing the skill unlocks them.
 *
 * @param skills - The picked skill names.
 * @returns The locked tool names (empty when no picked skill requires shell).
 */
export function lockedToolsForSkills(skills: string[]): string[] {
  return skills.some((s) => SHELL_REQUIRED_SKILLS.includes(s)) ? ["shell"] : [];
}

/**
 * Keep the `shell` tool out of the picked tools while a skill that
 * requires it is active: the runtime activates it automatically and
 * the UI shows it locked, so it cannot be removed by hand. Without
 * such a skill, `shell` is a normal pickable tool.
 *
 * @param selection - Current resource selection.
 * @returns A copy with `shell` removed from the tools when locked.
 */
export function syncShellTool(selection: ResourceSelection): ResourceSelection {
  if (!lockedToolsForSkills(selection.skills).includes("shell")) return selection;
  // Only the picked-tool entry is removed (display lock); any configured
  // shell args are kept so removing the skill restores the manual pick
  // with its args intact. selectionToRequest only sends args for picked
  // tools, so kept args stay inert while shell is locked.
  const tools = selection.tools.filter((t) => t !== "shell");
  return { ...selection, tools };
}

/**
 * Build the fields of a creator request from a selection.
 *
 * @param selection - What the user picked.
 * @returns ``agentes``, ``tools``, ``tool_args``, ``skills`` and ``rag`` of the request.
 */
export function selectionToRequest(selection: ResourceSelection): {
  agentes: string[];
  tools: string[];
  tool_args: ResourceSelection["toolArgs"];
  skills: string[];
  rag: string[];
  templates: string[];
} {
  const toolArgs: ResourceSelection["toolArgs"] = {};
  for (const name of selection.tools) {
    if (selection.toolArgs[name] && Object.keys(selection.toolArgs[name]).length > 0) {
      toolArgs[name] = selection.toolArgs[name];
    }
  }
  return {
    agentes: selection.agentes,
    tools: selection.tools,
    tool_args: toolArgs,
    skills: selection.skills,
    rag: selection.rag,
    templates: selection.templates,
  };
}
