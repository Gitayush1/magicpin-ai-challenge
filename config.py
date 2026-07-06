"""
Central configuration for the Vera bot.
Edit these values or set via environment variables.
"""
import os

# LLM Configuration
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-2.5-flash")
LLM_TEMPERATURE = 0.0  # deterministic output required by challenge
LLM_MAX_TOKENS = 2048
LLM_TIMEOUT = 25  # seconds — leaves 5s buffer within 30s budget

# Server Configuration
BOT_PORT = int(os.getenv("PORT", "8080"))
BOT_HOST = "0.0.0.0"

# Team Metadata
TEAM_NAME = "ByteBuilders"
TEAM_MEMBERS = ["Ayush Singh"]
CONTACT_EMAIL = "ayush@example.com"
BOT_VERSION = "1.0.0"
APPROACH = "Trigger-kind dispatch composer with Gemini LLM, rule-based reply classification, and context-grounded prompting"
