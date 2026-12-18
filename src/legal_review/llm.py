"""Optional LLM for the rare cases the rules cannot decide. Stdlib only, OpenAI-compatible.

--llm none (default) runs fully offline. --llm MODEL uses POST {OPENAI_BASE_URL}/chat/completions with
OPENAI_API_KEY. --llm-profile PROFILE instead uses databricks-sdk's own auth and its OpenAI client (imported
lazily), e.g. profile shm-shed with model databricks-claude-sonnet-5-5. No temperature is ever sent.
"""
import json
import os
import re
import urllib.request


def _text(content):
    """Some served models return a list of content parts instead of a string."""
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return content or ""


class LLM:
    def __init__(self, model, base_url=None, api_key=None, client=None):
        self.model, self.client = model, client
        self.base = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.key = api_key or os.environ.get("OPENAI_API_KEY", "")

    def complete(self, system, user, max_tokens=900):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if self.client is not None:  # databricks-sdk OpenAI client: no temperature
            resp = self.client.chat.completions.create(model=self.model, max_tokens=max_tokens, messages=messages)
            return _text(resp.choices[0].message.content)
        body = {"model": self.model, "max_tokens": max_tokens, "messages": messages}
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        with urllib.request.urlopen(req, timeout=120) as resp:
            return _text(json.loads(resp.read())["choices"][0]["message"]["content"])

    def json(self, system, user):
        text = self.complete(system, user + "\nReply with a single JSON object and nothing else.")
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


def from_arg(model, profile=None):
    """None for --llm none. Otherwise a model on OPENAI_BASE_URL, or on a Databricks profile's serving endpoints."""
    if model in (None, "", "none"):
        return None
    if profile:
        from databricks.sdk import WorkspaceClient  # optional dependency, only for --llm-profile
        return LLM(model, client=WorkspaceClient(profile=profile).serving_endpoints.get_open_ai_client())
    return LLM(model)
