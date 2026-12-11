import { z } from "zod";
import { config } from "../config.js";

const SourceSchema = z.object({
  article_id: z.string(),
  title: z.string(),
  url: z.string(),
  section_heading: z.string(),
  relevance: z.number(),
  excerpt: z.string(),
});

const QueryResponseSchema = z.object({
  request_id: z.string(),
  answer: z.string(),
  status: z.enum(["answered", "insufficient_evidence"]),
  sources: z.array(SourceSchema),
  images: z.array(z.record(z.unknown())).optional().default([]),
  confidence: z.number(),
  needs_human: z.boolean(),
  escalation_id: z.string().nullable().optional(),
  missing_info: z.string().nullable().optional(),
  model: z.string(),
  latency_ms: z.number(),
  cost_usd: z.number().optional().default(0),
});

export type KnowledgeQueryResult =
  | { ok: true; data: z.infer<typeof QueryResponseSchema> }
  | { ok: false; error: string; statusCode?: number };

export class KnowledgeBrainClient {
  private readonly baseUrl: string;
  private readonly apiKey: string;
  private readonly timeoutMs: number;

  constructor(
    baseUrl: string = config.knowledgeBrainUrl,
    apiKey: string = config.knowledgeBrainApiKey,
    timeoutMs: number = 12000
  ) {
    this.baseUrl = baseUrl.replace(/\/$/, "");
    this.apiKey = apiKey;
    this.timeoutMs = timeoutMs;
  }

  async health(): Promise<{ ok: boolean; status?: string }> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3000);
    try {
      const resp = await fetch(`${this.baseUrl}/health`, { signal: controller.signal });
      if (!resp.ok) return { ok: false };
      const body = (await resp.json()) as { status?: string };
      return { ok: true, status: body.status };
    } catch {
      return { ok: false };
    } finally {
      clearTimeout(timer);
    }
  }

  async query(params: {
    question: string;
    context?: string;
    requestId?: string;
    autoEscalate?: boolean;
  }): Promise<KnowledgeQueryResult> {
    const maxAttempts = 2;
    let lastError = "Knowledge Brain unreachable";

    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      try {
        const resp = await fetch(`${this.baseUrl}/query`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-API-Key": this.apiKey,
            ...(params.requestId ? { "X-Request-ID": params.requestId } : {}),
          },
          body: JSON.stringify({
            question: params.question,
            context: params.context ?? null,
            top_k: 5,
            retrieval_mode: "hybrid",
            auto_escalate: params.autoEscalate ?? true,
          }),
          signal: controller.signal,
        });

        if (resp.status >= 500 && attempt < maxAttempts) {
          lastError = `Knowledge Brain returned HTTP ${resp.status}`;
          await new Promise((r) => setTimeout(r, 400));
          continue;
        }
        if (!resp.ok) {
          return {
            ok: false,
            statusCode: resp.status,
            error: `Knowledge Brain HTTP ${resp.status}`,
          };
        }

        const json = await resp.json();
        const parsed = QueryResponseSchema.safeParse(json);
        if (!parsed.success) {
          return { ok: false, error: "Invalid Knowledge Brain response contract" };
        }
        return { ok: true, data: parsed.data };
      } catch (err) {
        lastError = err instanceof Error ? err.message : String(err);
        if (attempt < maxAttempts) {
          await new Promise((r) => setTimeout(r, 350));
        }
      } finally {
        clearTimeout(timer);
      }
    }

    return { ok: false, error: lastError };
  }

  async createEscalation(params: {
    question: string;
    context?: string;
    reason: string;
    requestId?: string;
  }): Promise<{ ok: boolean; escalationId?: string; error?: string }> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    try {
      const resp = await fetch(`${this.baseUrl}/escalations`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-API-Key": this.apiKey,
          ...(params.requestId ? { "X-Request-ID": params.requestId } : {}),
        },
        body: JSON.stringify({
          question: params.question,
          context: params.context ?? null,
          reason: params.reason,
          retrieved_evidence: [],
        }),
        signal: controller.signal,
      });
      if (!resp.ok) {
        return { ok: false, error: `HTTP ${resp.status}` };
      }
      const data = (await resp.json()) as { escalation_id?: string };
      return { ok: true, escalationId: data.escalation_id };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    } finally {
      clearTimeout(timer);
    }
  }
}
