import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import cors from "cors";
import express from "express";
import { z } from "zod";
import { config } from "./config.js";
import { generateEmailDraft, synthesizePromptFromFeedback } from "./drafting/drafter.js";
import { CustomerEmailSchema, EmailCategorySchema } from "./email/types.js";
import { InboxStore } from "./feedback/store.js";
import { KnowledgeBrainClient } from "./knowledge-client/client.js";

export function createApp(options?: { dbPath?: string; knowledgeClient?: KnowledgeBrainClient }) {
  const app = express();
  app.use(cors());
  app.use(express.json({ limit: "1mb" }));

  const store = new InboxStore(options?.dbPath || config.dbPath);
  const kbClient = options?.knowledgeClient || new KnowledgeBrainClient();

  if (fs.existsSync(config.emailsSeedPath)) {
    const raw = JSON.parse(fs.readFileSync(config.emailsSeedPath, "utf-8"));
    const emails = z.array(CustomerEmailSchema).parse(raw);
    store.seedEmails(emails);
  }

  app.get("/health", async (_req, res) => {
    const kbHealth = await kbClient.health();
    const emails = store.listEmails();
    const activeRev = store.getActivePromptRevision();
    res.json({
      status: "ok",
      service: "task2-inbox-agent",
      knowledge_brain_reachable: kbHealth.ok,
      email_count: emails.length,
      active_prompt_version: activeRev.version,
      anthropic_configured: Boolean(
        config.anthropicApiKey && config.anthropicApiKey !== "your-anthropic-api-key-here"
      ),
    });
  });

  app.get("/emails", (_req, res) => {
    res.json(store.listEmails());
  });

  app.get("/emails/:emailId", (req, res) => {
    const email = store.getEmail(req.params.emailId);
    if (!email) {
      res.status(404).json({ detail: "Email not found" });
      return;
    }
    const latestInteraction = store.getLatestInteractionForEmail(req.params.emailId);
    res.json({ email, latestInteraction: latestInteraction ?? null });
  });

  app.post("/emails/:emailId/draft", async (req, res) => {
    const row = store.getEmail(req.params.emailId);
    if (!row) {
      res.status(404).json({ detail: "Email not found" });
      return;
    }

    const email = CustomerEmailSchema.parse({
      emailId: row.email_id,
      fromName: row.from_name,
      fromEmail: row.from_email,
      subject: row.subject,
      body: row.body,
      receivedAt: row.received_at,
      threadContext: row.thread_context ? String(row.thread_context) : undefined,
    });

    const bodySchema = z.object({
      model: z.string().optional(),
      promptVersion: z.string().optional(),
    });
    const opts = bodySchema.parse(req.body ?? {});
    const requestId = `inbox-${crypto.randomUUID().slice(0, 8)}`;

    try {
      const promptRevision = opts.promptVersion
        ? store.getPromptRevisionByVersion(opts.promptVersion)
        : store.getActivePromptRevision();
      const result = await generateEmailDraft({
        email,
        knowledgeClient: kbClient,
        model: opts.model,
        promptVersion: promptRevision?.version ?? opts.promptVersion,
        promptRevision,
        requestId,
      });

      const interactionId = `int-${crypto.randomUUID().slice(0, 8)}`;
      store.saveInteraction({
        interactionId,
        email,
        draft: result.draft,
        retrievedSources: result.retrievedSources,
        model: result.modelUsed,
        promptVersion: result.promptVersion,
        latencyMs: result.latencyMs,
        costUsd: result.costUsd,
      });

      res.json({
        interactionId,
        requestId,
        ...result,
      });
    } catch (err) {
      res.status(502).json({
        detail: `Draft generation failed: ${err instanceof Error ? err.message : String(err)}`,
      });
    }
  });

  app.post("/interactions/:interactionId/review", (req, res) => {
    const schema = z.object({
      action: z.enum(["approve", "edit", "reject", "escalate"]),
      finalReply: z.string().optional(),
      correctionReason: z.string().optional(),
      idempotencyKey: z.string().optional(),
    });

    const parsed = schema.safeParse(req.body);
    if (!parsed.success) {
      res.status(400).json({ detail: parsed.error.flatten() });
      return;
    }

    try {
      const result = store.recordReview({
        interactionId: req.params.interactionId,
        ...parsed.data,
      });
      res.json(result);
    } catch (err) {
      res.status(404).json({ detail: err instanceof Error ? err.message : String(err) });
    }
  });

  app.get("/autonomy", (_req, res) => {
    res.json(store.getAutonomyStates());
  });

  app.post("/autonomy/:category/toggle", (req, res) => {
    const catResult = EmailCategorySchema.safeParse(req.params.category);
    const bodyResult = z.object({ enabled: z.boolean() }).safeParse(req.body);
    if (!catResult.success || !bodyResult.success) {
      res.status(400).json({ detail: "Invalid category or enabled flag" });
      return;
    }
    try {
      const state = store.toggleCategoryAutonomy(catResult.data, bodyResult.data.enabled);
      res.json(state);
    } catch (err) {
      res.status(409).json({ detail: err instanceof Error ? err.message : String(err) });
    }
  });

  app.get("/feedback", (req, res) => {
    const limit = Number(req.query.limit || 50);
    res.json(store.listFeedbackHistory(limit));
  });

  app.get("/sent-log", (req, res) => {
    const limit = Number(req.query.limit || 50);
    res.json(store.listSentLog(limit));
  });

  app.get("/prompts", (_req, res) => {
    const active = store.getActivePromptRevision();
    res.json({
      activeVersion: active.version,
      revisions: store.listPromptRevisions(),
    });
  });

  app.post("/prompts/active", (req, res) => {
    const parsed = z.object({ version: z.string() }).safeParse(req.body);
    if (!parsed.success) {
      res.status(400).json({ detail: "Missing version" });
      return;
    }
    try {
      const active = store.setActivePromptVersion(parsed.data.version);
      res.json({ activeVersion: active.version });
    } catch (err) {
      res.status(404).json({ detail: err instanceof Error ? err.message : String(err) });
    }
  });

  app.post("/prompts/learn", async (_req, res) => {
    try {
      const currentPrompt = store.getActivePromptRevision();
      const feedbackRows = store.listFeedbackHistory(50);
      const learned = await synthesizePromptFromFeedback({ currentPrompt, feedbackRows });
      const created = store.saveLearnedPromptRevision(learned.problemStatement, learned.systemPrompt);
      res.json({
        created,
        basedOnCount: learned.basedOnCount,
      });
    } catch (err) {
      res.status(400).json({ detail: err instanceof Error ? err.message : String(err) });
    }
  });

  return { app, store };
}

const isMain =
  Boolean(process.argv[1]) &&
  path.resolve(fileURLToPath(import.meta.url)).toLowerCase() ===
    path.resolve(process.argv[1]).toLowerCase();

if (isMain) {
  const { app } = createApp();
  app.listen(config.port, () => {
    console.log(`Task 2 Inbox Agent listening on http://localhost:${config.port}`);
  });
}
