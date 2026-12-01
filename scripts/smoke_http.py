"""Exercise the running app over HTTP using original sample material."""
import json
from pathlib import Path
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=200) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        response = client.post("/api/conversations")
        response.raise_for_status()
        cid = response.json()["id"]
        response = client.post(f"/api/conversations/{cid}/uploads", files={"file": ("sample-brand-guide.txt", (ROOT / "samples/brand-guide.txt").read_bytes(), "text/plain")})
        response.raise_for_status()
        uid = response.json()["id"]
        for _ in range(100):
            upload = client.get(f"/api/uploads/{uid}").json()
            if upload["status"] in {"ready", "failed"}:
                break
            time.sleep(0.1)
        if upload["status"] != "ready":
            raise RuntimeError("Sample ingestion did not reach ready")
        questions = ["What are the main rules in the brand guide I uploaded?", "Which five ads had the best ROAS last month?", "Of those five, which had the lowest cost per purchase?"]
        results = []
        selection = []
        for index, question in enumerate(questions):
            response = client.post(f"/api/conversations/{cid}/chat", json={"message": question})
            response.raise_for_status()
            answer = response.json()
            trace = client.get(f"/api/traces/{answer['trace_id']}")
            trace.raise_for_status()
            assert trace.json()["spans"]
            if index == 0:
                assert answer["citations"]
            if index == 1:
                assert len(answer["ads"]) == 5
                selection = answer["ads"]
            if index == 2:
                expected = min(selection, key=lambda ad: (ad["cpp"], ad["ad_id"]))
                assert answer["ads"][0]["ad_id"] == expected["ad_id"]
            results.append({"question": question, "trace_id": answer["trace_id"], "citations": len(answer["citations"]), "ad_ids": [ad["ad_id"] for ad in answer["ads"]], "input_tokens": trace.json()["input_tokens"], "output_tokens": trace.json()["output_tokens"], "cost_usd": answer["cost_usd"]})
            print(f"PASS HTTP turn {index + 1}: trace + grounded result", flush=True)
        report = {"provider": health.json()["provider"], "conversation_id": cid, "upload_status": upload["status"], "turns": results}
        target = ROOT / "test-results" / "http-smoke.json"
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(report, indent=2))
        print("HTTP workflow PASS; trace evidence remains in the running app")


if __name__ == "__main__":
    main()
