"""
Conversation manager for multi-turn handling.
Tracks conversation state, classifies merchant replies, and manages turn flow.
"""
import re
import logging
from typing import Optional, Any
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Auto-reply detection patterns
AUTO_REPLY_PATTERNS = [
    r"thank you for contacting",
    r"thanks for reaching out",
    r"our team will respond",
    r"we will get back to you",
    r"your message has been received",
    r"automated (?:reply|response|message)",
    r"i am an automated assistant",
    r"(?:currently|we are) (?:unavailable|busy|away)",
    r"working hours",
    r"will revert (?:shortly|soon|back)",
    r"aapki jaankari.*shukriya",
    r"team tak pahuncha",
    r"shukriya.*message",
]

# Hostile / opt-out patterns
HOSTILE_PATTERNS = [
    r"stop\b",
    r"(?:don'?t|do not) (?:message|contact|bother|disturb)",
    r"not interested",
    r"spam",
    r"useless",
    r"stop messaging",
    r"unsubscribe",
    r"leave me alone",
    r"go away",
    r"(?:fuck|shit|damn|hell)\b",
    r"bakwas",
    r"band karo",
    r"pareshan mat karo",
]

# Intent commitment patterns
INTENT_PATTERNS = [
    r"\byes\b",
    r"\bhaan\b",
    r"\bha\b",
    r"\bok\b",
    r"\bokay\b",
    r"let'?s do it",
    r"go ahead",
    r"proceed",
    r"confirm",
    r"kar do",
    r"chalo",
    r"theek hai",
    r"done",
    r"what'?s next",
    r"kya karna hai",
    r"start (?:karo|kar do|it)",
    r"send (?:it|them|me|karo|kar do)",
    r"please (?:send|draft|do|start|share)",
]

# Off-topic detection patterns
OFF_TOPIC_PATTERNS = [
    r"gst\b",
    r"income tax",
    r"(?:file|filing|return)\b.*(?:tax|gst)",
    r"loan\b",
    r"(?:personal|home|car)\s+loan",
    r"insurance",
    r"passport",
    r"visa\b",
    r"flight",
    r"train ticket",
    r"weather\b",
    r"cricket score",
]


class ConversationState:
    """State for a single conversation."""

    def __init__(self, conversation_id: str, merchant_id: str,
                 customer_id: Optional[str], trigger_id: str):
        self.conversation_id = conversation_id
        self.merchant_id = merchant_id
        self.customer_id = customer_id
        self.trigger_id = trigger_id
        self.turns: list[dict[str, Any]] = []
        self.status: str = "active"  # active | waiting | ended
        self.auto_reply_count: int = 0
        self.sent_bodies: set[str] = set()
        self.created_at = datetime.now(timezone.utc).isoformat()

    def add_turn(self, from_role: str, body: str, ts: Optional[str] = None):
        self.turns.append({
            "from": from_role,
            "body": body,
            "ts": ts or datetime.now(timezone.utc).isoformat(),
        })

    def get_conversation_summary(self) -> str:
        """Build a summary of the conversation so far for LLM context."""
        if not self.turns:
            return "No prior messages in this conversation."
        lines = []
        for t in self.turns[-6:]:  # last 6 turns max
            role = "Vera" if t["from"] in ("vera", "bot") else "Merchant"
            lines.append(f"[{role}]: {t['body']}")
        return "\n".join(lines)

    def is_body_repeated(self, body: str) -> bool:
        """Check if this exact body was already sent in this conversation."""
        normalized = body.strip().lower()
        return normalized in self.sent_bodies

    def record_sent(self, body: str):
        """Record a sent message body."""
        self.sent_bodies.add(body.strip().lower())


class ConversationManager:
    """Manages all active conversations."""

    def __init__(self):
        self._conversations: dict[str, ConversationState] = {}

    def get_or_create(self, conversation_id: str, merchant_id: str,
                      customer_id: Optional[str] = None,
                      trigger_id: str = "") -> ConversationState:
        if conversation_id not in self._conversations:
            self._conversations[conversation_id] = ConversationState(
                conversation_id, merchant_id, customer_id, trigger_id
            )
        return self._conversations[conversation_id]

    def get(self, conversation_id: str) -> Optional[ConversationState]:
        return self._conversations.get(conversation_id)

    def classify_reply(self, message: str, conversation: ConversationState) -> str:
        """
        Classify a merchant/customer reply into one of:
        - auto_reply: Canned WhatsApp Business auto-reply
        - hostile: Opt-out or hostile message
        - intent_commit: Merchant commits to an action
        - off_topic: Off-topic question
        - engaged: Normal engaged response
        """
        msg_lower = message.lower().strip()

        # 1. Check for auto-reply
        if self._is_auto_reply(msg_lower):
            conversation.auto_reply_count += 1
            if conversation.auto_reply_count >= 3:
                return "auto_reply_persistent"
            elif conversation.auto_reply_count >= 2:
                return "auto_reply_repeat"
            return "auto_reply_first"

        # Reset auto-reply count on real message
        conversation.auto_reply_count = 0

        # 2. Check for hostile / opt-out
        if self._matches_patterns(msg_lower, HOSTILE_PATTERNS):
            return "hostile"

        # 3. Check for off-topic
        if self._matches_patterns(msg_lower, OFF_TOPIC_PATTERNS):
            # Only if it's clearly off-topic and not just mentioning these words
            return "off_topic"

        # 4. Check for intent commitment
        if self._matches_patterns(msg_lower, INTENT_PATTERNS):
            return "intent_commit"

        # 5. Default: engaged
        return "engaged"

    def _is_auto_reply(self, msg: str) -> bool:
        """Check if message matches auto-reply patterns."""
        return self._matches_patterns(msg, AUTO_REPLY_PATTERNS)

    def _matches_patterns(self, msg: str, patterns: list[str]) -> bool:
        """Check if message matches any pattern in the list."""
        for pattern in patterns:
            if re.search(pattern, msg, re.IGNORECASE):
                return True
        return False

    def build_reply_response(self, classification: str, message: str,
                             conversation: ConversationState) -> Optional[dict]:
        """
        Build a rule-based response for non-engaged classifications.
        Returns None for 'engaged' and 'intent_commit' — those need LLM composition.
        """
        if classification == "auto_reply_first":
            return {
                "action": "send",
                "body": "Looks like an auto-reply 😊 Jab owner dekhe, toh bas 'Yes' reply kar dena for what I shared above.",
                "cta": "binary_yes_no",
                "rationale": "Detected auto-reply (canned greeting). One nudge to surface the message for the owner.",
            }

        if classification == "auto_reply_repeat":
            return {
                "action": "wait",
                "wait_seconds": 86400,
                "rationale": "Same auto-reply received twice. Owner likely not at phone. Waiting 24h before retry.",
            }

        if classification == "auto_reply_persistent":
            return {
                "action": "end",
                "rationale": "Auto-reply received 3+ times. No real engagement signal. Closing conversation.",
            }

        if classification == "hostile":
            return {
                "action": "end",
                "rationale": "Merchant explicitly opted out or expressed frustration. Closing conversation; suppressing future triggers for this merchant.",
            }

        # off_topic, engaged, intent_commit → need LLM
        return None

    def get_active_conversation_ids_for_merchant(self, merchant_id: str) -> list[str]:
        """Get all active conversation IDs for a merchant."""
        return [
            conv.conversation_id
            for conv in self._conversations.values()
            if conv.merchant_id == merchant_id and conv.status == "active"
        ]
