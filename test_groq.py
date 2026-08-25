"""Test Groq chat models."""
import httpx
import json
import asyncio

import os
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

async def test_model(model_id):
    print(f"\nTesting: {model_id}")
    print("-" * 50)
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": "You are Vera, a merchant growth assistant. Reply in JSON format."},
            {"role": "user", "content": 'Compose a short WhatsApp message for a dentist named Dr. Meera about a new research paper. Reply with JSON: {"body": "the message", "cta": "open_ended"}'}
        ],
        "temperature": 0,
        "max_tokens": 300
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                json=payload,
                headers=headers,
            )
            print(f"Status: {resp.status_code}")
            if resp.status_code == 200:
                data = resp.json()
                content = data['choices'][0]['message']['content']
                print(f"Model used: {data.get('model', '?')}")
                print(f"Response:\n{content}")
                usage = data.get('usage', {})
                print(f"Tokens: prompt={usage.get('prompt_tokens')}, completion={usage.get('completion_tokens')}")
            else:
                print(f"Error: {resp.text[:300]}")
        except Exception as e:
            print(f"Error: {e}")

async def main():
    for model in ["openai/gpt-oss-120b", "qwen/qwen3.6-27b", "groq/compound-mini"]:
        await test_model(model)

asyncio.run(main())
