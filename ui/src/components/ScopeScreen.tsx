import { useEffect, useState } from "react";
import { API, apiJson } from "../api";

interface ProjectSummary {
  project_id: string;
  project_code: string;
  client_name: string;
  title: string;
  approved_version: number | null;
  latest_version: number;
  sent_version: number | null;
}

interface RevisionData {
  revision_id: string;
  version: number;
  status: string;
  approved_by?: string | null;
  approved_at?: string | null;
  sent_to?: string | null;
  model_used?: string;
  latency_ms?: number;
  cost_usd?: number;
  analysis: {
    project_summary: string;
    target_deadline: string | null;
    explicit_exclusions: string[];
    open_questions: string[];
    requirements: Array<{
      req_id: string;
      title: string;
      description: string;
      source_quote: string;
      speaker: string;
      timestamp: string | null;
      status: string;
      priority: string;
    }>;
  };
  feasibility: Array<{
    req_id: string;
    classification: string;
    rationale: string;
    cited_urls: string[];
  }>;
  sow: {
    project_objective: string;
    deliverables: Array<{
      deliverable_id: string;
      req_id: string;
      title: string;
      approach: string;
      acceptance_criteria: string;
      feasibility: string;
    }>;
  };
  estimate: {
    tasks: Array<{
      task_id: string;
      req_id: string;
      deliverable_title: string;
      phase: string;
      low_hours: number;
      likely_hours: number;
      high_hours: number;
      reasoning: string;
    }>;
    total_low_hours: number;
    total_likely_hours: number;
    total_high_hours: number;
    hourly_rate: number;
    currency: string;
    estimated_cost_low: number;
    estimated_cost_likely: number;
    estimated_cost_high: number;
    pricing_disclaimer: string;
  };
  proposal: { full_markdown: string };
  diff: {
    baseline_version: number;
    revised_version: number;
    summary: string;
    net_delta_likely_hours: number;
    changes: Array<{
      change_type: string;
      req_id: string | null;
      title: string;
      details: string;
      delta_likely_hours: number;
      requires_separate_quote: boolean;
    }>;
  } | null;
}

