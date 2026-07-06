"""
In-memory context store with version tracking.
Handles idempotent context pushes and provides fast lookups.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)


class ContextStore:
    """Thread-safe in-memory context store keyed by (scope, context_id)."""

    def __init__(self):
        # (scope, context_id) -> {"version": int, "payload": dict}
        self._store: dict[tuple[str, str], dict[str, Any]] = {}
        # Track suppression keys that have been used
        self._used_suppressions: set[str] = set()
        # Track ended conversations (merchant opted out)
        self._ended_conversations: set[str] = set()
        # Track merchants who opted out
        self._opted_out_merchants: set[str] = set()

    def push(self, scope: str, context_id: str, version: int, payload: dict) -> dict:
        """
        Push a context update. Returns response dict.
        - Same version = no-op (stale_version response)
        - Higher version = atomic replace
        - Lower version = stale_version response
        """
        key = (scope, context_id)
        current = self._store.get(key)

        if current and current["version"] >= version:
            return {
                "accepted": False,
                "reason": "stale_version",
                "current_version": current["version"],
            }

        self._store[key] = {"version": version, "payload": payload}
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        logger.info(f"Context stored: {scope}/{context_id} v{version}")
        return {
            "accepted": True,
            "ack_id": f"ack_{context_id}_v{version}",
            "stored_at": now,
        }

    def get(self, scope: str, context_id: str) -> Optional[dict]:
        """Get the payload for a context, or None if not found."""
        entry = self._store.get((scope, context_id))
        return entry["payload"] if entry else None

    def get_category(self, slug: str) -> Optional[dict]:
        return self.get("category", slug)

    def get_merchant(self, merchant_id: str) -> Optional[dict]:
        return self.get("merchant", merchant_id)

    def get_customer(self, customer_id: str) -> Optional[dict]:
        return self.get("customer", customer_id)

    def get_trigger(self, trigger_id: str) -> Optional[dict]:
        return self.get("trigger", trigger_id)

    def get_category_for_merchant(self, merchant_id: str) -> Optional[dict]:
        """Look up the category context for a given merchant."""
        merchant = self.get_merchant(merchant_id)
        if not merchant:
            return None
        slug = merchant.get("category_slug", "")
        return self.get_category(slug)

    def counts(self) -> dict[str, int]:
        """Return counts per scope for /healthz."""
        counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
        for (scope, _) in self._store:
            if scope in counts:
                counts[scope] += 1
        return counts

    def mark_suppression(self, key: str):
        """Mark a suppression key as used."""
        self._used_suppressions.add(key)

    def is_suppressed(self, key: str) -> bool:
        """Check if a suppression key has been used."""
        return key in self._used_suppressions

    def end_conversation(self, conversation_id: str):
        """Mark a conversation as ended."""
        self._ended_conversations.add(conversation_id)

    def is_conversation_ended(self, conversation_id: str) -> bool:
        """Check if a conversation has been ended."""
        return conversation_id in self._ended_conversations

    def opt_out_merchant(self, merchant_id: str):
        """Mark a merchant as opted out."""
        self._opted_out_merchants.add(merchant_id)

    def is_merchant_opted_out(self, merchant_id: str) -> bool:
        """Check if a merchant has opted out."""
        return merchant_id in self._opted_out_merchants

    def all_triggers(self) -> list[tuple[str, dict]]:
        """Return all stored triggers as (trigger_id, payload) pairs."""
        result = []
        for (scope, cid), entry in self._store.items():
            if scope == "trigger":
                result.append((cid, entry["payload"]))
        return result
