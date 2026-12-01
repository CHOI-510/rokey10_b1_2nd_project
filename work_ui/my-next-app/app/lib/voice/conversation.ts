export const SILENCE_MS = 5_000;
export const WAKE_WORD = /(?:하이[\s,.!?]*로키|hi[\s,.!?]*rokey)/iu;
export type EndReason = "silence" | "manual" | "error";
export type Conversation = {
  id: string;
  startedAt: string;
  endedAt: string;
  transcript: string;
  wakeWord: string;
  reason: EndReason;
};

// Returns only the words after the wake phrase, including same-utterance commands.
export function detectWakeWord(text: string) {
  const match = WAKE_WORD.exec(text);
  return match ? { wakeWord: match[0], command: text.slice(match.index + match[0].length).replace(/^[\s,.!?]+/, "").trim() } : null;
}
