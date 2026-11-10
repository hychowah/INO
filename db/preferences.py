"""Persona presets (data/personas/*.md) and the active persona choice."""

import config
from db.chat import get_session, set_session

DEFAULT_PERSONA = "mentor"


def get_available_personas() -> list[str]:
    return sorted(path.stem for path in config.PERSONAS_DIR.glob("*.md")) or [DEFAULT_PERSONA]


def get_persona() -> str:
    stored = get_session("persona")
    return stored if stored in get_available_personas() else DEFAULT_PERSONA


def set_persona(name: str) -> None:
    available = get_available_personas()
    if name not in available:
        raise ValueError(f"Unknown persona {name!r}. Available: {', '.join(available)}")
    set_session("persona", name)


def get_persona_content(name: str | None = None) -> str:
    path = config.PERSONAS_DIR / f"{name or get_persona()}.md"
    if not path.exists():
        path = config.PERSONAS_DIR / f"{DEFAULT_PERSONA}.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""