export function ScopeScreen({ scopeOnline }: { scopeOnline: boolean }) {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string>("prj-artfair");
  const [detail, setDetail] = useState<{
    project: ProjectSummary;
    transcripts: Array<{ transcript_id: string; meeting_label: string; meeting_date: string; raw_text: string }>;
    revisions: RevisionData[];
  } | null>(null);
  const [reviewer, setReviewer] = useState("Alex Chen");
  const [recipient, setRecipient] = useState("miriam@artfairlist.com");
  const [hourlyRate, setHourlyRate] = useState(110);
  const [customFollowUp, setCustomFollowUp] = useState("");
  const [showNewProj, setShowNewProj] = useState(false);
  const [newCode, setNewCode] = useState("PRJ-CUSTOM");
  const [newClient, setNewClient] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newTranscript, setNewTranscript] = useState("");
  const [loading, setLoading] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err" | "warn"; text: string } | null>(null);

  async function refresh() {
    try {
      const list = await apiJson<ProjectSummary[]>(`${API.scope}/projects`);
      setProjects(list);
      if (selectedId) {
        const d = await apiJson<typeof detail>(`${API.scope}/projects/${selectedId}`);
        setDetail(d);
      }
    } catch {
      // Handled by scopeOnline
    }
  }

  useEffect(() => {
    refresh();
  }, [scopeOnline, selectedId]);

  async function runAnalyze() {
    setLoading(true);
    setBanner(null);
    try {
      await apiJson(`${API.scope}/projects/${selectedId}/analyze`, {
        method: "POST",
        body: JSON.stringify({ hourly_rate: hourlyRate }),
      });
      setBanner({ type: "ok", text: "Generated structured requirements, Task 1 feasibility checks, SOW, estimates, and proposal." });
      refresh();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Analyze failed" });
    } finally {
      setLoading(false);
    }
  }

  async function runFollowUp() {
    setLoading(true);
    setBanner(null);
    try {
      await apiJson(`${API.scope}/projects/${selectedId}/follow-up`, {
        method: "POST",
        body: JSON.stringify({
          hourly_rate: hourlyRate,
          transcript_text: customFollowUp.trim() || undefined,
        }),
      });
      setBanner({ type: "ok", text: "Follow-up meeting compared against approved baseline." });
      refresh();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Follow-up failed" });
    } finally {
      setLoading(false);
    }
  }

  async function approve(version: number) {
    setBanner(null);
    try {
      await apiJson(`${API.scope}/projects/${selectedId}/revisions/${version}/approve`, {
        method: "POST",
        body: JSON.stringify({ reviewer_name: reviewer, notes: "Reviewed SOW and estimate bounds" }),
      });
      setBanner({ type: "ok", text: `Revision v${version} approved by ${reviewer} and set as baseline.` });
      refresh();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Approval failed" });
    }
  }

  async function sendProposal(version: number) {
    setBanner(null);
    try {
      await apiJson(`${API.scope}/projects/${selectedId}/revisions/${version}/send`, {
        method: "POST",
        body: JSON.stringify({ recipient_email: recipient }),
      });
      setBanner({ type: "ok", text: `Proposal v${version} sent (simulated) to ${recipient}.` });
      refresh();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Send blocked" });
    }
  }

  async function createNewProject(e: React.FormEvent) {
    e.preventDefault();
    if (!newClient.trim() || !newTitle.trim() || newTranscript.trim().length < 20) {
      setBanner({ type: "warn", text: "Provide client name, project title, and a transcript (min 20 chars)." });
      return;
    }
    setBanner(null);
    try {
      const created = await apiJson<{ project_id: string }>(`${API.scope}/projects`, {
        method: "POST",
        body: JSON.stringify({
          project_code: newCode,
          client_name: newClient,
          title: newTitle,
          transcript_text: newTranscript,
        }),
      });
      setShowNewProj(false);
      setNewClient("");
      setNewTitle("");
      setNewTranscript("");
      setSelectedId(created.project_id);
      setBanner({ type: "ok", text: `Created project ${newCode} with uploaded transcript.` });
      refresh();
    } catch (err) {
      setBanner({ type: "err", text: err instanceof Error ? err.message : "Failed to create project" });
    }
  }

  function handleTranscriptFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") setNewTranscript(reader.result);
    };
    reader.readAsText(file);
  }

  const latestRev = detail?.revisions[0] || null;
  const feasMap = new Map(latestRev?.feasibility.map((f) => [f.req_id, f]) || []);

  return (
    <div>
      {!scopeOnline && (
        <div className="banner-err">
          Meeting-to-Scope service unavailable (http://localhost:8003). Start Task 3 to process transcripts.
        </div>
      )}
      {banner && <div className={`banner-${banner.type}`}>{banner.text}</div>}

      <div className="grid-2">
        <div>
          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Client Projects ({projects.length})</h3>
              <button className="btn" onClick={() => setShowNewProj(!showNewProj)}>
                {showNewProj ? "Close" : "+ Upload Transcript"}
              </button>
            </div>
            {showNewProj && (
              <form onSubmit={createNewProject} style={{ marginBottom: 12, paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
                <input
                  type="text"
                  value={newCode}
                  onChange={(e) => setNewCode(e.target.value)}
                  placeholder="Project code (e.g. PRJ-ACME)"
                  style={{ marginBottom: 6 }}
                />
                <input
                  type="text"
                  value={newClient}
                  onChange={(e) => setNewClient(e.target.value)}
                  placeholder="Client name"
                  style={{ marginBottom: 6 }}
                />
                <input
                  type="text"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Project title"
                  style={{ marginBottom: 6 }}
                />
                <input
                  type="file"
                  accept=".txt,.md"
                  onChange={handleTranscriptFile}
                  style={{ marginBottom: 6 }}
                />
                <textarea
                  rows={4}
                  value={newTranscript}
                  onChange={(e) => setNewTranscript(e.target.value)}
                  placeholder="Or paste meeting transcript text..."
                  style={{ marginBottom: 6 }}
                />
                <button type="submit" className="btn btn-primary">
                  Create Project
                </button>
              </form>
            )}
            {projects.map((p) => (
              <div
                key={p.project_id}
                className={`list-item ${p.project_id === selectedId ? "selected" : ""}`}
                onClick={() => setSelectedId(p.project_id)}
              >
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="mono">{p.project_code}</span>
                  <span className="pill">
                    {p.approved_version ? `Baseline v${p.approved_version}` : "Unapproved"}
                  </span>
                </div>
                <div style={{ fontWeight: 600, marginTop: 4 }}>{p.title}</div>
                <div className="muted">{p.client_name}</div>
              </div>
            ))}
          </div>

          <div className="card">
            <h3>Pipeline Controls</h3>
            <label className="muted">Hourly Rate ($/hr):</label>
            <input
              type="number"
              value={hourlyRate}
              onChange={(e) => setHourlyRate(Number(e.target.value))}
              style={{ marginBottom: 10, marginTop: 4 }}
            />
            <div className="row">
              <button className="btn btn-primary" disabled={loading || !scopeOnline} onClick={runAnalyze}>
                {loading ? "Running..." : "1. Analyze Initial Transcript"}
              </button>
              <button className="btn" disabled={loading || !scopeOnline} onClick={runFollowUp}>
                2. Run Follow-Up (Meeting C)
              </button>
            </div>
            <label className="muted" style={{ display: "block", marginTop: 10 }}>
              Optional custom follow-up transcript (leave blank to use Meeting C for ArtFairList):
            </label>
            <textarea
              rows={4}
              value={customFollowUp}
              onChange={(e) => setCustomFollowUp(e.target.value)}
              placeholder="Paste follow-up meeting text..."
              style={{ marginTop: 4 }}
            />
          </div>

          {detail && detail.transcripts.length > 0 && (
            <div className="card">
              <h3>Stored Transcripts ({detail.transcripts.length})</h3>
              {detail.transcripts.map((t) => (
                <details key={t.transcript_id} style={{ marginBottom: 8 }}>
                  <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                    {t.meeting_label} ({t.meeting_date})
                  </summary>
                  <pre style={{ maxHeight: 220, overflowY: "auto" }}>{t.raw_text}</pre>
                </details>
              ))}
            </div>
          )}
        </div>

        <div>
          {!latestRev ? (
            <div className="card">
              <h2>Scope Builder (Task 3)</h2>
              <p className="muted">
                Click <strong>1. Analyze Initial Transcript</strong> to run the multi-agent pipeline:
                Transcript Analyst → Task 1 Feasibility Check → Scope Agent → Estimation Agent → Proposal Agent.
              </p>
            </div>
          ) : (
            <>
              <div className="card">
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <div className="row">
                    <h2 style={{ margin: 0 }}>Revision v{latestRev.version}</h2>
                    <span className={`pill ${latestRev.status === "approved" || latestRev.status === "sent" ? "ok" : "warn"}`}>
                      {latestRev.status}
                    </span>
                    <span className="pill">
                      {latestRev.estimate.total_low_hours}–{latestRev.estimate.total_high_hours}h (Likely{" "}
                      {latestRev.estimate.total_likely_hours}h)
                    </span>
                  </div>
                  <span className="mono muted">
                    {latestRev.model_used} · {latestRev.latency_ms} ms
                  </span>
                </div>

                <div className="row" style={{ marginTop: 8 }}>
                  <input
                    type="text"
                    value={reviewer}
                    onChange={(e) => setReviewer(e.target.value)}
                    placeholder="Reviewer name"
                    style={{ maxWidth: 180 }}
                  />
                  <button className="btn btn-ok" onClick={() => approve(latestRev.version)}>
                    Approve v{latestRev.version}
                  </button>
                  <input
                    type="text"
                    value={recipient}
                    onChange={(e) => setRecipient(e.target.value)}
                    placeholder="Client email"
                    style={{ maxWidth: 210 }}
                  />
                  <button className="btn btn-primary" onClick={() => sendProposal(latestRev.version)}>
                    Send Proposal to Client
                  </button>
                </div>
              </div>

              {latestRev.diff && (
                <div className="card">
                  <h3>Scope Diff vs Approved Baseline v{latestRev.diff.baseline_version}</h3>
                  <p className="muted">{latestRev.diff.summary}</p>
                  <table>
                    <thead>
                      <tr>
                        <th>Change</th>
                        <th>Item</th>
                        <th>Details</th>
                        <th>Effort Δ</th>
                      </tr>
                    </thead>
                    <tbody>
                      {latestRev.diff.changes.map((c, idx) => (
                        <tr key={idx}>
                          <td>
                            <span className={`pill ${c.requires_separate_quote ? "warn" : ""}`}>
                              {c.change_type}
                            </span>
                          </td>
                          <td><strong>{c.title}</strong></td>
                          <td>{c.details}</td>
                          <td className="mono">{c.delta_likely_hours > 0 ? `+${c.delta_likely_hours}` : c.delta_likely_hours}h</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="card">
                <h3>Requirements & Task 1 Feasibility Checks</h3>
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Requirement & Source Quote</th>
                      <th>Feasibility (Task 1)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {latestRev.analysis.requirements.map((r) => {
                      const f = feasMap.get(r.req_id);
                      return (
                        <tr key={r.req_id}>
                          <td className="mono">{r.req_id}</td>
                          <td>
                            <strong>{r.title}</strong> <span className="pill">{r.status}</span>
                            <div>{r.description}</div>
                            <div className="muted">
                              [{r.timestamp || "—"}] {r.speaker}: “{r.source_quote}”
                            </div>
                          </td>
                          <td>
                            <span className="pill">{f?.classification || "pending"}</span>
                            <div className="muted" style={{ marginTop: 4 }}>{f?.rationale}</div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="card">
                <h3>
                  Task Estimates ({latestRev.estimate.currency}{" "}
                  {latestRev.estimate.estimated_cost_low.toLocaleString()} –{" "}
                  {latestRev.estimate.estimated_cost_high.toLocaleString()})
                </h3>
                <table>
                  <thead>
                    <tr>
                      <th>Task</th>
                      <th>Phase</th>
                      <th>Low</th>
                      <th>Likely</th>
                      <th>High</th>
                    </tr>
                  </thead>
                  <tbody>
                    {latestRev.estimate.tasks.map((t) => (
                      <tr key={t.task_id}>
                        <td>
                          <strong>{t.deliverable_title}</strong>
                          <div className="muted">{t.reasoning}</div>
                        </td>
                        <td>{t.phase}</td>
                        <td className="mono">{t.low_hours}h</td>
                        <td className="mono">{t.likely_hours}h</td>
                        <td className="mono">{t.high_hours}h</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="card">
                <h3>Client-Ready Proposal Preview</h3>
                <pre>{latestRev.proposal.full_markdown}</pre>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
