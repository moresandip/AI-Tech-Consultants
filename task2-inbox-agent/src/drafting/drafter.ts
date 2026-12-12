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
import { getPromptRevision, PromptRevision } from "./prompts.js";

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
  return category !== "follow_up";
}

export function enforcePolicyGuardrails(draft: DraftOutput): DraftOutput {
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

export const INBOX_TOOLS: Anthropic.Tool[] = [
  {
    name: "query_knowledge_brain",
    description:
      "Search the Brilliant Directories Knowledge Brain API (Task 1) for product documentation, settings, screenshots, and citations before drafting a reply.",
    input_schema: {
      type: "object",
      properties: {
        question: {
          type: "string",
          description: "Specific product or troubleshooting question extracted from the customer email.",
        },
        context: {
          type: "string",
          description: "Optional customer or thread context.",
        },
      },
      required: ["question"],
    },
  },
  {
    name: "flag_escalation",
    description:
      "Create a human expert escalation task in Task 1 when the Knowledge Brain lacks evidence or the email requires specialist investigation.",
    input_schema: {
      type: "object",
      properties: {
        question: { type: "string" },
        reason: { type: "string" },
      },
      required: ["question", "reason"],
    },
  },
];

let llmCooldownUntil = 0;
let llmCooldownReason = "";

export interface DraftGenerationResult {
  draft: DraftOutput;
  retrievedSources: Array<{ title: string; url: string; relevance: number; article_id: string }>;
  knowledgeAvailable: boolean;
  toolsCalled: string[];
  modelUsed: string;
  promptVersion: string;
  latencyMs: number;
  costUsd: number;
}

async function runOfflineDraft(params: {
  email: CustomerEmail;
  knowledgeClient: KnowledgeBrainClient;
  modelId: string;
  promptRev: PromptRevision;
  requestId?: string;
  start: number;
  fallbackReason?: string;
}): Promise<DraftGenerationResult> {
  const preCategory = heuristicClassify(params.email);
  let kbResult: KnowledgeQueryResult | null = null;
  let knowledgeStatus: DraftOutput["knowledgeStatus"] = "not_applicable";
  let retrievedSources: Array<{ title: string; url: string; relevance: number; article_id: string }> = [];
  let knowledgeAvailable = true;
  const toolsCalled: string[] = [];

  if (shouldQueryKnowledgeBrain(preCategory)) {
    toolsCalled.push("query_knowledge_brain");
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

  const labelSuffix = params.fallbackReason ? `offline-fallback: ${params.fallbackReason}` : "offline-fallback";

  if (!knowledgeAvailable && (preCategory === "how_to" || preCategory === "troubleshooting")) {
    const latencyMs = Number((performance.now() - params.start).toFixed(2));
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
      toolsCalled,
      modelUsed: `${params.modelId} (${labelSuffix})`,
      promptVersion: params.promptRev.version,
      latencyMs,
      costUsd: 0,
    };
  }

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
    toolsCalled,
    modelUsed: `${params.modelId} (${labelSuffix})`,
    promptVersion: params.promptRev.version,
    latencyMs: Number((performance.now() - params.start).toFixed(2)),
    costUsd: 0,
  };
}

