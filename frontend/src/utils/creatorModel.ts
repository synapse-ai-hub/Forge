export interface CreatorSessionModel {
  model: string | null;
  provider: string | null;
}

/**
 * Read the session model passed when a creator page is opened from the chat.
 *
 * @returns The inherited model and provider, or null values when no session
 * model was supplied.
 */
export function readCreatorSessionModel(): CreatorSessionModel {
  const searchParams = new URLSearchParams(window.location.search);
  return {
    model: searchParams.get("session_model")?.trim() || null,
    provider: searchParams.get("session_provider")?.trim() || null,
  };
}
