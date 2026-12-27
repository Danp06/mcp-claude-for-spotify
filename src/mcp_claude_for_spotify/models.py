"""Elementos numerados y las listas (list_id) que ven las herramientas."""
import re
from dataclasses import dataclass, field

from .errors import AppError


@dataclass(frozen=True)
class Entry:
    """Una canción, episodio, artista, álbum o playlist, tal como se le muestra a Claude."""

    uri: str | None
    name: str
    artists: tuple[str, ...] = ()
    duration_ms: int = 0
    explicit: bool = False
    added_at: str | None = None
    is_local: bool = False
    available: bool = True
    kind: str = "track"  # track, episode, artist, album, playlist
    id: str | None = None
    extra: str = ""

    @property
    def restorable(self) -> bool:
        return bool(self.uri) and not self.is_local and self.available

    def label(self) -> str:
        text = self.name
        if self.artists:
            text += " — " + ", ".join(self.artists)
        return text

    def line(self) -> str:
        text = self.label()
        if self.duration_ms:
            minutes, seconds = divmod(self.duration_ms // 1000, 60)
            text += f" · {minutes}:{seconds:02d}"
        flags = [f for f, on in (("E", self.explicit), ("local", self.is_local),
                                 ("no disponible", not self.available)) if on]
        if flags:
            text += " [" + ", ".join(flags) + "]"
        if self.added_at:
            text += f" · {self.added_at[:10]}"
        if self.extra:
            text += f" · {self.extra}"
        return text


def entry_from(obj: dict | None, added_at: str | None = None, is_local: bool = False) -> Entry:
    """Convierte un objeto de la API (canción, episodio, artista, álbum o playlist)."""
    if not obj:
        return Entry(None, "(elemento no disponible)", added_at=added_at, available=False)
    kind = obj.get("type", "track")
    local = is_local or bool(obj.get("is_local"))
    restrictions = (obj.get("restrictions") or {}).get("reason")
    extra = ""
    if kind == "playlist":
        total = (obj.get("items") or {}).get("total")
        owner = (obj.get("owner") or {}).get("display_name") or "?"
        privacy = {True: "pública", False: "privada", None: ""}[obj.get("public")]
        parts = [f"{total} canciones" if total is not None else "", f"de {owner}", privacy,
                 "colaborativa" if obj.get("collaborative") else ""]
        extra = ", ".join(p for p in parts if p)
    elif kind == "album":
        extra = (obj.get("release_date") or "")[:4]
    elif kind == "track":
        year = ((obj.get("album") or {}).get("release_date") or "")[:4]
        extra = f"álbum de {year}" if year.isdigit() and year != "0000" else ""
    return Entry(
        # si Spotify sustituyó la canción, la de tu biblioteca es la original
        uri=(obj.get("linked_from") or {}).get("uri") or obj.get("uri"),
        name=obj.get("name") or "(sin título)",
        artists=tuple(a.get("name", "") for a in obj.get("artists") or ()),
        duration_ms=obj.get("duration_ms") or 0,
        explicit=bool(obj.get("explicit")),
        added_at=added_at,
        is_local=local,
        available=obj.get("is_playable", True) is not False and not restrictions,
        kind=kind,
        id=obj.get("id"),
        extra=extra,
    )


@dataclass
class Listing:
    """Una lectura numerada. Los números valen para esta lista, aunque la playlist cambie después."""

    list_id: str
    source: str  # "liked", "playlist", "search", "top", "playlists"
    title: str
    entries: list[Entry]
    playlist_id: str | None = None
    snapshot_id: str | None = None


@dataclass
class Store:
    """Las listas leídas en esta sesión (L1, L2…)."""

    listings: dict[str, Listing] = field(default_factory=dict)

    def add(self, source, title, entries, **kwargs) -> Listing:
        list_id = f"L{len(self.listings) + 1}"
        listing = Listing(list_id, source, title, list(entries), **kwargs)
        self.listings[list_id] = listing
        return listing

    def get(self, list_id: str) -> Listing:
        try:
            return self.listings[list_id.strip().upper()]
        except KeyError:
            raise AppError(
                f"No tengo la lista {list_id}. Los list_id duran lo que dura la sesión: vuelve a leerla.") from None

    def select(self, list_id: str, numbers: str | None) -> list[Entry]:
        """Elementos elegidos por número, en el orden pedido. Sin números, todos."""
        if numbers is not None and ":" in str(numbers):
            # de varias listas a la vez: "L5:1,L6:2-3"; un número suelto sigue en la anterior
            chosen, current = [], list_id
            for part in str(numbers).split(","):
                head, _, tail = part.rpartition(":")
                current = head.strip() or current
                chosen += self.select(current, tail)
            return chosen
        listing = self.get(list_id)
        if numbers is None:
            return list(listing.entries)
        return [listing.entries[n - 1] for n in parse_numbers(numbers, len(listing.entries))]


def parse_numbers(text: str, total: int) -> list[int]:
    """"3,1,5-7" -> [3, 1, 5, 6, 7]. Conserva el orden y no admite repetidos."""
    result: list[int] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not match:
            raise AppError(f"No entiendo «{part}». Usa números como 1,4,7-9.")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= total:
            raise AppError(f"«{part}» está fuera de la lista (1 a {total}).")
        result.extend(range(first, last + 1))
    if len(result) != len(set(result)):
        raise AppError("Hay números repetidos en la selección.")
    if not result:
        raise AppError("No indicaste ningún número.")
    return result


def render(listing: Listing, show: str | None = None, page_size: int = 500) -> str:
    """Texto de una lista. Muestra hasta `page_size`, aunque se hayan leído todas."""
    total = len(listing.entries)
    lines = [f"list_id={listing.list_id} · {listing.title} · {total} elementos"]
    if total:
        numbers = parse_numbers(show, total) if show else range(1, min(total, page_size) + 1)
        lines += [f"{n}. {listing.entries[n - 1].line()}" for n in numbers]
        if not show and total > page_size:
            lines.append(f"(Leí las {total}; muestro 1-{page_size}. Pide el resto con show=\"{page_size + 1}-{total}\".)")
    return "\n".join(lines)
