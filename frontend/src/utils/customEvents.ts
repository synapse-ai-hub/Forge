/**
 * Shared names for window CustomEvents and Telegram remote-control commands.
 *
 * Centralizes the string literals previously scattered across App.tsx and the
 * panels so a rename breaks at compile time instead of silently at runtime.
 */

/** Window event: an agent item (tool/skill/agent/rag/mcp) was created or changed. */
export const AGENT_ITEMS_CHANGED_EVENT = "agent-items-changed";

/** Window event: per-turn feedback changed (detail: session_id, turn, feedback_type). */
export const FEEDBACK_UPDATED_EVENT = "feedback-updated";

/** Window event: billing/spend data changed. */
export const BILLING_UPDATED_EVENT = "billing-updated";

/** Window event: the active model changed (detail: model, provider, source). */
export const MODEL_CHANGED_EVENT = "model-changed";

/** Window event: a workflow run changed state (detail: run payload). */
export const WORKFLOW_RUN_EVENT = "workflow-run";

/** Telegram `telegram_command` names handled by the App event bridge. */
export const TELEGRAM_COMMANDS = {
  nueva: "nueva",
  detener: "detener",
  usar: "usar",
  borrar: "borrar",
  renombrar: "renombrar",
  recursos: "recursos",
  agente: "agente",
  limite: "limite",
  resumen: "resumen",
  modelo: "modelo",
  proveedor: "proveedor",
  parametros: "parametros",
  facturacion: "facturacion",
  notificaciones: "notificaciones",
  feedback: "feedback",
  crear: "crear",
  mcp: "mcp",
  verbose: "verbose",
} as const;

/** A Telegram remote-control command name. */
export type TelegramCommand = (typeof TELEGRAM_COMMANDS)[keyof typeof TELEGRAM_COMMANDS];
