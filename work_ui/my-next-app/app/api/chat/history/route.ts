import { connection } from "next/server";
import { getRecentChatHistory } from "../../../lib/chat/chat-history";
import { MongoConfigurationError } from "../../../lib/db/mongodb";

export async function GET() {
  await connection();
  try {
    return Response.json({ records: await getRecentChatHistory() }, { headers: { "Cache-Control": "no-store" } });
  } catch (cause) {
    return Response.json({ error: cause instanceof MongoConfigurationError ? cause.message : "저장된 대화를 불러오지 못했어요. 잠시 후 다시 시도해 주세요." }, {
      status: 503, headers: { "Cache-Control": "no-store" },
    });
  }
}
