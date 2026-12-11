import { z } from "zod";

export const EmailCategorySchema = z.enum([
  "how_to",
  "troubleshooting",
  "project_request",
  "refund_cancellation",
  "complaint",
  "quote_request",
  "follow_up",
]);

export type EmailCategory = z.infer<typeof EmailCategorySchema>;

export const RiskLevelSchema = z.enum(["low", "moderate", "high", "critical"]);
export type RiskLevel = z.infer<typeof RiskLevelSchema>;

export const HIGH_RISK_CATEGORIES: ReadonlySet<EmailCategory> = new Set([
  "refund_cancellation",
  "complaint",
  "quote_request",
  "project_request",
]);

export const CustomerEmailSchema = z.object({
  emailId: z.string(),
  fromName: z.string(),
  fromEmail: z.string(),
  subject: z.string(),
  body: z.string(),
  receivedAt: z.string(),
  threadContext: z.string().optional(),
  // Optional ground truth metadata for evaluation split
  expectedCategory: EmailCategorySchema.optional(),
  expectedBehavior: z.string().optional(),
  expectedArticleId: z.string().nullable().optional(),
  shouldEscalate: z.boolean().optional(),
  split: z.enum(["dev", "eval"]).optional(),
});

export type CustomerEmail = z.infer<typeof CustomerEmailSchema>;

export const DraftOutputSchema = z.object({
  emailCategory: EmailCategorySchema,
  urgency: z.enum(["normal", "high", "urgent"]),
  riskLevel: RiskLevelSchema,
  summary: z.string().min(5),
  suggestedReply: z.string().min(10),
  evidenceUrls: z.array(z.string()),
  requiresHumanApproval: z.boolean(),
  approvalReason: z.string(),
  suggestedNextAction: z.string(),
  followUpDate: z.string().nullable(),
  knowledgeStatus: z.enum(["answered", "insufficient_evidence", "knowledge_unavailable", "not_applicable"]),
});

export type DraftOutput = z.infer<typeof DraftOutputSchema>;
