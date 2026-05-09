"""
BarkWatcher Configuration Management

Handles loading configuration from YAML and environment variables,
with support for multiple LLM providers (local vLLM, Gemini, Claude).
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv


@dataclass
class ProviderConfig:
    """Configuration for a single LLM provider."""

    type: str
    model: str
    base_url: Optional[str] = None
    api_key: Optional[str] = None


@dataclass
class VLMConfig:
    """Vision-Language Model prompt + decoding settings."""

    max_tokens: int = 200
    workers: int = 4
    prompt_template: str = (
        "Describe this image of a {label} captured by a security camera. "
        "What is the {label} doing? Is there any concerning behavior?"
    )


@dataclass
class EmbeddingConfig:
    """Configuration for embedding model."""

    provider: str = "local"
    model: str = "sentence-transformers/all-MiniLM-L6-v2"


@dataclass
class DatabaseConfig:
    """Database configuration."""

    url: str = "postgresql://barkwatcher:changeme@localhost:5432/barkwatcher"


@dataclass
class FrigateConfig:
    """Frigate NVR configuration."""

    url: str = "http://localhost:5000"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_topic: str = "frigate/events"


@dataclass
class DashboardConfig:
    """Dashboard configuration."""

    title: str = "🐕 BarkWatcher"
    refresh_interval: int = 5


@dataclass
class BehaviorAlert:
    """A single alert behavior rule."""

    name: str
    priority: str
    message: str
    duration_threshold: Optional[float] = None  # seconds; None means trigger on every detection


@dataclass
class AlertsConfig:
    """Alert configuration."""

    enabled: bool = True
    behaviors: list = field(default_factory=list)  # list[BehaviorAlert]


@dataclass
class AudioConfig:
    """Internal audio event topic — mqtt-listener republishes Frigate audio here."""

    mqtt_events_topic: str = "barkwatcher/audio/events"
    mqtt_qos: int = 1
    # dBFS level above which a Frigate audio cycle counts as "loud enough to track".
    # Frigate publishes dBFS continuously (~every 1s) while audio is enabled.
    # -35 dBFS is roughly the level of a dog bark picked up a few metres away.
    dbfs_threshold: float = -35.0


@dataclass
class CalmingAgentConfig:
    """Calming agent configuration."""

    enabled: bool = True
    sounds_dir: str = "sounds"
    sound_filenames: list = field(default_factory=list)  # list[str]
    play_interval_seconds: float = 60.0
    min_session_seconds: float = 20.0
    calm_threshold_seconds: float = 30.0
    max_session_seconds: float = 300.0
    cooldown_seconds: float = 600.0
    tick_seconds: float = 10.0
    trigger_topic: str = "barkwatcher/calming/trigger"
    telegram_enabled: bool = True


_DEFAULT_SUSTAINED_RULES = [
    {
        "event_type": "bark",
        "window_seconds": 300,
        "min_count": 6,
        "cooldown_seconds": 300,
        "priority": "warning",
    },
    {
        "event_type": "whine",
        "window_seconds": 300,
        "min_count": 6,
        "cooldown_seconds": 300,
        "priority": "warning",
    },
    {
        "event_type": "howl",
        "window_seconds": 300,
        "min_count": 4,
        "cooldown_seconds": 300,
        "priority": "warning",
    },
]


@dataclass
class Config:
    """Main application configuration."""

    llm_provider: str = "local"
    providers: dict = field(default_factory=dict)
    vlm: VLMConfig = field(default_factory=VLMConfig)
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    frigate: FrigateConfig = field(default_factory=FrigateConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    sustained_rules: list = field(default_factory=lambda: list(_DEFAULT_SUSTAINED_RULES))
    audio: AudioConfig = field(default_factory=AudioConfig)
    calming_agent: CalmingAgentConfig = field(default_factory=CalmingAgentConfig)

    def get_current_provider(self) -> ProviderConfig:
        """Get the currently configured LLM provider."""
        provider_data = self.providers.get(self.llm_provider, {})
        return ProviderConfig(
            type=provider_data.get("type", "vllm"),
            model=provider_data.get("model", ""),
            base_url=provider_data.get("base_url"),
            api_key=provider_data.get("api_key"),
        )


def _expand_env_vars(value: str) -> str:
    """Expand environment variables in string values."""
    if isinstance(value, str) and "${" in value:
        # Handle ${VAR:-default} syntax
        import re

        pattern = r"\$\{([^}:]+)(?::-([^}]*))?\}"

        def replacer(match):
            var_name = match.group(1)
            default = match.group(2) or ""
            return os.environ.get(var_name, default)

        return re.sub(pattern, replacer, value)
    return value


def _process_config_dict(d: dict) -> dict:
    """Recursively process config dict to expand env vars."""
    result = {}
    for key, value in d.items():
        if isinstance(value, dict):
            result[key] = _process_config_dict(value)
        elif isinstance(value, str):
            result[key] = _expand_env_vars(value)
        else:
            result[key] = value
    return result


def load_config(config_path: Optional[str] = None) -> Config:
    """
    Load configuration from YAML file and environment variables.

    Args:
        config_path: Path to config.yaml. If None, looks in parent directory.

    Returns:
        Config object with all settings.
    """
    # Load .env file
    load_dotenv()

    # Find config file
    if config_path is None:
        config_path = Path(__file__).parent.parent / "config.yaml"
    else:
        config_path = Path(config_path)

    # Load and process YAML
    if config_path.exists():
        with open(config_path) as f:
            raw_config = yaml.safe_load(f)
        config_data = _process_config_dict(raw_config)
    else:
        config_data = {}

    # Override with environment variables
    if os.getenv("LLM_PROVIDER"):
        config_data["llm_provider"] = os.getenv("LLM_PROVIDER")

    # Build provider configs with API keys and env var overrides
    providers = config_data.get("providers", {})

    # Ensure the local/vllm provider exists and picks up VLLM_BASE_URL
    if os.getenv("VLLM_BASE_URL"):
        providers.setdefault("local", {})
        providers["local"].setdefault("type", "vllm")
        providers["local"]["base_url"] = os.getenv("VLLM_BASE_URL")
        providers["local"].setdefault("model", "Qwen/Qwen2.5-VL-7B-Instruct-AWQ")

    if "gemini" in providers:
        providers["gemini"]["api_key"] = os.getenv("GOOGLE_API_KEY")
    if "claude" in providers:
        providers["claude"]["api_key"] = os.getenv("ANTHROPIC_API_KEY")

    # Build config object
    config = Config(
        llm_provider=config_data.get("llm_provider", "local"),
        providers=providers,
    )

    # VLM config
    if "vlm" in config_data:
        vlm_data = config_data["vlm"]
        config.vlm = VLMConfig(
            max_tokens=int(vlm_data.get("max_tokens", config.vlm.max_tokens)),
            workers=int(vlm_data.get("workers", config.vlm.workers)),
            prompt_template=vlm_data.get("prompt_template", config.vlm.prompt_template),
        )

    # Embedding config
    if "embedding" in config_data:
        config.embedding = EmbeddingConfig(**config_data["embedding"])

    # Database config
    if "database" in config_data:
        config.database = DatabaseConfig(**config_data["database"])
    if os.getenv("DATABASE_URL"):
        config.database.url = os.getenv("DATABASE_URL")

    # Frigate config
    if "frigate" in config_data:
        frigate_data = config_data["frigate"]
        mqtt_data = frigate_data.get("mqtt", {})
        config.frigate = FrigateConfig(
            url=frigate_data.get("url", "http://localhost:5000"),
            mqtt_host=mqtt_data.get("host", "localhost"),
            mqtt_port=int(mqtt_data.get("port", 1883)),
            mqtt_topic=mqtt_data.get("topic", "frigate/events"),
        )
    # Env var overrides for Frigate (works even without config.yaml)
    if os.getenv("FRIGATE_URL"):
        config.frigate.url = os.getenv("FRIGATE_URL")
    if os.getenv("FRIGATE_MQTT_HOST"):
        config.frigate.mqtt_host = os.getenv("FRIGATE_MQTT_HOST")
    if os.getenv("FRIGATE_MQTT_PORT"):
        config.frigate.mqtt_port = int(os.getenv("FRIGATE_MQTT_PORT"))

    # Dashboard config
    if "dashboard" in config_data:
        config.dashboard = DashboardConfig(**config_data["dashboard"])

    # Alerts config
    if "alerts" in config_data:
        alert_data = config_data["alerts"]
        behaviors = [
            BehaviorAlert(
                name=b["name"],
                priority=b.get("priority", "info"),
                message=b.get("message", ""),
                duration_threshold=b.get("duration_threshold"),
            )
            for b in alert_data.get("behaviors", [])
        ]
        config.alerts = AlertsConfig(
            enabled=alert_data.get("enabled", True),
            behaviors=behaviors,
        )

    # Audio pipeline config
    if "audio" in config_data:
        mqtt_data = config_data["audio"].get("mqtt", {})
        config.audio = AudioConfig(
            mqtt_events_topic=mqtt_data.get("events_topic", config.audio.mqtt_events_topic),
            mqtt_qos=int(mqtt_data.get("qos", config.audio.mqtt_qos)),
            dbfs_threshold=float(config_data["audio"].get("dbfs_threshold", config.audio.dbfs_threshold)),
        )

    # Sustained behavior rules
    if "sustained_rules" in config_data:
        rules = config_data["sustained_rules"] or []
        if isinstance(rules, list):
            config.sustained_rules = [dict(r) for r in rules]

    # Calming agent config
    if "calming_agent" in config_data:
        ca = config_data["calming_agent"]
        telegram_block = ca.get("telegram", {}) or {}
        _cac = config.calming_agent  # alias to keep lines short
        config.calming_agent = CalmingAgentConfig(
            enabled=ca.get("enabled", True),
            sounds_dir=ca.get("sounds_dir", _cac.sounds_dir),
            sound_filenames=list(ca.get("sound_filenames", [])),
            play_interval_seconds=float(ca.get("play_interval_seconds", _cac.play_interval_seconds)),
            min_session_seconds=float(ca.get("min_session_seconds", _cac.min_session_seconds)),
            calm_threshold_seconds=float(ca.get("calm_threshold_seconds", _cac.calm_threshold_seconds)),
            max_session_seconds=float(ca.get("max_session_seconds", _cac.max_session_seconds)),
            cooldown_seconds=float(ca.get("cooldown_seconds", _cac.cooldown_seconds)),
            tick_seconds=float(ca.get("tick_seconds", _cac.tick_seconds)),
            trigger_topic=ca.get("trigger_topic", _cac.trigger_topic),
            telegram_enabled=bool(telegram_block.get("enabled", True)),
        )

    return config


# Global config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the global config instance (lazy loaded)."""
    global _config
    if _config is None:
        _config = load_config()
    return _config
