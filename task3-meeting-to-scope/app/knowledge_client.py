from __future__ import annotations

from dataclasses import dataclass
import httpx


@dataclass
class FeasibilityQueryResult:
    ok: bool
    status: str
    answer: str
    sources: list[dict]
    error: str | None = None


class KnowledgeBrainClient:
    """HTTP client calling Task 1 Knowledge Brain API (never duplicating Task 1 internals)."""

    def __init__(self, base_url: str, api_key: str, timeout: float = 12.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    async def health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(f"{self.base_url}/health")
                return r.status_code == 200
        except Exception:
            return False

    async def query(self, question: str, context: str | None = None, request_id: str | None = None) -> FeasibilityQueryResult:
        headers = {"X-API-Key": self.api_key}
        if request_id:
            headers["X-Request-ID"] = request_id

        last_err = "Knowledge Brain unreachable"
        for attempt in range(1, 3):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/query",
                        headers=headers,
                        json={
                            "question": question,
                            "context": context,
                            "top_k": 4,
                            "retrieval_mode": "hybrid",
                            "auto_escalate": False,
                        },
                    )
                    if resp.status_code >= 500 and attempt == 1:
                        last_err = f"HTTP {resp.status_code}"
                        continue
                    if resp.status_code != 200:
                        return FeasibilityQueryResult(
                            ok=False,
                            status="knowledge_unavailable",
                            answer="",
                            sources=[],
                            error=f"HTTP {resp.status_code}",
                        )
                    data = resp.json()
                    return FeasibilityQueryResult(
                        ok=True,
                        status=data["status"],
                        answer=data["answer"],
                        sources=data.get("sources", []),
                    )
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"

        return FeasibilityQueryResult(
            ok=False,
            status="knowledge_unavailable",
            answer="",
            sources=[],
            error=last_err,
        )
