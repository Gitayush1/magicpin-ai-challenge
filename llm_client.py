"""
LLM client abstraction for the Vera bot.
Supports Gemini (primary), with fallback architecture for other providers.
"""
import json
import re
import time
import logging
from typing import Optional
from urllib import request as urlrequest, error as urlerror

from config import LLM_PROVIDER, LLM_API_KEY, LLM_MODEL, LLM_TEMPERATURE, LLM_MAX_TOKENS, LLM_TIMEOUT

logger = logging.getLogger(__name__)


class LLMClient:
    """Unified LLM client with JSON output parsing."""

    def __init__(self):
        self.provider = LLM_PROVIDER
        self.api_key = LLM_API_KEY
        self.model = LLM_MODEL or self._default_model()
        self.temperature = LLM_TEMPERATURE
        self.max_tokens = LLM_MAX_TOKENS
        self.timeout = LLM_TIMEOUT

    def _default_model(self) -> str:
        defaults = {
            "gemini": "gemini-2.5-flash",
            "openai": "gpt-4o-mini",
            "anthropic": "claude-3-5-sonnet-20241022",
            "deepseek": "deepseek-chat",
            "groq": "llama-3.1-70b-versatile",
        }
        return defaults.get(self.provider, "gemini-2.5-flash")

    def complete(self, prompt: str, system: str = "") -> str:
        """Send a prompt to the LLM and return the raw text response."""
        dispatch = {
            "gemini": self._complete_gemini,
            "openai": self._complete_openai,
            "anthropic": self._complete_anthropic,
            "deepseek": self._complete_deepseek,
            "groq": self._complete_groq,
        }
        fn = dispatch.get(self.provider)
        if not fn:
            raise ValueError(f"Unsupported LLM provider: {self.provider}")

        # One retry with backoff
        for attempt in range(2):
            try:
                return fn(prompt, system)
            except Exception as e:
                if attempt == 0:
                    logger.warning(f"LLM call failed (attempt 1), retrying: {e}")
                    time.sleep(1)
                else:
                    raise

    def complete_json(self, prompt: str, system: str = "") -> dict:
        """Send a prompt and parse the response as JSON."""
        raw = self.complete(prompt, system)
        return self._parse_json(raw)

    def _parse_json(self, text: str) -> dict:
        """Extract JSON from LLM response, handling truncation and code blocks."""
        text = text.strip()

        # Try direct parse first
        if text.startswith("{"):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                pass

        # Try extracting from code block
        code_block = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?```', text)
        if code_block:
            try:
                return json.loads(code_block.group(1).strip())
            except json.JSONDecodeError:
                pass

        # Try finding first { ... } block
        match = re.search(r'\{[\s\S]*\}', text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass

        # Try to repair truncated JSON (common with token limits)
        match = re.search(r'\{[\s\S]*', text)
        if match:
            repaired = self._repair_truncated_json(match.group())
            if repaired:
                return repaired

        logger.error(f"Failed to parse JSON from LLM response: {text[:300]}")
        return {}

    def _repair_truncated_json(self, text: str) -> Optional[dict]:
        """Attempt to repair truncated JSON by closing open structures."""
        # Try increasingly aggressive repairs
        repairs = [
            text + '"}',           # close string + object
            text + '"}]}',         # close string + array + object
            text + '"}\n}',        # close string + nested object
            text + '" }',          # close string + object
            text + '}',            # just close object
        ]

        # Also try stripping the last incomplete key-value pair
        # Find the last complete key-value and close after it
        last_comma = text.rfind('",')
        if last_comma > 0:
            truncated = text[:last_comma + 1]  # up to and including the quote
            repairs.extend([
                truncated + '}',
                truncated + '\n}',
            ])

        # Try stripping to last complete value
        last_quote = text.rfind('"')
        if last_quote > 0:
            # Check if this is the end of a value (not a key)
            after = text[last_quote + 1:].strip()
            if not after or after.startswith(',') or after.startswith('}'):
                repairs.append(text[:last_quote + 1] + '}')

        for candidate in repairs:
            try:
                result = json.loads(candidate)
                if isinstance(result, dict) and result.get("body"):
                    logger.info("Repaired truncated JSON successfully")
                    return result
            except json.JSONDecodeError:
                continue

        return None

    # ---- Provider implementations ----

    def _complete_gemini(self, prompt: str, system: str = "") -> str:
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        body = json.dumps({
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_tokens,
                "responseMimeType": "application/json",
            }
        }).encode("utf-8")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        req = urlrequest.Request(url, data=body, headers={"Content-Type": "application/json"})
        resp = urlrequest.urlopen(req, timeout=self.timeout)
        data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]

    def _complete_openai(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")

        req = urlrequest.Request(
            "https://api.openai.com/v1/chat/completions",
            data=body,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        )
        resp = urlrequest.urlopen(req, timeout=self.timeout)
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    def _complete_anthropic(self, prompt: str, system: str = "") -> str:
        body_dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            body_dict["system"] = system

        req = urlrequest.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(body_dict).encode("utf-8"),
            headers={
                "x-api-key": self.api_key,
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01",
            }
        )
        resp = urlrequest.urlopen(req, timeout=self.timeout)
        data = json.loads(resp.read().decode("utf-8"))
        return data["content"][0]["text"]

    def _complete_deepseek(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        req = urlrequest.Request(
            "https://api.deepseek.com/v1/chat/completions",
            data=json.dumps({
                "model": self.model, "messages": messages,
                "temperature": self.temperature, "max_tokens": self.max_tokens
            }).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        )
        resp = urlrequest.urlopen(req, timeout=self.timeout)
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]

    def _complete_groq(self, prompt: str, system: str = "") -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        req = urlrequest.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps({
                "model": self.model, "messages": messages,
                "temperature": self.temperature, "max_tokens": self.max_tokens
            }).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        )
        resp = urlrequest.urlopen(req, timeout=self.timeout)
        data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]


# Singleton
_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
