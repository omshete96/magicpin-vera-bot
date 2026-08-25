"""
magicpin AI Challenge — Vera Bot Server
========================================
FastAPI server implementing the 5 required endpoints for the judge harness.

Endpoints:
  GET  /v1/healthz   — Liveness probe
  GET  /v1/metadata  — Bot identity
  POST /v1/context   — Receive context pushes (category, merchant, customer, trigger)
  POST /v1/tick      — Periodic wake-up; bot decides what to send
  POST /v1/reply     — Handle merchant/customer replies in conversations

Usage:
  export GROQ_API_KEY=gsk_your_key_here
  uvicorn bot:app --host 0.0.0.0 --port 8080
"""

import os
import time
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import FastAPI
from pydantic import BaseModel

from composer import compose_message, compose_reply

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("vera.bot")

app = FastAPI(title="Vera AI Challenge Bot", version="1.0.0")

# ─────────────────────────────────────────────────────────────────────
# IN-MEMORY STATE
# ─────────────────────────────────────────────────────────────────────

START_TIME = time.time()

# (scope, context_id) -> {"version": int, "payload": dict}
contexts: dict[tuple[str, str], dict] = {}

# conversation_id -> {"turns": list, "merchant_id": str, "customer_id": str|None,
#                      "trigger_id": str, "sent_bodies": set, "ended": bool}
conversations: dict[str, dict] = {}

# Set of suppression keys that have been used (prevent re-sends)
used_suppressions: set[str] = set()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
           f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def _get_context(scope: str, context_id: str) -> Optional[dict]:
    """Get the payload for a stored context."""
    entry = contexts.get((scope, context_id))
    return entry["payload"] if entry else None


def _get_category_for_merchant(merchant: dict) -> Optional[dict]:
    """Look up the category context for a merchant."""
    cat_slug = merchant.get("category_slug", "")
    return _get_context("category", cat_slug)


def _count_contexts() -> dict:
    """Count stored contexts by scope."""
    counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
    for (scope, _) in contexts:
        if scope in counts:
            counts[scope] += 1
    return counts


# ─────────────────────────────────────────────────────────────────────
# ENDPOINT: GET /v1/healthz
# ─────────────────────────────────────────────────────────────────────

@app.get("/v1/healthz")
async def healthz():
    return {
        "status": "ok",
        "uptime_seconds": int(time.time() - START_TIME),
        "contexts_loaded": _count_contexts(),
    }


# ─────────────────────────────────────────────────────────────────────
# ENDPOINT: GET /v1/metadata
# ─────────────────────────────────────────────────────────────────────

