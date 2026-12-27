"""Detección de repetidas: grupos seguros y grupos para revisar."""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from .models import Entry

TOLERANCE_MS = 10_000
_FEAT_BRACKETS = re.compile(r"[\(\[]\s*(?:feat|ft|featuring)\b\.?[^\)\]]*[\)\]]")
# solo tildes y diéresis latinas: en otros alfabetos esas marcas cambian la palabra
_ACCENTS = re.compile("[\u0300-\u036f]")
_FEAT_BARE = re.compile(r"\s(?:feat\.|ft\.|featuring\s|feat\s|ft\s)[^\-\(\[]*")


@lru_cache(maxsize=20_000)
def normalize(text: str) -> str:
    """Sin tildes, mayúsculas, puntuación ni "feat."."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = unicodedata.normalize("NFC", _ACCENTS.sub("", decomposed)).casefold()
    plain = _FEAT_BARE.sub(" ", _FEAT_BRACKETS.sub(" ", plain))
    words = "".join(c if c.isalnum() else " " for c in plain.replace("'", "").replace("’", ""))
    return " ".join(words.split()) or text.casefold().strip()


@lru_cache(maxsize=20_000)
def base_title(text: str) -> str:
    """Título sin la parte que distingue versiones: paréntesis y " - ...". """
    stripped = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", text).split(" - ")[0].strip()
    return normalize(stripped or text)


def artist_key(entry: Entry) -> frozenset[str]:
    return frozenset(normalize(a) for a in entry.artists)


def same_song(a: Entry, b: Entry) -> bool:
    """Criterio "seguro": es la misma canción aunque cambie el ID o el álbum."""
    if a.uri and a.uri == b.uri:
        return True
    return (
        a.kind == b.kind == "track"
        and abs(a.duration_ms - b.duration_ms) < TOLERANCE_MS
        and a.explicit == b.explicit
        and normalize(a.name) == normalize(b.name)
        and artist_key(a) == artist_key(b) != frozenset())


@dataclass
class SafeGroup:
    keep: int  # posición 1..n
    drop: list[int]


@dataclass
class ReviewGroup:
    numbers: list[int]
    reasons: list[str]


def find(entries: list[Entry]) -> tuple[list[SafeGroup], list[ReviewGroup]]:
    """Separa las repetidas seguras de los grupos que debe revisar el usuario."""
    numbered = [(n, e) for n, e in enumerate(entries, 1) if e.uri and e.kind == "track"]

    buckets = defaultdict(list)
    for n, e in numbered:
        key = (normalize(e.name), artist_key(e), e.explicit) if e.artists else e.uri
        buckets[key].append((n, e))

    safe, dropped = [], set()
    for bucket in buckets.values():
        bucket.sort(key=lambda pair: pair[1].duration_ms)
        clusters = [[bucket[0]]]
        for pair in bucket[1:]:
            # comparar con el primero evita encadenar versiones cada vez más largas
            if pair[1].duration_ms - clusters[-1][0][1].duration_ms < TOLERANCE_MS:
                clusters[-1].append(pair)
            else:
                clusters.append([pair])
        for cluster in clusters:
            if len(cluster) < 2:
                continue
            # la agregada más recientemente; si no hay fecha o empatan, la primera
            keep = max(cluster, key=lambda p: (p[1].added_at or "", -p[0]))[0]
            drop = sorted(n for n, _ in cluster if n != keep)
            dropped.update(drop)
            safe.append(SafeGroup(keep, drop))

    by_title = defaultdict(list)
    for n, e in numbered:
        if n not in dropped:
            by_title[base_title(e.name)].append((n, e))

    review = []
    for group in by_title.values():
        for component in _related(group):
            if len(component) > 1:
                review.append(ReviewGroup(sorted(n for n, _ in component), _reasons([e for _, e in component])))
    safe.sort(key=lambda g: g.keep)
    review.sort(key=lambda g: g.numbers[0])
    return safe, review


def _related(group):
    """Mismo título base: se relacionan si comparten artista o duran casi igual."""
    components: list[list] = []
    for pair in group:
        linked = [c for c in components if any(
            artist_key(pair[1]) & artist_key(other) or abs(pair[1].duration_ms - other.duration_ms) < TOLERANCE_MS
            for _, other in c)]
        merged = [pair]
        for component in linked:
            merged += component
            components.remove(component)
        components.append(merged)
    return components


def _reasons(entries: list[Entry]) -> list[str]:
    """Por qué un grupo no es seguro, para mostrárselo al usuario."""
    reasons = []
    if len({normalize(e.name) for e in entries}) > 1:
        reasons.append("versiones distintas (remix, slowed, en vivo…)")
    if len({artist_key(e) for e in entries}) > 1:
        reasons.append("artistas distintos")
    if len({e.explicit for e in entries}) > 1:
        reasons.append("explícita / limpia")
    durations = [e.duration_ms for e in entries]
    if max(durations) - min(durations) >= TOLERANCE_MS:
        reasons.append("duración distinta")
    return reasons or ["parecidas"]
