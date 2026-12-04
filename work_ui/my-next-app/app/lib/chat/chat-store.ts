import { createHash, randomUUID } from "node:crypto";
import { getChatDatabase, MongoConfigurationError } from "../db/mongodb";
import { UNKNOWN_REPLY, type ControlReply, type ToolRequest } from "../control/commands";
import type { ChatMessage, ChatRequest } from "./protocol";

export class ChatStorageError extends Error {
  constructor(public readonly status: number, message: string) { super(message); }
}

export type ChatRecord = {
  _id: string;
  title: string;
  sessionId: string;
  fingerprint: string;
  model: string;
  messages: ChatMessage[];
  context: {
    step: string;
    stepNumber: number;
    stopped: boolean;
    completed: boolean;
  };
  status: "queued" | "pending" | "completed" | "failed";
  createdAt: Date;
  updatedAt: Date;
  leaseUntil?: Date;
  attemptId?: string;
  errorStatus?: number;
  robotCommand?: { command: ToolRequest; state: "dispatching" | "resolved"; result?: ControlReply };
};

export async function beginChatRecord(requestId: string, sessionId: string, input: ChatRequest) {
  if (!process.env.MONGODB_URI || !process.env.MONGODB_DB_NAME) {
    throw new ChatStorageError(503, "서버에 MONGODB_URI와 MONGODB_DB_NAME을 설정한 뒤 다시 시작해 주세요.");
  }
  try {
    const collection = (await getChatDatabase()).collection<ChatRecord>("chat");
    const fingerprint = createHash("sha256").update(JSON.stringify({ sessionId, input })).digest("hex");
    const now = new Date();
    const record = await collection.findOneAndUpdate({ _id: requestId }, { $setOnInsert: {
      title: "작업 로봇 llm의 채팅기록",
      sessionId, fingerprint, model: "gpt-4o", messages: [input.messages[input.messages.length - 1]],
      context: {
        step: input.context.title,
        stepNumber: input.context.step,
        stopped: input.context.stopped,
        completed: input.context.completed,
      }, status: "queued", createdAt: now, updatedAt: now,
    } }, { upsert: true, returnDocument: "after" });
    if (!record || record.fingerprint !== fingerprint) throw new ChatStorageError(409, "요청 번호가 다른 대화와 겹쳤어요. 입력 내용을 변경한 뒤 다시 보내 주세요.");
    if (record.status === "completed") {
      const reply = record.messages.find((message) => message.role === "assistant")?.content;
      if (reply) return { text: reply, complete: async (_text: string) => {}, fail: async (_status: number) => {}, dispatch: async (_command: ToolRequest, _send: () => Promise<ControlReply>) => UNKNOWN_REPLY };
    }
    const attemptId = randomUUID();
    const acquired = await collection.updateOne({ _id: requestId, $or: [
      { status: { $in: ["queued", "failed"] } }, { status: "pending", leaseUntil: { $lte: now } },
    ] }, { $set: { status: "pending", attemptId, leaseUntil: new Date(now.getTime() + 90_000), updatedAt: now } });
    if (acquired.modifiedCount !== 1) throw new ChatStorageError(409, "같은 질문을 처리 중이에요. 잠시 후 다시 시도해 주세요.");
    return {
      text: undefined,
      async dispatch(command: ToolRequest, send: () => Promise<ControlReply>): Promise<ControlReply> {
        // 전송 전에 DB에 기록해 서버 재시작 후에도 같은 요청을 자동 재전송하지 않는다.
        const claimed = await collection.updateOne({ _id: requestId, attemptId, "robotCommand": { $exists: false } }, {
          $set: { robotCommand: { command, state: "dispatching" }, updatedAt: new Date(), model: "control" },
        });
        if (claimed.modifiedCount !== 1) {
          const previous = await collection.findOne({ _id: requestId });
          return previous?.robotCommand?.result ?? UNKNOWN_REPLY;
        }
        const result = await send();
        try {
          await collection.updateOne({ _id: requestId, attemptId }, {
            $set: { robotCommand: { command, state: "resolved", result }, updatedAt: new Date() },
          });
        } catch {
          // 접수 여부 미확인 상태를 유지한다. 같은 요청을 다시 실행하지 않는다.
        }
        return result;
      },
      async complete(text: string) {
        try {
          const result = await collection.updateOne({ _id: requestId, attemptId, status: "pending" }, {
            $set: { status: "completed", updatedAt: new Date(), messages: [input.messages[input.messages.length - 1], { role: "assistant", content: text }] },
            $unset: { leaseUntil: "", errorStatus: "" },
          });
          if (result.matchedCount !== 1) throw new Error("Chat attempt changed");
        } catch { throw new ChatStorageError(503, "AI 응답의 DB 저장을 확인하지 못했어요. 같은 질문을 다시 보내 저장 상태를 확인해 주세요."); }
      },
      async fail(status: number) {
        try {
          await collection.updateOne({ _id: requestId, attemptId, status: "pending" }, {
            $set: { status: "failed", errorStatus: status, updatedAt: new Date() }, $unset: { leaseUntil: "" },
          });
        } catch { console.error("[chat:storage] failed to update status"); }
      },
    };
  } catch (cause) {
    if (cause instanceof ChatStorageError) throw cause;
    if (cause instanceof MongoConfigurationError) throw new ChatStorageError(503, cause.message);
    // 오류 원문은 응답에 포함하지 않고 인증 실패 여부만 분류한다.
    if (cause instanceof Error && /auth.*fail|bad auth/i.test(cause.message)) {
      throw new ChatStorageError(503, "MongoDB 사용자 인증에 실패했어요. Atlas Database Access의 DB 사용자명과 비밀번호를 확인하고, 연결 문자열의 비밀번호를 URL 인코딩한 뒤 서버를 다시 시작해 주세요.");
    }
    throw new ChatStorageError(503, "채팅을 MongoDB에 저장하지 못했어요. 연결 문자열, DB 권한과 Atlas 접속 허용 IP를 확인해 주세요.");
  }
}