@app.get("/v1/metadata")
async def metadata():
    return {
        "team_name": "Om Shete",
        "team_members": ["Om Shete"],
        "model": "openai/gpt-oss-120b (via Groq)",
        "approach": "4-context composer with trigger-kind routing, auto-reply detection, "
                    "intent-transition handling, and anti-hallucination grounding. "
                    "Each trigger kind gets specialized prompt guidance. "
                    "Fast-path classification for auto-replies and hostile messages.",
        "contact_email": "omshete@example.com",
        "version": "1.0.0",
        "submitted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


# ─────────────────────────────────────────────────────────────────────
# ENDPOINT: POST /v1/context
# ─────────────────────────────────────────────────────────────────────

class ContextBody(BaseModel):
    scope: str
    context_id: str
    version: int
    payload: dict[str, Any]
    delivered_at: str


@app.post("/v1/context")
async def push_context(body: ContextBody):
    valid_scopes = {"category", "merchant", "customer", "trigger"}
    if body.scope not in valid_scopes:
        return {"accepted": False, "reason": "invalid_scope",
                "details": f"scope must be one of {valid_scopes}"}

    key = (body.scope, body.context_id)
    existing = contexts.get(key)

    # Idempotency: reject if we already have this version or higher
    if existing and existing["version"] >= body.version:
        if existing["version"] == body.version:
            # Same version re-push — return 409 as per spec
            return {"accepted": False, "reason": "stale_version",
                    "current_version": existing["version"]}
        else:
            return {"accepted": False, "reason": "stale_version",
                    "current_version": existing["version"]}

    # Store (replace atomically)
    contexts[key] = {"version": body.version, "payload": body.payload}
    logger.info("Context stored: %s/%s v%d", body.scope, body.context_id, body.version)

    return {
        "accepted": True,
        "ack_id": f"ack_{body.context_id}_v{body.version}",
        "stored_at": _now_iso(),
    }


# ─────────────────────────────────────────────────────────────────────
# ENDPOINT: POST /v1/tick
# ─────────────────────────────────────────────────────────────────────

class TickBody(BaseModel):
    now: str
    available_triggers: list[str] = []


@app.post("/v1/tick")
async def tick(body: TickBody):
    actions = []

    # Sort triggers by urgency (highest first) and process up to 20
    trigger_entries = []
    for trg_id in body.available_triggers:
        trg_payload = _get_context("trigger", trg_id)
        if not trg_payload:
            continue
        urgency = trg_payload.get("urgency", 1)
        trigger_entries.append((urgency, trg_id, trg_payload))

    trigger_entries.sort(key=lambda x: x[0], reverse=True)

    for urgency, trg_id, trg_payload in trigger_entries[:20]:
        # Check suppression
        sup_key = trg_payload.get("suppression_key", "")
        if sup_key and sup_key in used_suppressions:
            logger.info("Skipping trigger %s — suppressed (%s)", trg_id, sup_key)
            continue

        # Resolve merchant
        merchant_id = trg_payload.get("merchant_id", "")
        merchant = _get_context("merchant", merchant_id)
        if not merchant:
            logger.warning("Trigger %s references unknown merchant %s", trg_id, merchant_id)
            continue

        # Resolve category
        category = _get_category_for_merchant(merchant)
        if not category:
            logger.warning("No category for merchant %s", merchant_id)
            continue

        # Resolve customer (if customer-scoped)
        customer = None
        customer_id = trg_payload.get("customer_id")
        if customer_id:
            customer = _get_context("customer", customer_id)

        # Check if we already have an active conversation for this merchant+trigger
        conv_id = f"conv_{merchant_id}_{trg_id}"
        if conv_id in conversations and not conversations[conv_id].get("ended", False):
            continue

        try:
            result = await compose_message(category, merchant, trg_payload, customer)
        except Exception as e:
            logger.error("Composition failed for %s: %s", trg_id, e)
            continue

        if not result.get("body"):
            continue

        # Mark suppression
        if sup_key:
            used_suppressions.add(sup_key)

        # Create conversation state
        conversations[conv_id] = {
            "turns": [
                {"from": "vera", "body": result["body"], "ts": body.now}
            ],
            "merchant_id": merchant_id,
            "customer_id": customer_id,
            "trigger_id": trg_id,
            "sent_bodies": {result["body"]},
            "ended": False,
        }

        # Build template params from the body (simple split for template compliance)
        body_text = result["body"]
        merchant_name = merchant.get("identity", {}).get("name", "Merchant")
        template_params = [merchant_name]
        # Split body into ~2 parts for template params
        if len(body_text) > 50:
            mid = len(body_text) // 2
            # Find nearest space
            space_idx = body_text.find(" ", mid)
            if space_idx > 0:
                template_params.append(body_text[:space_idx])
                template_params.append(body_text[space_idx + 1:])
            else:
                template_params.append(body_text)
        else:
            template_params.append(body_text)

        actions.append({
            "conversation_id": conv_id,
            "merchant_id": merchant_id,
            "customer_id": customer_id,
            "send_as": result.get("send_as", "vera"),
            "trigger_id": trg_id,
            "template_name": f"vera_{trg_payload.get('kind', 'generic')}_v1",
            "template_params": template_params,
            "body": body_text,
            "cta": result.get("cta", "open_ended"),
            "suppression_key": result.get("suppression_key", ""),
            "rationale": result.get("rationale", ""),
        })

        logger.info("Action: %s → %s (%s)", trg_id, merchant_id,
                     result.get("cta", "?"))

    return {"actions": actions}


# ─────────────────────────────────────────────────────────────────────
# ENDPOINT: POST /v1/reply
# ─────────────────────────────────────────────────────────────────────

class ReplyBody(BaseModel):
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str
    message: str
    received_at: str
    turn_number: int


@app.post("/v1/reply")
async def reply(body: ReplyBody):
    conv_id = body.conversation_id
    merchant_id = body.merchant_id or ""

    # Get or create conversation state
    if conv_id not in conversations:
        conversations[conv_id] = {
            "turns": [],
            "merchant_id": merchant_id,
            "customer_id": body.customer_id,
            "trigger_id": "",
            "sent_bodies": set(),
            "ended": False,
        }

    conv = conversations[conv_id]

    # Record the incoming message
    conv["turns"].append({
        "from": body.from_role,
        "body": body.message,
        "ts": body.received_at,
    })

    # If conversation was already ended, just acknowledge
    if conv.get("ended", False):
        return {
            "action": "end",
            "rationale": "Conversation was already closed.",
        }

    # Resolve merchant context
    merchant = _get_context("merchant", merchant_id) or {}
    category = _get_category_for_merchant(merchant) or {}

    try:
        result = await compose_reply(
            conversation_turns=conv["turns"],
            merchant_message=body.message,
            merchant=merchant,
            category=category,
        )
    except Exception as e:
        logger.error("Reply composition failed: %s", e)
        result = {
            "action": "send",
            "body": "Noted, let me check on that.",
            "cta": "none",
            "wait_seconds": 0,
            "rationale": f"Fallback due to error: {e}",
        }

    action = result.get("action", "send")

    # Anti-repetition check
    if action == "send":
        reply_body = result.get("body", "")
        if reply_body in conv["sent_bodies"]:
            # Don't send duplicate — wait instead
            action = "wait"
            result["wait_seconds"] = 3600
            result["rationale"] = "Avoiding duplicate message. Waiting 1 hour."
            result["body"] = ""
        else:
            conv["sent_bodies"].add(reply_body)
            conv["turns"].append({
                "from": "vera",
                "body": reply_body,
                "ts": _now_iso(),
            })

    if action == "end":
        conv["ended"] = True

    response = {"action": action, "rationale": result.get("rationale", "")}

    if action == "send":
        response["body"] = result.get("body", "")
        response["cta"] = result.get("cta", "none")
    elif action == "wait":
        response["wait_seconds"] = result.get("wait_seconds", 1800)

    return response


# ─────────────────────────────────────────────────────────────────────
# OPTIONAL: POST /v1/teardown — wipe state at end of test
# ─────────────────────────────────────────────────────────────────────

@app.post("/v1/teardown")
async def teardown():
    contexts.clear()
    conversations.clear()
    used_suppressions.clear()
    logger.info("State wiped via /v1/teardown")
    return {"status": "wiped"}


# ─────────────────────────────────────────────────────────────────────
# STARTUP
# ─────────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def on_startup():
    api_key = os.environ.get("GROQ_API_KEY", "")
    if not api_key:
        logger.warning("⚠️  GROQ_API_KEY not set! Bot will fail on composition calls.")
    else:
        logger.info("✅ GROQ_API_KEY found. Bot ready.")
    logger.info("🚀 Vera Bot started on port %s", os.environ.get("PORT", "8080"))
