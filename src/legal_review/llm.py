"""OpenAI-compatible chat client, stdlib only.

Works with any endpoint that serves POST {base}/chat/completions: OpenAI, Databricks serving endpoints
(base https://<workspace>/serving-endpoints, see docs/oss-path.md), Ollama, vLLM, LiteLLM.
Env: OPENAI_BASE_URL, OPENAI_API_KEY. The request never carries a temperature (some served models reject it).
"""
import json
import os
import re
import urllib.request


class LLM:
    def __init__(self, model, base_url=None, api_key=None):
        self.model = model
        self.base = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.key = api_key or os.environ.get("OPENAI_API_KEY", "")

    def complete(self, system, user, max_tokens=900):
        body = {"model": self.model, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        with urllib.request.urlopen(req, timeout=120) as resp:
            content = json.loads(resp.read())["choices"][0]["message"]["content"]
        if isinstance(content, list):  # some served models return content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return content or ""

    def json(self, system, user):
        text = self.complete(system, user + "\nReply with a single JSON object and nothing else.")
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


def from_arg(value):
    """--llm none (default) gives None, so every stage runs offline. Any other value is a model name."""
    return None if value in (None, "", "none") else LLM(value)
