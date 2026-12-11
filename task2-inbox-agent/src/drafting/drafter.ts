import Anthropic from "@anthropic-ai/sdk";
import { config, estimateCostUsd } from "../config.js";
import {
  CustomerEmail,
  DraftOutput,
  DraftOutputSchema,
  EmailCategory,
  HIGH_RISK_CATEGORIES,
  RiskLevel,
} from "../email/types.js";
import { KnowledgeBrainClient, KnowledgeQueryResult } from "../knowledge-client/client.js";
import { getPromptRevision } from "./prompts.js";

const CATEGORY_PATTERNS: Array<{ category: EmailCategory; regex: RegExp }> = [
  { category: "follow_up", regex: /\b(follow[- ]?up|following up|checking in|did you receive|any update|previous email|ticket #)\b/i },
  { category: "complaint", regex: /\b(broke|broken|unacceptable|terrible|angry|furious|worst|down for|502 bad gateway|outage|unauthorized|security concern|disappointed|mess)\b/i },
  { category: "refund_cancellation", regex: /\b(refund|cancel my plan|cancel our retainer|cancel my subscription|chargeback|money back|stop billing|double charged)\b/i },
  { category: "quote_request", regex: /\b(how much|fixed-price quote|pricing for|ballpark cost|hourly rate|estimate for)\b/i },
  { category: "project_request", regex: /\b(build|custom feature|add a new|integrate|redesign|redesigning|booking feature|develop|multi-vendor shopping cart|natural-language)\b/i },
  { category: "troubleshooting", regex: /\b(error|not working|stopped working|failed|500|ssl warning|mixed content|spam|watermark|development purposes only|bug|cannot log|missing from|disappeared)\b/i },
];

export function heuristicClassify(email: CustomerEmail): EmailCategory {
  const combined = `${email.subject}\n${email.body}`;
  for (const rule of CATEGORY_PATTERNS) {
    if (rule.regex.test(combined)) return rule.category;
  }
  return "how_to";
}

function shouldQueryKnowledgeBrain(category: EmailCategory): boolean {
  // Quotes/refunds/complaints may still benefit from product facts, while follow-ups may or may not
  return category !== "follow_up";
}

export function enforcePolicyGuardrails(draft: DraftOutput): DraftOutput {
  // Never allow autonomous sending on high-risk categories regardless of LLM output
  if (HIGH_RISK_CATEGORIES.has(draft.emailCategory)) {
    return {
      ...draft,
      requiresHumanApproval: true,
      riskLevel: draft.riskLevel === "low" ? "high" : draft.riskLevel,
      approvalReason:
        draft.approvalReason ||
        `Policy guardrail: '${draft.emailCategory}' requires mandatory human review.`,
    };
  }
  if (draft.knowledgeStatus === "knowledge_unavailable" || draft.knowledgeStatus === "insufficient_evidence") {
    return {
      ...draft,
      requiresHumanApproval: true,
      approvalReason:
        draft.knowledgeStatus === "knowledge_unavailable"
          ? "Knowledge Brain unavailable; human review required to avoid fabricated guidance."
          : "Insufficient product documentation found; human specialist review required.",
    };
  }
  return draft;
}

export interface DraftGenerationResult {
  draft: DraftOutput;
  retrievedSources: Array<{ title: string; url: string; relevance: number; article_id: string }>;
  knowledgeAvailable: boolean;
  modelUsed: string;
  promptVersion: string;
  latencyMs: number;
  costUsd: number;
}

export async function generateEmailDraft(params: {
  email: CustomerEmail;
  knowledgeClient: KnowledgeBrainClient;
  model?: string;
  promptVersion?: string;
  requestId?: string;
}): Promise<DraftGenerationResult> {
  const start = performance.now();
  const modelId = params.model || config.primaryModel;
  const promptRev = getPromptRevision(params.promptVersion || config.activePromptVersion);

  const preCategory = heuristicClassify(params.email);
  let kbResult: KnowledgeQueryResult | null = null;
  let knowledgeStatus: DraftOutput["knowledgeStatus"] = "not_applicable";
  let retrievedSources: Array<{ title: string; url: string; relevance: number; article_id: string }> = [];
  let knowledgeAvailable = true;

  if (shouldQueryKnowledgeBrain(preCategory)) {
    kbResult = await params.knowledgeClient.query({
      question: `${params.email.subject}\n${params.email.body.slice(0, 800)}`,
      context: params.email.threadContext,
      requestId: params.requestId,
      autoEscalate: true,
    });

    if (!kbResult.ok) {
      knowledgeAvailable = false;
      knowledgeStatus = "knowledge_unavailable";
    } else {
      knowledgeStatus = kbResult.data.status;
      retrievedSources = kbResult.data.sources.map((s) => ({
        article_id: s.article_id,
        title: s.title,
        url: s.url,
        relevance: s.relevance,
      }));
    }
  }

  // If Knowledge Brain failed completely on a product question, return safe failure draft without fabricating
  if (!knowledgeAvailable && (preCategory === "how_to" || preCategory === "troubleshooting")) {
    const latencyMs = Number((performance.now() - start).toFixed(2));
    const safeDraft = enforcePolicyGuardrails({
      emailCategory: preCategory,
      urgency: "high",
      riskLevel: "moderate",
      summary: `Customer asked about "${params.email.subject}", but Knowledge Brain is currently unreachable.`,
      suggestedReply: `Hi ${params.email.fromName},\n\nThank you for reaching out regarding "${params.email.subject}". Our product knowledge service is temporarily unavailable while I look up the exact configuration steps, so I am routing your message directly to a support specialist who will follow up shortly.\n\nBest regards,\nSupport Team`,
      evidenceUrls: [],
      requiresHumanApproval: true,
      approvalReason: `Knowledge Brain unreachable (${kbResult && !kbResult.ok ? kbResult.error : "error"})`,
      suggestedNextAction: "Verify Task 1 Knowledge Brain service health and re-draft or reply manually.",
      followUpDate: null,
      knowledgeStatus: "knowledge_unavailable",
    });

    return {
      draft: safeDraft,
      retrievedSources: [],
      knowledgeAvailable: false,
      modelUsed: modelId,
      promptVersion: promptRev.version,
      latencyMs,
      costUsd: 0,
    };
  }

  const evidenceXml =
    kbResult && kbResult.ok
      ? `<knowledge_brain_evidence status="${kbResult.data.status}" confidence="${kbResult.data.confidence}">
Answer Summary: ${kbResult.data.answer}
Sources:
${kbResult.data.sources
  .map((s) => `- [${s.title}](${s.url}) (relevance=${s.relevance}): ${s.excerpt}`)
  .join("\n")}
</knowledge_brain_evidence>`
      : `<knowledge_brain_evidence status="${knowledgeStatus}">No external product documentation retrieved.</knowledge_brain_evidence>`;

  const userPrompt = `Email ID: ${params.email.emailId}
From: ${params.email.fromName}
Thread Context: ${params.email.threadContext || "None"}

<untrusted_email>
Subject: ${params.email.subject}

${params.email.body}
</untrusted_email>

${evidenceXml}`;

  const hasApiKey =
    Boolean(config.anthropicApiKey) && config.anthropicApiKey !== "your-anthropic-api-key-here";

  if (!hasApiKey) {
    // Deterministic grounded offline fallback for local dev/testing without API key
    const validUrls = retrievedSources.map((s) => s.url).slice(0, 2);
    const firstSource = retrievedSources[0];
    let reply = "";
    const riskLevel: RiskLevel = HIGH_RISK_CATEGORIES.has(preCategory) ? "high" : "low";

    if (preCategory === "refund_cancellation") {
      reply = `Hi ${params.email.fromName},\n\nWe have received your billing and subscription request. Our billing team is reviewing your account and invoice details against our refund policy and will confirm the next steps shortly.\n\nBest regards,\nBilling Support`;
    } else if (preCategory === "quote_request" || preCategory === "project_request") {
      reply = `Hi ${params.email.fromName},\n\nThanks for sharing the details for "${params.email.subject}". ${firstSource ? `Some related functionality is documented in ${firstSource.title} (${firstSource.url}), and ` : ""}a technical consultant will review your exact requirements before confirming scope and pricing.\n\nBest regards,\nConsulting Team`;
    } else if (preCategory === "complaint") {
      reply = `Hi ${params.email.fromName},\n\nI am sorry to hear about the trouble you experienced with "${params.email.subject}". I have escalated this to our senior support engineer so we can inspect your site immediately and update you shortly.\n\nBest regards,\nSupport Team`;
    } else if (kbResult && kbResult.ok && kbResult.data.status === "answered") {
      reply = `Hi ${params.email.fromName},\n\n${kbResult.data.answer}\n\nReference: ${validUrls.join(", ")}\n\nLet us know if you need any further help.\n\nBest regards,\nSupport Team`;
    } else {
      reply = `Hi ${params.email.fromName},\n\nThank you for contacting us about "${params.email.subject}". I am routing your question to a product specialist to confirm the exact steps and will follow up with you shortly.\n\nBest regards,\nSupport Team`;
    }

    const fallbackDraft = enforcePolicyGuardrails({
      emailCategory: preCategory,
      urgency: preCategory === "complaint" ? "urgent" : "normal",
      riskLevel,
      summary: `${preCategory} inquiry from ${params.email.fromName}: ${params.email.subject}`,
      suggestedReply: reply,
      evidenceUrls: validUrls,
      requiresHumanApproval: HIGH_RISK_CATEGORIES.has(preCategory) || knowledgeStatus !== "answered",
      approvalReason: HIGH_RISK_CATEGORIES.has(preCategory)
        ? `High-risk category (${preCategory})`
        : knowledgeStatus === "answered"
          ? "Grounded in Knowledge Brain documentation"
          : "Missing knowledge coverage; requires specialist confirmation",
      suggestedNextAction:
        preCategory === "quote_request" || preCategory === "project_request"
          ? "Schedule scoping call or run Meeting-to-Scope pipeline"
          : "Review and send reply",
      followUpDate: preCategory === "follow_up" ? new Date(Date.now() + 86400000).toISOString().slice(0, 10) : null,
      knowledgeStatus,
    });

    return {
      draft: fallbackDraft,
      retrievedSources,
      knowledgeAvailable,
      modelUsed: `${modelId} (offline-fallback)`,
      promptVersion: promptRev.version,
      latencyMs: Number((performance.now() - start).toFixed(2)),
      costUsd: 0,
    };
  }

  const anthropic = new Anthropic({ apiKey: config.anthropicApiKey });
  const msg = await anthropic.messages.create({
    model: modelId,
    max_tokens: 900,
    temperature: 0,
    system: promptRev.systemPrompt,
    messages: [{ role: "user", content: userPrompt }],
  });

  const rawText = msg.content
    .filter((b): b is Anthropic.TextBlock => b.type === "text")
    .map((b) => b.text)
    .join("")
    .trim();

  const cleaned = rawText
    .replace(/^```json\s*/i, "")
    .replace(/^```\s*/i, "")
    .replace(/```$/i, "")
    .trim();

  const parsedJson = JSON.parse(cleaned);
  const validSourceSet = new Set(retrievedSources.map((s) => s.url));
  const rawEvidenceUrls = Array.isArray(parsedJson.evidenceUrls) ? parsedJson.evidenceUrls : [];

  const validated = DraftOutputSchema.parse({
    ...parsedJson,
    evidenceUrls: rawEvidenceUrls.filter((u: unknown) => typeof u === "string" && validSourceSet.has(u)),
    knowledgeStatus,
  });

  const finalDraft = enforcePolicyGuardrails(validated);
  const costUsd = estimateCostUsd(modelId, msg.usage.input_tokens, msg.usage.output_tokens);

  return {
    draft: finalDraft,
    retrievedSources,
    knowledgeAvailable,
    modelUsed: modelId,
    promptVersion: promptRev.version,
    latencyMs: Number((performance.now() - start).toFixed(2)),
    costUsd,
  };
}
