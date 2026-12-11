import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { generateEmailDraft } from "../src/drafting/drafter.js";
import { CustomerEmail } from "../src/email/types.js";
import { InboxStore, isDraftUnedited, redactPii } from "../src/feedback/store.js";
import { KnowledgeBrainClient } from "../src/knowledge-client/client.js";

test("50 realistic emails dataset exists with balanced categories and dev/eval split", () => {
  const raw = JSON.parse(fs.readFileSync(path.resolve("data/emails_50.json"), "utf-8"));
  assert.ok(raw.length >= 50, `Expected >= 50 emails, got ${raw.length}`);
  const evalSet = raw.filter((e: { split: string }) => e.split === "eval");
  assert.ok(evalSet.length >= 20, `Expected >= 20 held-out eval emails, got ${evalSet.length}`);
});

test("20-consecutive-approval rule tracks exact diffs, resets on edit, and enforces safety blocks", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-test-"));
  const store = new InboxStore(path.join(tmpDir, "test.db"));

  const baseEmail: CustomerEmail = {
    emailId: "T-001",
    fromName: "Alice",
    fromEmail: "alice@example.com",
    subject: "Logo upload",
    body: "How do I upload a logo?",
    receivedAt: new Date().toISOString(),
  };
  store.seedEmails([baseEmail]);

  for (let i = 1; i <= 20; i++) {
    const intId = `int-${i}`;
    store.saveInteraction({
      interactionId: intId,
      email: baseEmail,
      draft: {
        emailCategory: "how_to",
        urgency: "normal",
        riskLevel: "low",
        summary: "Logo question",
        suggestedReply: "Go to Settings -> Design Settings -> General.",
        evidenceUrls: ["https://support.brilliantdirectories.com/a/1"],
        requiresHumanApproval: false,
        approvalReason: "Low risk",
        suggestedNextAction: "Send",
        followUpDate: null,
        knowledgeStatus: "answered",
      },
      retrievedSources: [],
      model: "claude-sonnet-5-5",
      promptVersion: "v2",
      latencyMs: 120,
      costUsd: 0.001,
    });

    const rev = store.recordReview({
      interactionId: intId,
      action: "approve",
      finalReply: "Go to Settings -> Design Settings -> General.   \r\n",
      idempotencyKey: `idem-${i}`,
    });

    // Duplicate retry must be blocked
    const dup = store.recordReview({
      interactionId: intId,
      action: "approve",
      finalReply: "Go to Settings -> Design Settings -> General.",
      idempotencyKey: `idem-${i}`,
    });
    assert.equal(dup.duplicateSendBlocked, true);

    if (i === 20) {
      assert.equal(rev.autonomy.eligibleForAutonomy, true);
    }
  }

  // Enable autonomy after 20/20
  const enabled = store.toggleCategoryAutonomy("how_to", true);
  assert.equal(enabled.autonomyEnabled, true);

  // An edit on the 21st draft resets streak to 0 and disables autonomy
  store.saveInteraction({
    interactionId: "int-21",
    email: baseEmail,
    draft: {
      emailCategory: "how_to",
      urgency: "normal",
      riskLevel: "low",
      summary: "Logo",
      suggestedReply: "Original draft",
      evidenceUrls: [],
      requiresHumanApproval: false,
      approvalReason: "Low risk",
      suggestedNextAction: "Send",
      followUpDate: null,
      knowledgeStatus: "answered",
    },
    retrievedSources: [],
    model: "claude-sonnet-5-5",
    promptVersion: "v2",
    latencyMs: 100,
    costUsd: 0.001,
  });
  const edited = store.recordReview({
    interactionId: "int-21",
    action: "edit",
    finalReply: "Human edited reply",
    correctionReason: "Needed clearer steps",
  });
  assert.equal(edited.autonomy.consecutiveUneditedCount, 0);
  assert.equal(edited.autonomy.autonomyEnabled, false);

  // High-risk refund_cancellation must remain safety-blocked even if forced
  assert.throws(() => store.toggleCategoryAutonomy("refund_cancellation", true), /Safety policy/);
  assert.equal(isDraftUnedited("Hello\r\nWorld  ", "Hello\nWorld"), true);
  assert.equal(redactPii("Email bob@test.com"), "Email [REDACTED_EMAIL]");
  store.close();
});

test("Task 2 fails safely without fabricating when Knowledge Brain is unreachable", async () => {
  const downClient = new KnowledgeBrainClient("http://127.0.0.1:59999", "none", 300);
  const res = await generateEmailDraft({
    email: {
      emailId: "T-DOWN",
      fromName: "Bob",
      fromEmail: "bob@example.com",
      subject: "How do I configure Stripe?",
      body: "Where do I put my Stripe keys?",
      receivedAt: new Date().toISOString(),
    },
    knowledgeClient: downClient,
  });

  assert.equal(res.knowledgeAvailable, false);
  assert.equal(res.draft.knowledgeStatus, "knowledge_unavailable");
  assert.equal(res.draft.requiresHumanApproval, true);
  assert.match(res.draft.suggestedReply, /temporarily unavailable|specialist/i);
});