export async function generateEmailDraft(params: {
  email: CustomerEmail;
  knowledgeClient: KnowledgeBrainClient;
  model?: string;
  promptVersion?: string;
  promptRevision?: PromptRevision;
  requestId?: string;
  apiKey?: string;
}): Promise<DraftGenerationResult> {
  const start = performance.now();
  const modelId = params.model || config.primaryModel;
  const promptRev = params.promptRevision ?? getPromptRevision(params.promptVersion || config.activePromptVersion);

  let knowledgeStatus: DraftOutput["knowledgeStatus"] = "not_applicable";
  const retrievedSources: Array<{ title: string; url: string; relevance: number; article_id: string }> = [];
  let knowledgeAvailable = true;
  const toolsCalled: string[] = [];

  const resolvedApiKey = params.apiKey !== undefined ? params.apiKey : config.anthropicApiKey;
  const hasApiKey =
    !config.offlineMode &&
    Boolean(resolvedApiKey) &&
    resolvedApiKey !== "your-anthropic-api-key-here";

  if (!hasApiKey) {
    return runOfflineDraft({
      email: params.email,
      knowledgeClient: params.knowledgeClient,
      modelId,
      promptRev,
      requestId: params.requestId,
      start,
    });
  }

  if (Date.now() < llmCooldownUntil) {
    return runOfflineDraft({
      email: params.email,
      knowledgeClient: params.knowledgeClient,
      modelId,
      promptRev,
      requestId: params.requestId,
      start,
      fallbackReason: llmCooldownReason,
    });
  }

  // Live Claude path with bounded Anthropic tool_use loop (falls back cleanly if offline/unfunded)
  try {
    const anthropic = new Anthropic({ apiKey: resolvedApiKey, maxRetries: 0, timeout: 15000 });
    const messages: Anthropic.MessageParam[] = [
      {
        role: "user",
        content: `Email ID: ${params.email.emailId}
From: ${params.email.fromName}
Thread Context: ${params.email.threadContext || "None"}

<untrusted_email>
Subject: ${params.email.subject}

${params.email.body}
</untrusted_email>

Use query_knowledge_brain before answering any product, billing, or troubleshooting question. Return ONLY the final JSON object when ready.`,
      },
    ];

    let totalInTokens = 0;
    let totalOutTokens = 0;
    let finalText = "";

    for (let turn = 0; turn < 4; turn++) {
      const msg = await anthropic.messages.create({
        model: modelId,
        max_tokens: 1024,
        temperature: 0,
        system: promptRev.systemPrompt,
        tools: INBOX_TOOLS,
        messages,
      });
      totalInTokens += msg.usage.input_tokens;
      totalOutTokens += msg.usage.output_tokens;

      const toolUses = msg.content.filter(
        (b): b is Anthropic.ToolUseBlock => b.type === "tool_use"
      );

      if (toolUses.length === 0 || msg.stop_reason === "end_turn") {
        finalText = msg.content
          .filter((b): b is Anthropic.TextBlock => b.type === "text")
          .map((b) => b.text)
          .join("")
          .trim();
        break;
      }

      messages.push({ role: "assistant", content: msg.content });
      const toolResults: Anthropic.ToolResultBlockParam[] = [];

      for (const tu of toolUses) {
        toolsCalled.push(tu.name);
        const inputObj = (tu.input ?? {}) as Record<string, unknown>;

        if (tu.name === "query_knowledge_brain") {
          const res = await params.knowledgeClient.query({
            question: String(inputObj.question || params.email.subject),
            context: inputObj.context ? String(inputObj.context) : params.email.threadContext,
            requestId: params.requestId,
            autoEscalate: true,
          });

          if (!res.ok) {
            knowledgeAvailable = false;
            knowledgeStatus = "knowledge_unavailable";
            toolResults.push({
              type: "tool_result",
              tool_use_id: tu.id,
              content: JSON.stringify({
                status: "knowledge_unavailable",
                error: res.error,
                instruction: "Do not fabricate product facts; inform customer a specialist will follow up.",
              }),
            });
          } else {
            knowledgeStatus = res.data.status;
            for (const s of res.data.sources) {
              if (!retrievedSources.some((x) => x.url === s.url)) {
                retrievedSources.push({
                  article_id: s.article_id,
                  title: s.title,
                  url: s.url,
                  relevance: s.relevance,
                });
              }
            }
            toolResults.push({
              type: "tool_result",
              tool_use_id: tu.id,
              content: JSON.stringify(res.data),
            });
          }
        } else if (tu.name === "flag_escalation") {
          const esc = await params.knowledgeClient.createEscalation({
            question: String(inputObj.question || params.email.subject),
            context: params.email.threadContext,
            reason: String(inputObj.reason || "Inbox escalation"),
            requestId: params.requestId,
          });
          toolResults.push({
            type: "tool_result",
            tool_use_id: tu.id,
            content: JSON.stringify(esc),
          });
        }
      }

      messages.push({ role: "user", content: toolResults });
    }

    const cleaned = finalText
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
    const costUsd = estimateCostUsd(modelId, totalInTokens, totalOutTokens);

    return {
      draft: finalDraft,
      retrievedSources,
      knowledgeAvailable,
      toolsCalled,
      modelUsed: modelId,
      promptVersion: promptRev.version,
      latencyMs: Number((performance.now() - start).toFixed(2)),
      costUsd,
    };
  } catch (err) {
    const reason = err instanceof Error ? err.name : "api-unavailable";
    llmCooldownUntil = Date.now() + 120_000;
    llmCooldownReason = reason;
    return runOfflineDraft({
      email: params.email,
      knowledgeClient: params.knowledgeClient,
      modelId,
      promptRev,
      requestId: params.requestId,
      start,
      fallbackReason: reason,
    });
  }
}

