import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { PROMPT_REVISIONS, PromptRevision } from "../drafting/prompts.js";
import {
  CustomerEmail,
  DraftOutput,
  EmailCategory,
  HIGH_RISK_CATEGORIES,
} from "../email/types.js";

export type ApprovalOutcome = "pending" | "approved_unedited" | "approved_edited" | "rejected" | "escalated";

export interface AutonomyState {
  category: string;
  consecutiveUneditedCount: number;
  eligibleForAutonomy: boolean;
  autonomyEnabled: boolean;
  safetyBlocked: boolean;
  safetyReason: string | null;
  lastResetReason: string | null;
  updatedAt: string;
}

/**
 * Documented comparison rule for the 20-consecutive-approval threshold:
 * Normalizes line endings and trims trailing spaces per line; any wording,
 * punctuation, or structural change counts as an edit and resets the streak.
 */
export function normalizeForDiff(text: string): string {
  return text
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t]+$/g, ""))
    .join("\n")
    .trim();
}

export function isDraftUnedited(generatedDraft: string, finalSentReply: string): boolean {
  return normalizeForDiff(generatedDraft) === normalizeForDiff(finalSentReply);
}

export function redactPii(text: string): string {
  return text
    .replace(/[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/g, "[REDACTED_EMAIL]")
    .replace(/\b(?:\d[ -]*?){13,16}\b/g, "[REDACTED_CARD]");
}

const ALL_CATEGORIES: EmailCategory[] = [
  "how_to",
  "troubleshooting",
  "project_request",
  "refund_cancellation",
  "complaint",
  "quote_request",
  "follow_up",
];

export class InboxStore {
  private readonly db: DatabaseSync;

  constructor(dbPath: string) {
    fs.mkdirSync(path.dirname(dbPath), { recursive: true });
    this.db = new DatabaseSync(dbPath);
    this.initSchema();
  }

  private initSchema(): void {
    this.db.exec(`
      PRAGMA journal_mode = WAL;

      CREATE TABLE IF NOT EXISTS emails (
        email_id TEXT PRIMARY KEY,
        from_name TEXT NOT NULL,
        from_email TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        thread_context TEXT,
        received_at TEXT NOT NULL,
        expected_category TEXT,
        expected_behavior TEXT,
        expected_article_id TEXT,
        should_escalate INTEGER DEFAULT 0,
        split TEXT DEFAULT 'dev',
        status TEXT NOT NULL DEFAULT 'new'
      );

      CREATE TABLE IF NOT EXISTS interactions (
        interaction_id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL,
        original_email_redacted TEXT NOT NULL,
        predicted_category TEXT NOT NULL,
        retrieved_sources_json TEXT NOT NULL,
        generated_draft TEXT NOT NULL,
        draft_json TEXT NOT NULL,
        human_edited_reply TEXT,
        final_sent_reply TEXT,
        model TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        approval_outcome TEXT NOT NULL DEFAULT 'pending',
        correction_reason TEXT,
        unedited INTEGER DEFAULT 0,
        latency_ms REAL DEFAULT 0,
        cost_usd REAL DEFAULT 0,
        created_at TEXT NOT NULL,
        reviewed_at TEXT
      );

      CREATE TABLE IF NOT EXISTS category_autonomy (
        category TEXT PRIMARY KEY,
        consecutive_unedited_count INTEGER NOT NULL DEFAULT 0,
        eligible_for_autonomy INTEGER NOT NULL DEFAULT 0,
        autonomy_enabled INTEGER NOT NULL DEFAULT 0,
        safety_blocked INTEGER NOT NULL DEFAULT 0,
        safety_reason TEXT,
        last_reset_reason TEXT,
        updated_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS sent_log (
        idempotency_key TEXT PRIMARY KEY,
        interaction_id TEXT NOT NULL,
        email_id TEXT NOT NULL,
        recipient_redacted TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        mode TEXT NOT NULL DEFAULT 'simulated',
        sent_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS prompt_revisions (
        version TEXT PRIMARY KEY,
        problem_statement TEXT NOT NULL,
        instructions TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
      );
    `);

    const now = new Date().toISOString();
    const insertCat = this.db.prepare(`
      INSERT OR IGNORE INTO category_autonomy
      (category, consecutive_unedited_count, eligible_for_autonomy, autonomy_enabled, safety_blocked, safety_reason, updated_at)
      VALUES (?, 0, 0, 0, ?, ?, ?)
    `);
    for (const cat of ALL_CATEGORIES) {
      const blocked = HIGH_RISK_CATEGORIES.has(cat) ? 1 : 0;
      const reason = blocked
        ? `Category '${cat}' carries financial, legal, reputation, or scope commitment risk and always requires human approval.`
        : null;
      insertCat.run(cat, blocked, reason, now);
    }

    const insertPrompt = this.db.prepare(`
      INSERT OR IGNORE INTO prompt_revisions (version, problem_statement, instructions, is_active, created_at)
      VALUES (?, ?, ?, ?, ?)
    `);
    for (const rev of Object.values(PROMPT_REVISIONS)) {
      insertPrompt.run(rev.version, rev.problemStatement, rev.systemPrompt, rev.version === "v2" ? 1 : 0, now);
    }
  }

  seedEmails(emails: CustomerEmail[]): number {
    const stmt = this.db.prepare(`
      INSERT OR IGNORE INTO emails
      (email_id, from_name, from_email, subject, body, thread_context, received_at,
       expected_category, expected_behavior, expected_article_id, should_escalate, split, status)
      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new')
    `);
    let inserted = 0;
    for (const e of emails) {
      const res = stmt.run(
        e.emailId,
        e.fromName,
        e.fromEmail,
        e.subject,
        e.body,
        e.threadContext ?? null,
        e.receivedAt,
        e.expectedCategory ?? null,
        e.expectedBehavior ?? null,
        e.expectedArticleId ?? null,
        e.shouldEscalate ? 1 : 0,
        e.split ?? "dev"
      );
      if (res.changes > 0) inserted++;
    }
    return inserted;
  }

  listEmails(): Array<Record<string, unknown>> {
    return this.db
      .prepare(`
        SELECT e.*, i.interaction_id, i.predicted_category, i.approval_outcome, i.prompt_version, i.model
        FROM emails e
        LEFT JOIN interactions i ON i.interaction_id = (
          SELECT interaction_id FROM interactions
          WHERE email_id = e.email_id
          ORDER BY created_at DESC LIMIT 1
        )
        ORDER BY e.received_at DESC
      `)
      .all() as Array<Record<string, unknown>>;
  }

  getEmail(emailId: string): Record<string, unknown> | undefined {
    return this.db
      .prepare("SELECT * FROM emails WHERE email_id = ?")
      .get(emailId) as Record<string, unknown> | undefined;
  }

  saveInteraction(params: {
    interactionId: string;
    email: CustomerEmail;
    draft: DraftOutput;
    retrievedSources: unknown[];
    model: string;
    promptVersion: string;
    latencyMs: number;
    costUsd: number;
  }): void {
    const now = new Date().toISOString();
    this.db
      .prepare(`
        INSERT INTO interactions
        (interaction_id, email_id, original_email_redacted, predicted_category, retrieved_sources_json,
         generated_draft, draft_json, model, prompt_version, approval_outcome, latency_ms, cost_usd, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
      `)
      .run(
        params.interactionId,
        params.email.emailId,
        redactPii(`Subject: ${params.email.subject}\n\n${params.email.body}`),
        params.draft.emailCategory,
        JSON.stringify(params.retrievedSources),
        params.draft.suggestedReply,
        JSON.stringify(params.draft),
        params.model,
        params.promptVersion,
        params.latencyMs,
        params.costUsd,
        now
      );

    this.db
      .prepare("UPDATE emails SET status = 'drafted' WHERE email_id = ?")
      .run(params.email.emailId);
  }

  getInteraction(interactionId: string): Record<string, unknown> | undefined {
    return this.db
      .prepare("SELECT * FROM interactions WHERE interaction_id = ?")
      .get(interactionId) as Record<string, unknown> | undefined;
  }

  getLatestInteractionForEmail(emailId: string): Record<string, unknown> | undefined {
    return this.db
      .prepare("SELECT * FROM interactions WHERE email_id = ? ORDER BY created_at DESC LIMIT 1")
      .get(emailId) as Record<string, unknown> | undefined;
  }

  recordReview(params: {
    interactionId: string;
    action: "approve" | "edit" | "reject" | "escalate";
    finalReply?: string;
    correctionReason?: string;
    idempotencyKey?: string;
  }): { outcome: ApprovalOutcome; autonomy: AutonomyState; duplicateSendBlocked: boolean } {
    const row = this.getInteraction(params.interactionId);
    if (!row) {
      throw new Error(`Interaction ${params.interactionId} not found`);
    }

    const emailRow = this.getEmail(String(row.email_id));
    const category = String(row.predicted_category) as EmailCategory;
    const generatedDraft = String(row.generated_draft);
    const now = new Date().toISOString();

    let outcome: ApprovalOutcome;
    let finalText = params.finalReply ?? generatedDraft;
    let unedited = false;
    let duplicateSendBlocked = false;

    if (params.action === "reject") {
      outcome = "rejected";
      finalText = params.finalReply || "";
    } else if (params.action === "escalate") {
      outcome = "escalated";
    } else {
      unedited = isDraftUnedited(generatedDraft, finalText);
      outcome = unedited && params.action === "approve" ? "approved_unedited" : "approved_edited";
    }

    this.db
      .prepare(`
        UPDATE interactions
        SET human_edited_reply = ?, final_sent_reply = ?, approval_outcome = ?,
            correction_reason = ?, unedited = ?, reviewed_at = ?
        WHERE interaction_id = ?
      `)
      .run(
        unedited ? null : finalText,
        outcome === "approved_unedited" || outcome === "approved_edited" ? finalText : null,
        outcome,
        params.correctionReason ?? null,
        unedited ? 1 : 0,
        now,
        params.interactionId
      );

    // Simulated delivery with idempotency protection against duplicate sends on retries
    if (outcome === "approved_unedited" || outcome === "approved_edited") {
      const idemKey = params.idempotencyKey || `send-${params.interactionId}`;
      const existingSend = this.db
        .prepare("SELECT idempotency_key FROM sent_log WHERE idempotency_key = ?")
        .get(idemKey);

      if (existingSend) {
        duplicateSendBlocked = true;
      } else {
        this.db
          .prepare(`
            INSERT INTO sent_log (idempotency_key, interaction_id, email_id, recipient_redacted, subject, body, mode, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, 'simulated', ?)
          `)
          .run(
            idemKey,
            params.interactionId,
            String(row.email_id),
            redactPii(String(emailRow?.from_email ?? "customer@example.com")),
            `Re: ${String(emailRow?.subject ?? "Support Request")}`,
            finalText,
            now
          );
      }
      this.db.prepare("UPDATE emails SET status = 'sent' WHERE email_id = ?").run(String(row.email_id));
    } else if (outcome === "escalated") {
      this.db.prepare("UPDATE emails SET status = 'escalated' WHERE email_id = ?").run(String(row.email_id));
    } else {
      this.db.prepare("UPDATE emails SET status = 'rejected' WHERE email_id = ?").run(String(row.email_id));
    }

    const autonomy = this.updateCategoryAutonomy(category, outcome, unedited, params.correctionReason);
    return { outcome, autonomy, duplicateSendBlocked };
  }

  private updateCategoryAutonomy(
    category: EmailCategory,
    outcome: ApprovalOutcome,
    unedited: boolean,
    correctionReason?: string
  ): AutonomyState {
    const current = this.db
      .prepare("SELECT * FROM category_autonomy WHERE category = ?")
      .get(category) as Record<string, unknown>;

    const now = new Date().toISOString();
    const safetyBlocked = Boolean(current.safety_blocked) || HIGH_RISK_CATEGORIES.has(category);
    let count = Number(current.consecutive_unedited_count || 0);
    let eligible = Boolean(current.eligible_for_autonomy);
    let enabled = Boolean(current.autonomy_enabled);
    let resetReason = current.last_reset_reason ? String(current.last_reset_reason) : null;

    if (outcome === "approved_unedited" && unedited) {
      count += 1;
      if (count >= 20 && !safetyBlocked) {
        eligible = true;
      }
    } else {
      count = 0;
      eligible = false;
      enabled = false; // Auto-disable autonomous sending if quality drops or human intervenes
      resetReason = `${outcome}${correctionReason ? `: ${correctionReason}` : ""}`;
    }

    this.db
      .prepare(`
        UPDATE category_autonomy
        SET consecutive_unedited_count = ?, eligible_for_autonomy = ?, autonomy_enabled = ?,
            last_reset_reason = ?, updated_at = ?
        WHERE category = ?
      `)
      .run(count, eligible ? 1 : 0, enabled ? 1 : 0, resetReason, now, category);

    return {
      category,
      consecutiveUneditedCount: count,
      eligibleForAutonomy: eligible,
      autonomyEnabled: enabled,
      safetyBlocked,
      safetyReason: current.safety_reason ? String(current.safety_reason) : null,
      lastResetReason: resetReason,
      updatedAt: now,
    };
  }

  toggleCategoryAutonomy(category: EmailCategory, enabled: boolean): AutonomyState {
    const row = this.db
      .prepare("SELECT * FROM category_autonomy WHERE category = ?")
      .get(category) as Record<string, unknown> | undefined;
    if (!row) throw new Error(`Unknown category: ${category}`);
    if (Boolean(row.safety_blocked) || HIGH_RISK_CATEGORIES.has(category)) {
      throw new Error(`Safety policy prohibits autonomous sending for '${category}'`);
    }
    if (enabled && !Boolean(row.eligible_for_autonomy)) {
      throw new Error(
        `Category '${category}' requires 20 consecutive unedited approvals before enabling autonomy (currently ${row.consecutive_unedited_count}/20).`
      );
    }
    const now = new Date().toISOString();
    this.db
      .prepare("UPDATE category_autonomy SET autonomy_enabled = ?, updated_at = ? WHERE category = ?")
      .run(enabled ? 1 : 0, now, category);
    return this.getAutonomyStates().find((s) => s.category === category)!;
  }

  getAutonomyStates(): AutonomyState[] {
    const rows = this.db
      .prepare("SELECT * FROM category_autonomy ORDER BY category ASC")
      .all() as Array<Record<string, unknown>>;
    return rows.map((r) => ({
      category: String(r.category),
      consecutiveUneditedCount: Number(r.consecutive_unedited_count),
      eligibleForAutonomy: Boolean(r.eligible_for_autonomy),
      autonomyEnabled: Boolean(r.autonomy_enabled),
      safetyBlocked: Boolean(r.safety_blocked),
      safetyReason: r.safety_reason ? String(r.safety_reason) : null,
      lastResetReason: r.last_reset_reason ? String(r.last_reset_reason) : null,
      updatedAt: String(r.updated_at),
    }));
  }

  listFeedbackHistory(limit: number = 50): Array<Record<string, unknown>> {
    return this.db
      .prepare("SELECT * FROM interactions ORDER BY created_at DESC LIMIT ?")
      .all(limit) as Array<Record<string, unknown>>;
  }

  listSentLog(limit: number = 50): Array<Record<string, unknown>> {
    return this.db
      .prepare("SELECT * FROM sent_log ORDER BY sent_at DESC LIMIT ?")
      .all(limit) as Array<Record<string, unknown>>;
  }

  listPromptRevisions(): Array<PromptRevision & { isActive: boolean; createdAt: string }> {
    const rows = this.db
      .prepare("SELECT * FROM prompt_revisions ORDER BY created_at ASC, version ASC")
      .all() as Array<Record<string, unknown>>;
    return rows.map((r) => ({
      version: String(r.version),
      problemStatement: String(r.problem_statement),
      systemPrompt: String(r.instructions),
      isActive: Boolean(r.is_active),
      createdAt: String(r.created_at),
    }));
  }

  getActivePromptRevision(): PromptRevision {
    const row = this.db
      .prepare("SELECT * FROM prompt_revisions WHERE is_active = 1 LIMIT 1")
      .get() as Record<string, unknown> | undefined;
    if (!row) return PROMPT_REVISIONS.v2;
    return {
      version: String(row.version),
      problemStatement: String(row.problem_statement),
      systemPrompt: String(row.instructions),
    };
  }

  getPromptRevisionByVersion(version: string): PromptRevision | undefined {
    const row = this.db
      .prepare("SELECT * FROM prompt_revisions WHERE version = ?")
      .get(version) as Record<string, unknown> | undefined;
    if (!row) return undefined;
    return {
      version: String(row.version),
      problemStatement: String(row.problem_statement),
      systemPrompt: String(row.instructions),
    };
  }

  setActivePromptVersion(version: string): PromptRevision {
    const rev = this.getPromptRevisionByVersion(version);
    if (!rev) throw new Error(`Unknown prompt version: ${version}`);
    this.db.prepare("UPDATE prompt_revisions SET is_active = 0").run();
    this.db.prepare("UPDATE prompt_revisions SET is_active = 1 WHERE version = ?").run(version);
    return rev;
  }

  saveLearnedPromptRevision(problemStatement: string, systemPrompt: string): PromptRevision & { isActive: boolean; createdAt: string } {
    const existing = this.listPromptRevisions();
    const maxNum = existing.reduce((acc, r) => {
      const m = /^v(\d+)$/.exec(r.version);
      return m ? Math.max(acc, Number(m[1])) : acc;
    }, 2);
    const nextVersion = `v${maxNum + 1}`;
    const now = new Date().toISOString();

    this.db.prepare("UPDATE prompt_revisions SET is_active = 0").run();
    this.db
      .prepare(`
        INSERT INTO prompt_revisions (version, problem_statement, instructions, is_active, created_at)
        VALUES (?, ?, ?, 1, ?)
      `)
      .run(nextVersion, problemStatement, systemPrompt, now);

    return {
      version: nextVersion,
      problemStatement,
      systemPrompt,
      isActive: true,
      createdAt: now,
    };
  }

  close(): void {
    this.db.close();
  }
}
