import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const TASK2_DIR = path.resolve(__dirname, "..");
export const ROOT_DIR = path.resolve(TASK2_DIR, "..");

dotenv.config({ path: path.join(ROOT_DIR, ".env") });
dotenv.config({ path: path.join(TASK2_DIR, ".env") });

export const config = {
  port: Number(process.env.TASK2_PORT || 8002),
  anthropicApiKey: process.env.ANTHROPIC_API_KEY || "",
  offlineMode: process.env.OFFLINE_MODE === "true",
  primaryModel: process.env.CLAUDE_PRIMARY_MODEL || "claude-sonnet-5-5",
  fastModel: process.env.CLAUDE_FAST_MODEL || "claude-haiku-5-5",
  knowledgeBrainUrl: (process.env.KNOWLEDGE_BRAIN_URL || "http://localhost:8001").replace(/\/$/, ""),
  knowledgeBrainApiKey: process.env.KNOWLEDGE_BRAIN_API_KEY || "local-dev-token",
  dbPath: process.env.TASK2_DB_PATH || path.join(TASK2_DIR, "data", "inbox.db"),
  emailsSeedPath: path.join(TASK2_DIR, "data", "emails_50.json"),
  activePromptVersion: process.env.INBOX_PROMPT_VERSION || "v2",
};

export const MODEL_PRICING_PER_MTOK: Record<string, [number, number]> = {
  "claude-sonnet-5-5": [2.0, 10.0],
  "claude-haiku-5-5": [0.1, 0.5],
  "claude-opus-5-5": [4.0, 20.0],
  "claude-sonnet-4-5": [3.0, 15.0],
  "claude-haiku-4-5": [0.8, 4.0],
};

export function estimateCostUsd(model: string, inputTokens: number, outputTokens: number): number {
  const [inRate, outRate] = MODEL_PRICING_PER_MTOK[model] ?? [2.0, 10.0];
  return Number((((inputTokens * inRate) + (outputTokens * outRate)) / 1_000_000).toFixed(6));
}
