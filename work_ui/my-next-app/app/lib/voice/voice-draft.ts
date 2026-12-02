export type VoiceDraftCursor = { conversationId: string | null; transcript: string };

// Whisper returns the accumulated transcript. Append only new words so keyboard
// edits remain intact and already-sent speech is never inserted a second time.
export function consumeVoiceTranscript(previous: VoiceDraftCursor, next: VoiceDraftCursor) {
  const baseline = previous.conversationId === next.conversationId ? previous.transcript : "";
  const addition = next.conversationId
    ? (next.transcript.startsWith(baseline) ? next.transcript.slice(baseline.length) : next.transcript).trim()
    : "";
  return { cursor: next, addition };
}

export function appendVoiceDraft(draft: string, addition: string, maxLength: number) {
  if (!addition) return draft;
  const separator = draft && !/\s$/.test(draft) ? " " : "";
  return `${draft}${separator}${addition}`.slice(0, maxLength);
}

export type VoiceInputUpdate = { id: number; text: string };

// Collect at the recognition callback, not after a React render. Automatic
// re-arming may reset the visible transcript in the very same render batch.
export function createVoiceInputBuffer() {
  let cursor: VoiceDraftCursor = { conversationId: null, transcript: "" };
  let sequence = 0;
  return {
    capture(next: VoiceDraftCursor): VoiceInputUpdate | null {
      const result = consumeVoiceTranscript(cursor, next);
      cursor = result.cursor;
      return result.addition ? { id: ++sequence, text: result.addition } : null;
    },
  };
}
