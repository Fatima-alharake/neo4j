"""Configuration management for Hardware_Checker."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _get_setting(key: str, default: str = "") -> str:
    """Read a setting from environment variables, falling back to Streamlit secrets."""
    val = os.getenv(key)
    if val:
        return val.strip()
    try:
        import streamlit as st

        if key in st.secrets:
            return str(st.secrets[key]).strip()
        for section in st.secrets.values():
            if hasattr(section, "get") and key in section:
                return str(section[key]).strip()
    except Exception:
        pass
    return default


@dataclass
class AppConfig:
    """Application settings loaded from environment variables or Streamlit secrets."""

    neo4j_uri: str = field(default_factory=lambda: _get_setting("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(
        default_factory=lambda: _get_setting("NEO4J_USER") or _get_setting("NEO4J_USERNAME", "neo4j")
    )
    neo4j_password: str = field(default_factory=lambda: _get_setting("NEO4J_PASSWORD", "password"))
    openai_api_key: str = field(default_factory=lambda: _get_setting("OPENAI_API_KEY", ""))
    mistral_api_key: str = field(default_factory=lambda: _get_setting("MISTRAL_API_KEY", ""))
    google_api_key: str = field(
        default_factory=lambda: _get_setting("GOOGLE_API_KEY") or _get_setting("GEMINI_API_KEY", "")
    )
    llm_provider: str = field(default_factory=lambda: _get_setting("LLM_PROVIDER", "auto"))
    llm_model: str = field(
        default_factory=lambda: (
            _get_setting("LLM_MODEL")
            or _get_setting("MISTRAL_MODEL")
            or _get_setting("GEMINI_MODEL", "")
        )
    )

    @property
    def sample_specs_dir(self) -> Path:
        return PROJECT_ROOT / "data" / "sample_specs"
