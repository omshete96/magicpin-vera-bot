"""Quick test script to validate all bot endpoints."""
import json
import sys
import os
from pathlib import Path
from urllib import request as urlrequest, error as urlerror

# Fix Windows encoding
if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BOT_URL = "http://localhost:8080"
DATASET_DIR = Path(__file__).parent / "magicpin-ai-challenge" / "dataset"


def post(path, body):
    data = json.dumps(body).encode("utf-8")
    req = urlrequest.Request(f"{BOT_URL}{path}", data=data,
                             headers={"Content-Type": "application/json"})
    resp = urlrequest.urlopen(req, timeout=15)
    return json.loads(resp.read().decode("utf-8"))


def get(path):
    req = urlrequest.Request(f"{BOT_URL}{path}")
    resp = urlrequest.urlopen(req, timeout=5)
    return json.loads(resp.read().decode("utf-8"))


def main():
    print("=" * 60)
    print("VERA BOT ENDPOINT TEST")
    print("=" * 60)

    # 1. Healthz
    print("\n[1] GET /v1/healthz")
    data = get("/v1/healthz")
    print(f"  status={data['status']}, uptime={data['uptime_seconds']}s")
    print(f"  contexts={data['contexts_loaded']}")
    assert data["status"] == "ok", "healthz failed"
    print("  [PASS]")

    # 2. Metadata
    print("\n[2] GET /v1/metadata")
    data = get("/v1/metadata")
    print(f"  team={data['team_name']}, model={data['model']}")
    assert data["team_name"] == "Om Shete", "metadata team_name wrong"
    print("  [PASS]")

    # 3. Push category context
    print("\n[3] POST /v1/context (category/dentists)")
    cat_data = json.load(open(DATASET_DIR / "categories" / "dentists.json"))
    resp = post("/v1/context", {
        "scope": "category", "context_id": "dentists", "version": 1,
        "payload": cat_data, "delivered_at": "2026-04-26T09:45:00Z"
    })
    print(f"  accepted={resp['accepted']}, ack_id={resp.get('ack_id', '?')}")
    assert resp["accepted"] is True, "context push failed"
    print("  [PASS]")

    # 4. Push same version again (should reject)
    print("\n[4] POST /v1/context (same version -- idempotency check)")
    resp = post("/v1/context", {
        "scope": "category", "context_id": "dentists", "version": 1,
        "payload": cat_data, "delivered_at": "2026-04-26T09:45:00Z"
    })
    print(f"  accepted={resp['accepted']}, reason={resp.get('reason', '?')}")
    assert resp["accepted"] is False, "idempotency check failed"
    print("  [PASS]")

    # 5. Push merchant context
    print("\n[5] POST /v1/context (merchant/m_001_drmeera)")
    merchants = json.load(open(DATASET_DIR / "merchants_seed.json"))["merchants"]
    m001 = merchants[0]
    resp = post("/v1/context", {
        "scope": "merchant", "context_id": m001["merchant_id"], "version": 1,
        "payload": m001, "delivered_at": "2026-04-26T09:45:30Z"
    })
    print(f"  accepted={resp['accepted']}")
    assert resp["accepted"] is True
    print("  [PASS]")

    # 6. Push trigger context
    print("\n[6] POST /v1/context (trigger/trg_001_research_digest)")
    triggers = json.load(open(DATASET_DIR / "triggers_seed.json"))["triggers"]
    trg001 = triggers[0]
    resp = post("/v1/context", {
        "scope": "trigger", "context_id": trg001["id"], "version": 1,
        "payload": trg001, "delivered_at": "2026-04-26T10:32:00Z"
    })
    print(f"  accepted={resp['accepted']}")
    assert resp["accepted"] is True
    print("  [PASS]")

    # 7. Tick with no API key (will fail on LLM call but should not crash)
    print("\n[7] POST /v1/tick")
    try:
        resp = post("/v1/tick", {
            "now": "2026-04-26T10:35:00Z",
            "available_triggers": [trg001["id"]]
        })
        actions = resp.get("actions", [])
        print(f"  actions returned: {len(actions)}")
        if actions:
            for a in actions:
                print(f"    -> merchant={a.get('merchant_id', '?')[:30]}")
                body_preview = a.get('body', '')[:80]
                print(f"      body={body_preview}...")
                print(f"      cta={a.get('cta', '?')}")
        print("  [PASS] (tick responded)")
    except Exception as e:
        print(f"  [WARN] Tick returned error: {e}")
        print("  (Expected if GROQ_API_KEY not set)")

    # 8. Reply endpoint (hostile)
    print("\n[8] POST /v1/reply (hostile message)")
    resp = post("/v1/reply", {
        "conversation_id": "conv_test_hostile",
        "merchant_id": m001["merchant_id"],
        "customer_id": None,
        "from_role": "merchant",
        "message": "Stop messaging me. Not interested.",
        "received_at": "2026-04-26T10:42:00Z",
        "turn_number": 2
    })
    print(f"  action={resp.get('action', '?')}")
    rationale_preview = resp.get('rationale', '')[:80]
    print(f"  rationale={rationale_preview}")
    assert resp.get("action") == "end", f"hostile should end, got: {resp.get('action')}"
    print("  [PASS]")

    # 9. Reply endpoint (auto-reply x3)
    print("\n[9] POST /v1/reply (auto-reply x3)")
    auto_msg = "Thank you for contacting us! Our team will respond shortly."
    for i in range(1, 4):
        resp = post("/v1/reply", {
            "conversation_id": "conv_test_auto",
            "merchant_id": m001["merchant_id"],
            "from_role": "merchant",
            "message": auto_msg,
            "received_at": f"2026-04-26T10:4{i}:00Z",
            "turn_number": i + 1
        })
        action = resp.get("action", "?")
        print(f"  Turn {i}: action={action}")
    assert resp.get("action") == "end", "3rd auto-reply should end"
    print("  [PASS]")

    # 10. Healthz with contexts loaded
    print("\n[10] GET /v1/healthz (after context push)")
    data = get("/v1/healthz")
    print(f"  contexts={data['contexts_loaded']}")
    assert data["contexts_loaded"]["category"] >= 1
    assert data["contexts_loaded"]["merchant"] >= 1
    assert data["contexts_loaded"]["trigger"] >= 1
    print("  [PASS]")

    print("\n" + "=" * 60)
    print("ALL ENDPOINT TESTS PASSED!")
    print("=" * 60)


if __name__ == "__main__":
    main()

