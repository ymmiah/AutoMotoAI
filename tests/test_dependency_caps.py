"""opentelemetry-api 1.46.0 breaks fastapi 0.165.x: every request raises
``TypeError: get_logger() takes 1 positional argument``. Keep the cap until fastapi supports it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_opentelemetry_api_is_capped_below_the_breaking_release():
    for name in ("pyproject.toml", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "opentelemetry-api<1.46" in text, name
