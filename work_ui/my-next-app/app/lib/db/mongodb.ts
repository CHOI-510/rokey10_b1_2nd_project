import { MongoClient } from "mongodb";

export class MongoConfigurationError extends Error {}

export function validateMongoConfiguration(uri: string | undefined, name: string | undefined) {
  if (!uri || !name) throw new MongoConfigurationError("서버에 MONGODB_URI와 MONGODB_DB_NAME을 설정한 뒤 다시 시작해 주세요.");
  if (/[<>]/.test(uri)) throw new MongoConfigurationError("MONGODB_URI에 <...> 자리표시자가 남아 있어요. Atlas DB 사용자의 실제 비밀번호와 연결 정보를 넣고 서버를 다시 시작해 주세요.");
  if (!/^mongodb(?:\+srv)?:\/\//.test(uri)) throw new MongoConfigurationError("MONGODB_URI에는 Atlas 웹페이지 주소가 아닌 mongodb+srv:// 또는 mongodb:// 연결 문자열을 넣어 주세요.");
}

// Server only: never import this module from client components.
const shared = globalThis as typeof globalThis & { chatMongo?: { uri: string; connection: Promise<MongoClient> } };

export async function getChatDatabase() {
  const uri = process.env.MONGODB_URI;
  const name = process.env.MONGODB_DB_NAME;
  validateMongoConfiguration(uri, name);
  if (!uri || !name) throw new MongoConfigurationError("MongoDB 연결 설정을 확인해 주세요.");
  if (!shared.chatMongo || shared.chatMongo.uri !== uri) {
    const client = new MongoClient(uri, {
      serverSelectionTimeoutMS: 5000,
      connectTimeoutMS: 5000,
      socketTimeoutMS: 7000,
      waitQueueTimeoutMS: 5000,
      maxPoolSize: 5,
    });
    const entry = { uri, connection: client.connect() };
    shared.chatMongo = entry;
    entry.connection.catch(() => {
      if (shared.chatMongo === entry) shared.chatMongo = undefined;
      void client.close().catch(() => {});
    });
  }
  return (await shared.chatMongo.connection).db(name);
}
