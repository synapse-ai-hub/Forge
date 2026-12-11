import { useEffect, useRef } from "react";
import { AGENT_ITEMS_CHANGED_EVENT } from "../utils/customEvents";

/**
 * Subscribes to the shared agent-items-changed window event filtered by kind.
 *
 * Replaces the duplicated useEffect blocks previously copy-pasted across
 * panels. The callback is stored in a ref so resubscription only happens
 * when `kind` changes; async rejections are logged instead of swallowed.
 *
 * @param kind - Item kind to react to (tool, skill, agent, rag, mcp),
 *   or null to react to any kind.
 * @param onChange - Callback invoked when a matching event arrives.
 */
export function useAgentItemsChanged(kind: string | null, onChange: () => void | Promise<void>): void {
  const callbackRef = useRef(onChange);
  useEffect(() => {
    callbackRef.current = onChange;
  });
  useEffect(() => {
    const listener = (event: Event): void => {
      try {
        if (kind !== null) {
          const detail: unknown = (event as CustomEvent).detail;
          const value =
            detail !== null && typeof detail === "object" && "kind" in detail
              ? (detail as { kind?: unknown }).kind
              : null;
          if (typeof value !== "string" || value !== kind) return;
        }
        const label = kind ?? "any";
        Promise.resolve(callbackRef.current()).catch((err: unknown) => {
          console.error(`Error recargando items '${label}':`, err);
        });
      } catch (err: unknown) {
        console.error("Error procesando evento agent-items-changed:", err);
      }
    };
    window.addEventListener(AGENT_ITEMS_CHANGED_EVENT, listener);
    return () => window.removeEventListener(AGENT_ITEMS_CHANGED_EVENT, listener);
  }, [kind]);
}
