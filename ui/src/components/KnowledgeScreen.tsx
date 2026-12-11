import { useEffect, useState } from "react";
import { API, apiJson } from "../api";

interface QueryResult {
  request_id: string;
  answer: string;
  status: "answered" | "insufficient_evidence";
  sources: Array<{
    article_id: string;
    title: string;
    url: string;
    section_heading: string;
    relevance: number;
    excerpt: string;
  }>;
  images: Array<{
    image_id: string;
    url: string;
    alt_text: string | null;
    section_heading: string | null;
    vision_description: string | null;
    uncertainty_note: string | null;
  }>;
  confidence: number;
  needs_human: boolean;
  escalation_id: string | null;
  missing_info: string | null;
  model: string;
  retrieval_mode: string;
  latency_ms: number;
  cost_usd: number;
}

interface Escalation {
  escalation_id: string;
  question: string;
  reason: string;
  status: string;
  created_at: string;
  expert_answer?: string | null;
  expert_name?: string | null;
}

interface IngestionStatus {
  active_articles: number;
  active_chunks: number;
  processed_images: number;
  manifest_counts: Record<string, number>;
  latest_job: Record<string, unknown> | null;
}

export function KnowledgeScreen({ kbOnline }: { kbOnline: boolean }) {
  const [question, setQuestion] = useState("What is the default Logo Max Height in Design Settings?");
  const [mode, setMode] = useState<"hybrid" | "vector" | "keyword">("hybrid");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<QueryResult | null>(null);
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [ingStatus, setIngStatus] = useState<IngestionStatus | null>(null);
  const [resolveTarget, setResolveTarget] = useState<string | null>(null);
  const [expertName, setExpertName] = useState("Sarah (Senior Support)");
  const [expertAnswer, setExpertAnswer] = useState("");

  async function refreshSideData() {
    try {
      const [escs, status] = await Promise.all([
        apiJson<Escalation[]>(`${API.kb}/escalations`),
        apiJson<IngestionStatus>(`${API.kb}/ingestion/status`),
      ]);
      setEscalations(escs);
      setIngStatus(status);
    } catch {
      // Handled by kbOnline indicator
    }
  }

  useEffect(() => {
    refreshSideData();
  }, [kbOnline]);

  async function runQuery(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const data = await apiJson<QueryResult>(`${API.kb}/query`, {
        method: "POST",
        body: JSON.stringify({ question, retrieval_mode: mode, auto_escalate: true }),
      });
      setResult(data);
      refreshSideData();
    } catch (err) {
      setError(
        err instanceof Error
          ? `Knowledge service unavailable (${err.message})`
          : "Knowledge service unavailable"
      );
    } finally {
      setLoading(false);
    }
  }

  async function triggerIngestion(source: "seed" | "live_sitemap") {
    setError(null);
    try {
      await apiJson(`${API.kb}/ingestion/run`, {
        method: "POST",
        body: JSON.stringify({ source, limit: source === "live_sitemap" ? 15 : null, resume: true }),
      });
      setTimeout(refreshSideData, 1500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to trigger ingestion");
    }
  }

  async function submitResolution(escId: string) {
    if (!expertAnswer.trim()) return;
    try {
      await apiJson(`${API.kb}/escalations/${escId}/resolve`, {
        method: "POST",
        body: JSON.stringify({
          expert_name: expertName,
          expert_answer: expertAnswer,
          promote_to_knowledge: true,
        }),
      });
      setResolveTarget(null);
      setExpertAnswer("");
      refreshSideData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve escalation");
    }
  }

  return (
    <div>
      {!kbOnline && (
        <div className="banner-err">
          Knowledge service unavailable (http://localhost:8001). Start Task 1 before querying or running downstream agents.
        </div>
      )}
      {error && <div className="banner-err">{error}</div>}

      <div className="grid-2">
        <div>
          <div className="card">
            <h3>Knowledge Base Status</h3>
            {ingStatus ? (
              <div>
                <p className="muted" style={{ margin: "4px 0" }}>
                  Active articles: <strong>{ingStatus.active_articles}</strong> · Chunks:{" "}
                  <strong>{ingStatus.active_chunks}</strong> · Images:{" "}
                  <strong>{ingStatus.processed_images}</strong>
                </p>
                <div className="row" style={{ marginTop: 10 }}>
                  <button className="btn" onClick={() => triggerIngestion("seed")}>
                    Reload Seed Articles
                  </button>
                  <button className="btn" onClick={() => triggerIngestion("live_sitemap")}>
                    Crawl Live Sitemap (15)
                  </button>
                </div>
              </div>
            ) : (
              <p className="muted">Waiting for Knowledge Brain status...</p>
            )}
          </div>

          <div className="card">
            <h3>Human Escalations ({escalations.filter((e) => e.status === "open").length} open)</h3>
            {escalations.length === 0 && <p className="muted">No escalations recorded yet.</p>}
            {escalations.slice(0, 8).map((esc) => (
              <div key={esc.escalation_id} className="list-item" style={{ cursor: "default" }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="mono">{esc.escalation_id}</span>
                  <span className={`pill ${esc.status === "open" ? "warn" : "ok"}`}>{esc.status}</span>
                </div>
                <p style={{ margin: "6px 0 4px", fontWeight: 600 }}>{esc.question}</p>
                <p className="muted" style={{ margin: 0 }}>{esc.reason}</p>
                {esc.status === "open" ? (
                  resolveTarget === esc.escalation_id ? (
                    <div style={{ marginTop: 8 }}>
                      <input
                        type="text"
                        value={expertName}
                        onChange={(e) => setExpertName(e.target.value)}
                        placeholder="Expert name"
                        style={{ marginBottom: 6 }}
                      />
                      <textarea
                        rows={3}
                        value={expertAnswer}
                        onChange={(e) => setExpertAnswer(e.target.value)}
                        placeholder="Approved answer to promote to Knowledge Brain..."
                      />
                      <div className="row" style={{ marginTop: 6 }}>
                        <button className="btn btn-ok" onClick={() => submitResolution(esc.escalation_id)}>
                          Save & Index Answer
                        </button>
                        <button className="btn" onClick={() => setResolveTarget(null)}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      className="btn"
                      style={{ marginTop: 8 }}
                      onClick={() => setResolveTarget(esc.escalation_id)}
                    >
                      Resolve as Expert
                    </button>
                  )
                ) : (
                  <p style={{ margin: "6px 0 0", fontSize: 12 }}>
                    <strong>Expert ({esc.expert_name}):</strong> {esc.expert_answer}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>

        <div>
          <div className="card">
            <h2>Ask the Knowledge Brain (Task 1)</h2>
            <form onSubmit={runQuery}>
              <textarea
                rows={3}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask about Brilliant Directories configuration, screenshots, billing, or test an unsupported question..."
              />
              <div className="row" style={{ marginTop: 10, justifyContent: "space-between" }}>
                <div className="row">
                  <label className="muted">Retrieval:</label>
                  <select
                    value={mode}
                    onChange={(e) => setMode(e.target.value as "hybrid" | "vector" | "keyword")}
                    style={{ width: "auto" }}
                  >
                    <option value="hybrid">Hybrid (Vector + FTS5 RRF)</option>
                    <option value="vector">Vector Only</option>
                    <option value="keyword">Keyword (FTS5)</option>
                  </select>
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      setQuestion("Does Brilliant Directories support Apple Vision Pro spatial directory SDK?")
                    }
                  >
                    Try Unanswerable
                  </button>
                </div>
                <button type="submit" className="btn btn-primary" disabled={loading || !kbOnline}>
                  {loading ? "Querying..." : "Query Knowledge Brain"}
                </button>
              </div>
            </form>
          </div>

          {result && (
            <div className="card">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                <div className="row">
                  <span className={`pill ${result.status === "answered" ? "ok" : "warn"}`}>
                    {result.status}
                  </span>
                  <span className="pill">Confidence: {(result.confidence * 100).toFixed(0)}%</span>
                  <span className="pill">
                    {result.latency_ms} ms · ${result.cost_usd.toFixed(5)}
                  </span>
                </div>
                <span className="mono muted">{result.model}</span>
              </div>

              {result.needs_human && (
                <div className="banner-warn">
                  Insufficient evidence — flagged for human expert review{" "}
                  {result.escalation_id ? `(Escalation ID: ${result.escalation_id})` : ""}.
                </div>
              )}

              <div style={{ whiteSpace: "pre-wrap", marginBottom: 14 }}>{result.answer}</div>

              {result.sources.length > 0 && (
                <div style={{ marginBottom: 14 }}>
                  <h3>Cited Sources ({result.sources.length})</h3>
                  {result.sources.map((s) => (
                    <div key={`${s.article_id}-${s.section_heading}`} className="list-item" style={{ cursor: "default" }}>
                      <div className="row" style={{ justifyContent: "space-between" }}>
                        <a href={s.url} target="_blank" rel="noreferrer" style={{ fontWeight: 600 }}>
                          {s.title}
                        </a>
                        <span className="pill">Relevance {(s.relevance * 100).toFixed(0)}%</span>
                      </div>
                      <div className="muted">Section: {s.section_heading}</div>
                      <div className="muted" style={{ marginTop: 4 }}>{s.excerpt}...</div>
                    </div>
                  ))}
                </div>
              )}

              {result.images.length > 0 && (
                <div>
                  <h3>Screenshot Context ({result.images.length})</h3>
                  {result.images.map((im) => (
                    <div key={im.image_id} className="list-item" style={{ cursor: "default" }}>
                      <div className="mono">{im.image_id} — {im.section_heading}</div>
                      <p style={{ margin: "4px 0" }}>{im.vision_description || im.alt_text}</p>
                      {im.uncertainty_note && (
                        <p className="muted" style={{ margin: 0 }}>Uncertainty: {im.uncertainty_note}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