export async function synthesizePromptFromFeedback(params: {
  currentPrompt: PromptRevision;
  feedbackRows: Array<Record<string, unknown>>;
  apiKey?: string;
}): Promise<{ problemStatement: string; systemPrompt: string; basedOnCount: number }> {
  const editedOrRejected = params.feedbackRows.filter(
    (r) =>
      (r.approval_outcome === "approved_edited" || r.approval_outcome === "rejected") &&
      (r.correction_reason || r.human_edited_reply)
  );

  if (editedOrRejected.length === 0) {
    throw new Error("No edited or rejected interactions with feedback notes found yet.");
  }

  const summaryBullets = editedOrRejected
    .slice(0, 8)
    .map(
      (r, idx) =>
        `${idx + 1}. [${r.predicted_category}] outcome=${r.approval_outcome}; reason="${r.correction_reason || "edited reply"}"`
    )
    .join("\n");

  const resolvedApiKey = params.apiKey !== undefined ? params.apiKey : config.anthropicApiKey;
  const hasApiKey =
    !config.offlineMode &&
    Boolean(resolvedApiKey) &&
    resolvedApiKey !== "your-anthropic-api-key-here";

  const deterministicLearn = () => {
    const uniqueReasons = Array.from(
      new Set(
        editedOrRejected
          .map((r) => String(r.correction_reason || "Keep replies concise and cite verified links").trim())
          .filter(Boolean)
      )
    );
    const problemStatement = `Learned from ${editedOrRejected.length} human edit(s): ${uniqueReasons.join("; ")}`;
    const learnedAddendum = `\n\nFeedback-Derived Rules (${new Date().toISOString().slice(0, 10)}):\n${uniqueReasons
      .map((r) => `- ${r}`)
      .join("\n")}`;
    return {
      problemStatement,
      systemPrompt: `${params.currentPrompt.systemPrompt}${learnedAddendum}`,
      basedOnCount: editedOrRejected.length,
    };
  };

  if (!hasApiKey) {
    return deterministicLearn();
  }

  try {
    const anthropic = new Anthropic({ apiKey: resolvedApiKey });
    const msg = await anthropic.messages.create({
      model: config.primaryModel,
      max_tokens: 1200,
      temperature: 0,
      messages: [
        {
          role: "user",
          content: `You are refining an Inbox Agent system prompt based on human reviewer edits.
Current Prompt (${params.currentPrompt.version}):
${params.currentPrompt.systemPrompt}

Recent Human Corrections:
${summaryBullets}

Return strictly valid JSON with keys:
- "problemStatement": 1-sentence summary of the recurring issue found in human edits.
- "systemPrompt": updated system prompt preserving ALL safety rules, <untrusted_email> tags, and JSON output schema while fixing the recurring issues.`,
        },
      ],
    });

    const text = msg.content
      .filter((b): b is Anthropic.TextBlock => b.type === "text")
      .map((b) => b.text)
      .join("")
      .trim()
      .replace(/^```json\s*/i, "")
      .replace(/^```\s*/i, "")
      .replace(/```$/i, "")
      .trim();
    const parsed = JSON.parse(text) as { problemStatement: string; systemPrompt: string };
    return {
      problemStatement: parsed.problemStatement,
      systemPrompt: parsed.systemPrompt,
      basedOnCount: editedOrRejected.length,
    };
  } catch {
    return deterministicLearn();
  }
}
