import { useEffect, useState } from "react";
import { API } from "./api";
import { InboxScreen } from "./components/InboxScreen";
import { KnowledgeScreen } from "./components/KnowledgeScreen";
import { ScopeScreen } from "./components/ScopeScreen";

type Screen = "knowledge" | "inbox" | "scope";

export function App() {
  const [screen, setScreen] = useState<Screen>("knowledge");
  const [health, setHealth] = useState({ kb: false, inbox: false, scope: false });

  useEffect(() => {
    async function pollHealth() {
      const check = async (url: string) => {
        try {
          const r = await fetch(`${url}/health`);
          return r.ok;
        } catch {
          return false;
        }
      };
      const [kb, inbox, scope] = await Promise.all([
        check(API.kb),
        check(API.inbox),
        check(API.scope),
      ]);
      setHealth({ kb, inbox, scope });
    }
    pollHealth();
    const fastTimer = setTimeout(pollHealth, 2000);
    const timer = setInterval(pollHealth, 5000);
    return () => {
      clearTimeout(fastTimer);
      clearInterval(timer);
    };
  }, []);

  return (
    <div>
      <header className="topbar">
        <div className="brand">
          <h1>AI Tech Consultant</h1>
          <span>Shared Knowledge Brain (Task 1) → Inbox Agent (Task 2) &amp; Meeting-to-Scope (Task 3)</span>
        </div>

        <nav className="tabs">
          <button
            className={`tab-btn ${screen === "knowledge" ? "active" : ""}`}
            onClick={() => setScreen("knowledge")}
          >
            1. Knowledge Chat
          </button>
          <button
            className={`tab-btn ${screen === "inbox" ? "active" : ""}`}
            onClick={() => setScreen("inbox")}
          >
            2. Inbox Review
          </button>
          <button
            className={`tab-btn ${screen === "scope" ? "active" : ""}`}
            onClick={() => setScreen("scope")}
          >
            3. Scope Builder
          </button>
        </nav>

        <div className="status-pills">
          <span className={`pill ${health.kb ? "ok" : "err"}`}>
            KB :8001 {health.kb ? "Online" : "Offline"}
          </span>
          <span className={`pill ${health.inbox ? "ok" : "err"}`}>
            Inbox :8002 {health.inbox ? "Online" : "Offline"}
          </span>
          <span className={`pill ${health.scope ? "ok" : "err"}`}>
            Scope :8003 {health.scope ? "Online" : "Offline"}
          </span>
        </div>
      </header>

      <main className="container">
        {screen === "knowledge" && <KnowledgeScreen kbOnline={health.kb} />}
        {screen === "inbox" && <InboxScreen inboxOnline={health.inbox} />}
        {screen === "scope" && <ScopeScreen scopeOnline={health.scope} />}
      </main>
    </div>
  );
}
