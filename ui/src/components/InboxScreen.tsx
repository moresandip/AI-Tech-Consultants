import { useEffect, useState } from "react";
import { API, apiJson } from "../api";

interface EmailRow {
  email_id: string;
  from_name: string;
  from_email: string;
  subject: string;
  body: string;
  thread_context?: string | null;
  expected_category?: string;
  split?: string;
  status: string;
  predicted_category?: string;
  approval_outcome?: string;
}

interface DraftPayload {
  interactionId: string;
  knowledgeAvailable: boolean;
  modelUsed: string;
  promptVersion: string;
  latencyMs: number;
  costUsd: number;
  retrievedSources: Array<{ title: string; url: string; relevance: number }>;
  draft: {
    emailCategory: string;
    urgency: string;
    riskLevel: string;
    summary: string;
    suggestedReply: string;
    evidenceUrls: string[];
    requiresHumanApproval: boolean;
    approvalReason: string;
    suggestedNextAction: string;
    followUpDate: string | null;
    knowledgeStatus: string;
  };
}

interface AutonomyState {
  category: string;
  consecutiveUneditedCount: number;
  eligibleForAutonomy: boolean;
  autonomyEnabled: boolean;
  safetyBlocked: boolean;
  safetyReason: string | null;
  lastResetReason: string | null;
}

interface PromptRevisionInfo {
  version: string;
  problemStatement: string;
  isActive: boolean;
}

