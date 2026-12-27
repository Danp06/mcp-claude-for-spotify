"""Respaldos JSON previos a cada cambio."""
import re
from datetime import datetime

from . import config
from .errors import AppError


saved_ids: list[str] = []  # para nombrar el respaldo si algo falla después


def save(operation: str, data: dict) -> str:
    backup_id = f"{datetime.now():%Y%m%d-%H%M%S-%f}-{operation}"
    update(backup_id, {"operation": operation, **data})
    saved_ids.append(backup_id)
    return backup_id


def update(backup_id: str, data: dict) -> None:
    config.write_private(config.backup_dir() / f"{backup_id}.json", data)


def load(backup_id: str) -> dict:
    """Lee un respaldo. El formato estricto del ID impide salirse de la carpeta."""
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{6}-[a-z_]+", backup_id):
        raise AppError("Ese identificador de respaldo no es válido.")
    data = config.read_json(config.backup_dir() / f"{backup_id}.json")
    if data is None:
        raise AppError("No existe ese respaldo.")
    return data


def recent(limit: int = 20) -> list[str]:
    return sorted((p.stem for p in config.backup_dir().glob("*.json")), reverse=True)[:limit]
