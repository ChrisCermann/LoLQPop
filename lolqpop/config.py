"""Loading and validating config.toml."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

FROZEN = bool(getattr(sys, "frozen", False))  # running as LoLQPop.exe (PyInstaller)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# folder of the exe (program files); bundled files are unpacked to a temp dir
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else PROJECT_ROOT
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))


def default_data_dir(frozen: bool = FROZEN, environ: dict[str, str] | None = None) -> Path:
    """Where LoLQPop keeps what it creates: config, log, certificates, debug files.

    The exe: %APPDATA%\\LoLQPop (per user, independent of where the exe is installed).
    From source: the project folder, as before.
    """
    if not frozen:
        return PROJECT_ROOT
    env = os.environ if environ is None else environ
    base = env.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "LoLQPop"


DATA_DIR = default_data_dir()
CONFIG_PATH = DATA_DIR / "config.toml"
# files of versions up to 1.5.x lived next to the exe; copied once to DATA_DIR
LEGACY_FILES = ("config.toml",)
LEGACY_DIRS = ("https",)
EXAMPLE_CONFIG_PATH = BUNDLE_DIR / "config.example.toml"
DEFAULT_LOCKFILE = r"C:\Riot Games\League of Legends\lockfile"


class ConfigError(Exception):
    """Raised with a user-facing (German) message when the config is invalid."""


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8765
    token: str = ""
    public_url: str = ""


@dataclass
class NtfyConfig:
    enabled: bool = True
    server: str = "https://ntfy.sh"
    topic: str = ""


@dataclass
class PushConfig:
    # browser push to the phone (needs the HTTPS app); ntfy works independently
    enabled: bool = True
    # second port with HTTPS for the phone app; 0 = no HTTPS (then no browser push)
    https_port: int = 8767


@dataclass
class ReadyCheckConfig:
    auto_accept: bool = False
    auto_accept_delay: float = 2.0


@dataclass
class ChampSelectConfig:
    favorites: list[str] = field(default_factory=list)


@dataclass
class LobbyConfig:
    notify_join: bool = True
    notify_invite: bool = True


@dataclass
class EndOfGameConfig:
    notify_result: bool = True


@dataclass
class UpdateConfig:
    check: bool = True
    # install new versions by itself (never during a match)
    auto_install: bool = True


@dataclass
class LcuConfig:
    lockfile: str = DEFAULT_LOCKFILE


@dataclass
class Config:
    server: ServerConfig = field(default_factory=ServerConfig)
    ntfy: NtfyConfig = field(default_factory=NtfyConfig)
    push: PushConfig = field(default_factory=PushConfig)
    ready_check: ReadyCheckConfig = field(default_factory=ReadyCheckConfig)
    champ_select: ChampSelectConfig = field(default_factory=ChampSelectConfig)
    lobby: LobbyConfig = field(default_factory=LobbyConfig)
    end_of_game: EndOfGameConfig = field(default_factory=EndOfGameConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    lcu: LcuConfig = field(default_factory=LcuConfig)
    # file the config was loaded from; settings changed in the app are written back there
    path: Path | None = None


_SECTIONS = {
    "server": ServerConfig,
    "ntfy": NtfyConfig,
    "push": PushConfig,
    "ready_check": ReadyCheckConfig,
    "champ_select": ChampSelectConfig,
    "lobby": LobbyConfig,
    "end_of_game": EndOfGameConfig,
    "update": UpdateConfig,
    "lcu": LcuConfig,
}


def _check_type(section: str, key: str, value: Any, expected: Any) -> Any:
    # ints are accepted where floats are expected; bools are not ints here
    if expected is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if expected is int and isinstance(value, bool):
        raise ConfigError(f"[{section}] {key}: Zahl erwartet.")
    if expected == list[str]:
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"[{section}] {key}: Liste von Texten erwartet, z. B. [\"Ahri\", \"Lux\"].")
        return value
    if not isinstance(value, expected):
        names = {str: "Text", int: "Zahl", float: "Zahl", bool: "true/false"}
        raise ConfigError(f"[{section}] {key}: {names.get(expected, expected)} erwartet.")
    return value


def parse_config(data: dict[str, Any]) -> Config:
    unknown_sections = set(data) - set(_SECTIONS)
    if unknown_sections:
        raise ConfigError(f"Unbekannter Abschnitt in config.toml: {', '.join(sorted(unknown_sections))}")

    parsed: dict[str, Any] = {}
    for name, cls in _SECTIONS.items():
        raw = data.get(name, {})
        if not isinstance(raw, dict):
            raise ConfigError(f"[{name}] muss ein Abschnitt sein.")
        types = {f.name: f.type for f in fields(cls)}
        unknown = set(raw) - set(types)
        if unknown:
            raise ConfigError(f"Unbekannter Schlüssel in [{name}]: {', '.join(sorted(unknown))}")
        # dataclass field types are strings because of "from __future__ import annotations"
        type_map = {"str": str, "int": int, "float": float, "bool": bool, "list[str]": list[str]}
        values = {k: _check_type(name, k, v, type_map[types[k]]) for k, v in raw.items()}
        parsed[name] = cls(**values)

    config = Config(**parsed)
    if not 1 <= config.server.port <= 65535:
        raise ConfigError("[server] port muss zwischen 1 und 65535 liegen.")
    if not 0 <= config.push.https_port <= 65535 or config.push.https_port == config.server.port:
        raise ConfigError("[push] https_port muss zwischen 0 und 65535 liegen und sich von [server] port unterscheiden.")
    if config.ready_check.auto_accept_delay < 0:
        raise ConfigError("[ready_check] auto_accept_delay darf nicht negativ sein.")
    if config.server.public_url.endswith("/"):
        config.server.public_url = config.server.public_url.rstrip("/")
    return config


def _fill_secrets(text: str) -> str:
    """Replace empty token/topic values in the TOML text with random ones."""
    text = re.sub(r'(?m)^(\s*token\s*=\s*)""', lambda m: f'{m.group(1)}"{secrets.token_urlsafe(24)}"', text, count=1)
    text = re.sub(r'(?m)^(\s*topic\s*=\s*)""', lambda m: f'{m.group(1)}"lolqpop-{secrets.token_hex(8)}"', text, count=1)
    return text


def toml_literal(value: bool | int | list[str]) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    # JSON string escaping is valid for TOML basic strings
    return "[" + ", ".join(json.dumps(item, ensure_ascii=False) for item in value) + "]"


def save_setting(path: Path, section: str, key: str, value: bool | int | list[str]) -> None:
    """Write one setting (true/false, a number or a list of strings) into config.toml, keeping comments and everything else."""
    literal = toml_literal(value)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    in_section = False
    section_end = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_section:
                section_end = i
                break
            in_section = stripped == f"[{section}]"
            continue
        if in_section and re.match(rf"\s*{re.escape(key)}\s*=", line):
            ending = "\r\n" if line.endswith("\r\n") else "\n"
            # a list written over several lines: drop the old continuation lines
            value_part = line.split("=", 1)[1].split("#", 1)[0]
            if "[" in value_part and "]" not in value_part:
                end = i + 1
                while end < len(lines) and "]" not in lines[end].split("#", 1)[0]:
                    end += 1
                del lines[i + 1 : end + 1]
            lines[i] = f"{key} = {literal}{ending}"
            path.write_text("".join(lines), encoding="utf-8")
            return
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    if in_section:
        # section exists without the key: add it after the last line of the section
        insert_at = section_end if section_end is not None else len(lines)
        while insert_at > 0 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, f"{key} = {literal}\n")
    else:
        lines.append(f"\n[{section}]\n{key} = {literal}\n")
    path.write_text("".join(lines), encoding="utf-8")


def prepare_data_dir(data_dir: Path = DATA_DIR, legacy_dirs: list[Path] | None = None) -> tuple[list[str], Path | None]:
    """Create the data folder and copy files of older versions (next to the old exe) into it, once.

    legacy_dirs are searched in order (e.g. the exe folder, the folder of the exe
    the autostart entry points to, Downloads); the first one with a config.toml wins.
    Only copies, never deletes: the old files stay where they were. The certificate
    folder comes along, so the phone keeps trusting LoLQPop and push stays subscribed.
    Returns (names copied, folder they came from).
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    if (data_dir / "config.toml").exists():
        return [], None
    candidates = [d for d in (legacy_dirs if legacy_dirs is not None else [APP_DIR]) if d.resolve() != data_dir.resolve()]
    legacy_dir = next((d for d in candidates if (d / "config.toml").is_file()), None)
    if legacy_dir is None:
        return [], None
    copied = []
    for name in LEGACY_FILES:
        if (legacy_dir / name).is_file():
            shutil.copy2(legacy_dir / name, data_dir / name)
            copied.append(name)
    for name in LEGACY_DIRS:
        if (legacy_dir / name).is_dir() and not (data_dir / name).exists():
            shutil.copytree(legacy_dir / name, data_dir / name)
            copied.append(name)
    return copied, legacy_dir


def ensure_config_file(path: Path = CONFIG_PATH, example: Path = EXAMPLE_CONFIG_PATH) -> bool:
    """Create config.toml from the example on first start. Returns True if created."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_fill_secrets(example.read_text(encoding="utf-8")), encoding="utf-8")
    return True


def load_config(path: Path = CONFIG_PATH) -> Config:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"Konfigurationsdatei fehlt: {path}") from None

    filled = _fill_secrets(text)
    if filled != text:
        # token or topic was empty: persist the generated values
        path.write_text(filled, encoding="utf-8")
        text = filled

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"config.toml ist fehlerhaft: {exc}") from None

    config = parse_config(data)
    config.path = path
    if not config.server.token:
        raise ConfigError('[server] token ist leer. Setze token = "" (doppelte Anführungszeichen), dann wird einer erzeugt.')
    return config
