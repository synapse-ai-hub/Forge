import { useCallback, useEffect, useRef, useState } from "react";
import feedbackService, {
  type FeedbackType,
  type SessionFeedback,
} from "../services/feedbackService";
import { FEEDBACK_UPDATED_EVENT } from "../utils/customEvents";

/**
 * Thumbs up / down of the answers of a session, keyed by turn number.
 *
 * Loads the session's feedback when the session changes. `vote` saves the
 * feedback right away in the UI and rolls it back if the backend fails;
 * clicking the same thumb again removes it.
 */
export function useSessionFeedback(sessionId: string | null) {
  const [feedback, setFeedback] = useState<SessionFeedback>({});

  useEffect(() => {
    setFeedback({});
    if (!sessionId) return;
    let cancelled = false;
    feedbackService
      .getSessionFeedback(sessionId)
      .then((data) => {
        if (!cancelled) setFeedback(data);
      })
      .catch((err) => console.error("Error cargando feedback:", err));
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  useEffect(() => {
    if (!sessionId) return;
    const onFeedbackUpdated = (event: Event): void => {
      try {
        const detail = (event as CustomEvent).detail as {
          session_id?: string | null;
          turn?: number;
          feedback_type?: FeedbackType;
        } | null;
        if (!detail || detail.session_id !== sessionId) return;
        if (typeof detail.turn !== "number") return;
        if (detail.feedback_type !== "up" && detail.feedback_type !== "down") return;
        const turn = detail.turn;
        const type = detail.feedback_type;
        setFeedback((prev) => ({ ...prev, [turn]: type }));
      } catch {
        return;
      }
    };
    window.addEventListener(FEEDBACK_UPDATED_EVENT, onFeedbackUpdated);
    return () => window.removeEventListener(FEEDBACK_UPDATED_EVENT, onFeedbackUpdated);
  }, [sessionId]);

  const vote = useCallback(
    async (turn: number, type: FeedbackType) => {
      if (!sessionId) return;
      const previous = feedback[turn];
      const next = previous === type ? undefined : type;
      const apply = (value: FeedbackType | undefined) =>
        setFeedback((prev) => {
          const updated = { ...prev };
          if (value) updated[turn] = value;
          else delete updated[turn];
          return updated;
        });

      apply(next);
      try {
        if (next) await feedbackService.setFeedback(sessionId, turn, next);
        else await feedbackService.clearFeedback(sessionId, turn);
      } catch (err) {
        console.error("Error guardando feedback:", err);
        apply(previous);
      }
    },
    [sessionId, feedback],
  );

  const sessionIdRef = useRef(sessionId);
  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  /** Refetch the session feedback (e.g. after a turn deletion renumbers turns). */
  const reload = useCallback(async (): Promise<void> => {
    if (!sessionId) return;
    const requested = sessionId;
    try {
      const data = await feedbackService.getSessionFeedback(requested);
      // A session switch during the fetch must not be overwritten.
      if (sessionIdRef.current === requested) setFeedback(data);
    } catch (err) {
      console.error("Error recargando feedback:", err);
    }
  }, [sessionId]);

  return { feedback, vote, reload };
}