export function InboxScreen({ inboxOnline }: { inboxOnline: boolean }) {
  const [emails, setEmails] = useState<EmailRow[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filterCat, setFilterCat] = useState<string>("all");
  const [draftPayload, setDraftPayload] = useState<DraftPayload | null>(null);
  const [editedReply, setEditedReply] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [autonomy, setAutonomy] = useState<AutonomyState[]>([]);
  const [feedback, setFeedback] = useState<Array<Record<string, unknown>>>([]);
  const [prompts, setPrompts] = useState<{ activeVersion: string; revisions: PromptRevisionInfo[] } | null>(null);
  const [loading, setLoading] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err" | "warn"; text: string } | null>(null);

  async function loadAll() {
    try {
      const [em, aut, fb, pr] = await Promise.all([
        apiJson<EmailRow[]>(`${API.inbox}/emails`),
        apiJson<AutonomyState[]>(`${API.inbox}/autonomy`),
        apiJson<Array<Record<string, unknown>>>(`${API.inbox}/feedback?limit=15`),
        apiJson<{ activeVersion: string; revisions: PromptRevisionInfo[] }>(`${API.inbox}/prompts`),
      ]);
      setEmails(em);
      setAutonomy(aut);
      setFeedback(fb);
      setPrompts(pr);
      if (!selectedId && em.length > 0) setSelectedId(em[0].email_id);
    } catch {
      // Handled by inboxOnline pill
    }
  }

  useEffect(() => {
    loadAll();
  }, [inboxOnline]);

  const selectedEmail = emails.find((e) => e.email_id === selectedId) || null;
  const filteredEmails = emails.filter((e) =>
    filterCat === "all" ? true : (e.predicted_category || e.expected_category) === filterCat
  );

  async function handleGenerateDraft() {
    if (!selectedEmail) return;
    setLoading(true);
    setBanner(null);
    try {
      const res = await apiJson<DraftPayload>(`${API.inbox}/emails/${selectedEmail.email_id}/draft`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setDraftPayload(res);
      setEditedReply(res.draft.suggestedReply);
      setCorrectionReason("");
      if (!res.knowledgeAvailable) {
        setBanner({
          type: "warn",
          text: "Knowledge Brain unavailable — safe fallback draft generated requiring human review.",
        });
      }
      loadAll();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Failed to draft reply" });
    } finally {
      setLoading(false);
    }
  }

  async function handleReview(action: "approve" | "edit" | "reject" | "escalate") {
    if (!draftPayload) return;
    setBanner(null);
    try {
      const res = await apiJson<{ outcome: string; autonomy: AutonomyState }>(
        `${API.inbox}/interactions/${draftPayload.interactionId}/review`,
        {
          method: "POST",
          body: JSON.stringify({
            action,
            finalReply: editedReply,
            correctionReason: correctionReason || undefined,
          }),
        }
      );
      setBanner({
        type: "ok",
        text: `Recorded outcome '${res.outcome}'. ${res.autonomy.category} unedited streak: ${res.autonomy.consecutiveUneditedCount}/20.`,
      });
      loadAll();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Failed to record review" });
    }
  }

  async function handleLearnPrompt() {
    setBanner(null);
    try {
      const res = await apiJson<{ created: PromptRevisionInfo; basedOnCount: number }>(
        `${API.inbox}/prompts/learn`,
        { method: "POST" }
      );
      setBanner({
        type: "ok",
        text: `Synthesized prompt ${res.created.version} from ${res.basedOnCount} human edit(s): ${res.created.problemStatement}`,
      });
      loadAll();
    } catch (err) {
      setBanner({ type: "warn", text: err instanceof Error ? err.message : "Unable to learn prompt" });
    }
  }

  async function handleSwitchPrompt(version: string) {
    setBanner(null);
    try {
      await apiJson(`${API.inbox}/prompts/active`, {
        method: "POST",
        body: JSON.stringify({ version }),
      });
      setBanner({ type: "ok", text: `Switched active Inbox prompt to ${version}.` });
      loadAll();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Switch failed" });
    }
  }

  return (
    <div>
      {!inboxOnline && (
        <div className="banner-err">
          Inbox Agent service unavailable (http://localhost:8002). Start Task 2 to manage customer emails.
        </div>
      )}
      {banner && <div className={`banner-${banner.type}`}>{banner.text}</div>}

      <div className="grid-2">
        <div>
          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Customer Inbox ({emails.length})</h3>
              <select
                value={filterCat}
                onChange={(e) => setFilterCat(e.target.value)}
                style={{ width: "auto" }}
              >
                <option value="all">All categories</option>
                <option value="how_to">how_to</option>
                <option value="troubleshooting">troubleshooting</option>
                <option value="project_request">project_request</option>
                <option value="refund_cancellation">refund_cancellation</option>
                <option value="complaint">complaint</option>
                <option value="quote_request">quote_request</option>
                <option value="follow_up">follow_up</option>
              </select>
            </div>
            <div style={{ maxHeight: 540, overflowY: "auto" }}>
              {filteredEmails.map((em) => (
                <div
                  key={em.email_id}
                  className={`list-item ${em.email_id === selectedId ? "selected" : ""}`}
                  onClick={() => {
                    setSelectedId(em.email_id);
                    setDraftPayload(null);
                  }}
                >
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <span className="mono">{em.email_id}</span>
                    <span className="pill">{em.predicted_category || em.expected_category}</span>
                  </div>
                  <div style={{ fontWeight: 600, marginTop: 4 }}>{em.subject}</div>
                  <div className="muted">
                    {em.from_name} · status: {em.status}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <h3>20-Consecutive-Approval Autonomy</h3>
            <table>
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Streak</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {autonomy.map((a) => (
                  <tr key={a.category}>
                    <td className="mono">{a.category}</td>
                    <td>{a.consecutiveUneditedCount}/20</td>
                    <td>
                      {a.safetyBlocked ? (
                        <span className="pill warn">Human Locked</span>
                      ) : a.autonomyEnabled ? (
                        <span className="pill ok">Auto Active</span>
                      ) : a.eligibleForAutonomy ? (
                        <span className="pill ok">Eligible</span>
                      ) : (
                        <span className="pill">Learning</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div>
          {selectedEmail && (
            <div className="card">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <div>
                  <h2 style={{ marginBottom: 2 }}>{selectedEmail.subject}</h2>
                  <div className="muted">
                    From: {selectedEmail.from_name} &lt;{selectedEmail.from_email}&gt; · Split: {selectedEmail.split}
                  </div>
                </div>
                <button className="btn btn-primary" disabled={loading || !inboxOnline} onClick={handleGenerateDraft}>
                  {loading ? "Drafting via Task 1..." : "Generate Grounded Draft"}
                </button>
              </div>
              {selectedEmail.thread_context && (
                <div className="banner-warn" style={{ marginTop: 10 }}>
                  Thread Context: {selectedEmail.thread_context}
                </div>
              )}
              <pre style={{ marginTop: 10 }}>{selectedEmail.body}</pre>
            </div>
          )}

          {draftPayload && (
            <div className="card">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <div className="row">
                  <span className="pill">{draftPayload.draft.emailCategory}</span>
                  <span className={`pill ${draftPayload.draft.riskLevel === "low" ? "ok" : "warn"}`}>
                    Risk: {draftPayload.draft.riskLevel}
                  </span>
                  <span className="pill">
                    {draftPayload.draft.requiresHumanApproval ? "Human Approval Required" : "Low-Risk"}
                  </span>
                  <span className="pill">
                    {draftPayload.latencyMs} ms · ${draftPayload.costUsd.toFixed(5)}
                  </span>
                </div>
                <span className="mono muted">
                  {draftPayload.modelUsed} ({draftPayload.promptVersion})
                </span>
              </div>

              <p className="muted" style={{ marginTop: 0 }}>
                <strong>Summary:</strong> {draftPayload.draft.summary} — <strong>Approval Note:</strong>{" "}
                {draftPayload.draft.approvalReason}
              </p>

              {draftPayload.retrievedSources.length > 0 && (
                <div style={{ marginBottom: 10 }}>
                  <strong>Retrieved Task 1 Evidence:</strong>
                  <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                    {draftPayload.retrievedSources.map((s) => (
                      <li key={s.url}>
                        <a href={s.url} target="_blank" rel="noreferrer">
                          {s.title}
                        </a>{" "}
                        <span className="muted">({(s.relevance * 100).toFixed(0)}%)</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <label style={{ fontWeight: 600 }}>Editable Reply Draft:</label>
              <textarea
                rows={8}
                value={editedReply}
                onChange={(e) => setEditedReply(e.target.value)}
                style={{ marginTop: 4 }}
              />
              <input
                type="text"
                value={correctionReason}
                onChange={(e) => setCorrectionReason(e.target.value)}
                placeholder="Optional reason for edit / rejection / escalation (logged to feedback history)..."
                style={{ marginTop: 8 }}
              />
              <div className="row" style={{ marginTop: 10 }}>
                <button className="btn btn-ok" onClick={() => handleReview("approve")}>
                  Approve & Send (Simulated)
                </button>
                <button className="btn btn-primary" onClick={() => handleReview("edit")}>
                  Save Edit & Send
                </button>
                <button className="btn" onClick={() => handleReview("escalate")}>
                  Needs Expert Assistance
                </button>
                <button className="btn btn-danger" onClick={() => handleReview("reject")}>
                  Reject Draft
                </button>
              </div>
            </div>
          )}

          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>
                Prompt Versions {prompts ? `(Active: ${prompts.activeVersion})` : ""}
              </h3>
              <button className="btn" disabled={!inboxOnline} onClick={handleLearnPrompt}>
                Learn from Edits
              </button>
            </div>
            {prompts && (
              <div>
                {prompts.revisions.map((r) => (
                  <div key={r.version} className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                    <div>
                      <span className="mono"><strong>{r.version}</strong></span>{" "}
                      {r.isActive && <span className="pill ok">Active</span>}
                      <div className="muted">{r.problemStatement}</div>
                    </div>
                    {!r.isActive && (
                      <button className="btn" onClick={() => handleSwitchPrompt(r.version)}>
                        Activate / Rollback
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card">
            <h3>Recent Feedback & Audit History ({feedback.length})</h3>
            <table>
              <thead>
                <tr>
                  <th>Email</th>
                  <th>Category</th>
                  <th>Outcome</th>
                  <th>Unedited?</th>
                  <th>Prompt</th>
                </tr>
              </thead>
              <tbody>
                {feedback.slice(0, 8).map((f) => (
                  <tr key={String(f.interaction_id)}>
                    <td className="mono">{String(f.email_id)}</td>
                    <td>{String(f.predicted_category)}</td>
                    <td>{String(f.approval_outcome)}</td>
                    <td>{f.unedited ? "Yes" : "No"}</td>
                    <td className="mono">{String(f.prompt_version)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
