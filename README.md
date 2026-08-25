# Vera AI Challenge — Submission by Om Shete

## Approach

**Architecture**: Single-prompt composer with trigger-kind routing and fast-path classification.

The bot is a stateful FastAPI server that:
1. **Stores context** in-memory with version tracking and atomic replacement
2. **Composes messages** via Groq API (`openai/gpt-oss-120b`, temperature=0 for determinism)
3. **Routes by trigger kind** — each of 20+ trigger kinds gets specialized prompt guidance (research digest needs source-citation framing; recall reminders need slot-offering framing; competitor alerts need voyeur-curiosity framing)
4. **Handles multi-turn** with fast-path classification before LLM calls:
   - **Auto-reply detection**: Pattern matching on canned phrases (1st → acknowledge, 2nd → wait 24h, 3rd → end). No LLM call needed.
   - **Hostile/opt-out**: Pattern matching exits immediately.
   - **Intent transitions**: LLM-handled with explicit "switch to ACTION mode" instructions.

## Model Choice

**Groq + openai/gpt-oss-120b** — chosen for:
- Fast inference (~1-3s per call, well within 30s budget)
- Strong Hindi-English code-mixing capability
- Good instruction following for JSON output
- Free tier sufficient for challenge evaluation

## Setup & Running

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set your Groq API key
export GROQ_API_KEY=gsk_your_key_here
# Or add it to .env file

# 3. Start the bot
uvicorn bot:app --host 0.0.0.0 --port 8080

# 4. Run endpoint tests
python test_endpoints.py

# 5. Run judge simulator (set LLM config in judge_simulator.py first)
python magicpin-ai-challenge/judge_simulator.py
```

## Key Design Decisions

1. **Anti-hallucination**: Every prompt explicitly instructs "ONLY use data from provided contexts. Do NOT fabricate any facts." Category voice taboos are injected per-vertical.

2. **Suppression dedup**: Suppression keys are tracked in-memory. Once a trigger is acted on, its key is marked — preventing duplicate sends even if the judge re-pushes the same trigger.

3. **Anti-repetition**: Sent message bodies are tracked per-conversation. If the LLM produces a duplicate, the bot falls back to `wait` instead of sending.

4. **Urgency prioritization**: When multiple triggers are available in a tick, they're sorted by urgency (5 = highest) and processed in order, up to the 20-action cap.

5. **Context adaptation**: New context versions atomically replace old ones. The composer always reads the latest state, so injected digest items and performance updates are automatically reflected.

## Tradeoffs

- **In-memory state**: Acceptable per spec ("Storing in memory is fine; just don't restart between calls"). Simple, fast, no persistence overhead.
- **Single LLM call per composition**: Could add a validation pass, but staying within the 30s timeout is more important.
- **No retrieval/embedding**: The contexts are small enough that full-context prompting works. Embedding + retrieval would add latency without clear benefit for this dataset size.

## What I Would Add With More Time

- Redis-backed state for crash resilience
- Multi-turn cadence planning (sequence optimization across a 24h window)
- Prompt A/B testing framework with version tracking
- Language detection per turn (merchant may switch mid-conversation)
