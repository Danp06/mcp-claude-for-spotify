#!/usr/bin/env python3
"""Revisa un orden propuesto antes de aplicarlo. No usa internet ni toca Spotify.

Lee un archivo (o la entrada estándar) con una canción por línea, en el orden propuesto:

    número | artistas separados por coma | energía 1-10 | BPM | género

BPM y género pueden ir vacíos. Uso: revisar_orden.py orden.txt --total 45 [--sin 7,12]
Sale con 1 si hay errores (falta, sobra o se repite algo, o hay artista seguido); los avisos no bloquean.
"""
import argparse
import sys
import unicodedata

SEPARATION = 3     # canciones de por medio entre dos del mismo artista
ENERGY_STEP = 2    # niveles entre canciones seguidas
TEMPO_STEP = 0.10  # 10 %, contando el doble o la mitad como el mismo pulso
PEAK, MAX_PEAKS = 9, 3


def _key(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def parse(text):
    """Convierte el texto en (número, artistas, energía, bpm, género), en el orden propuesto."""
    songs = []
    for row, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 5:
            raise ValueError(f"línea {row}: se esperan 5 campos separados por «|»")
        try:
            number, energy = int(parts[0]), int(parts[2])
            bpm = float(parts[3]) if parts[3] else None
        except ValueError:
            raise ValueError(f"línea {row}: número, energía o BPM no válidos") from None
        if not 1 <= energy <= 10 or (bpm is not None and not 30 <= bpm <= 300):
            raise ValueError(f"línea {row}: energía de 1 a 10 y BPM de 30 a 300")
        artists = {_key(a) for a in parts[1].split(",")} - {""}
        songs.append((number, artists, energy, bpm, _key(parts[4])))
    return songs


def tempo_gap(a, b):
    """Diferencia relativa, con el doble y la mitad como equivalentes."""
    return min(abs(a * k - b) / b for k in (0.5, 1, 2))


def check(songs, total, removed=()):
    """Devuelve (errores, avisos). Los errores impiden aplicar el orden; los avisos se consideran."""
    errors, notes = [], []
    numbers = [s[0] for s in songs]
    expected = set(range(1, total + 1)) - set(removed)
    for label, found in (("Faltan", expected - set(numbers)), ("Sobran", set(numbers) - expected),
                         ("Repetidos", {n for n in numbers if numbers.count(n) > 1})):
        if found:
            errors.append(f"{label}: {', '.join(map(str, sorted(found)))}")

    last, peaks = {}, 0
    for at, (number, artists, energy, bpm, genre) in enumerate(songs):
        for artist in sorted(artists):
            between = at - last.get(artist, -999) - 1
            if between == 0:
                errors.append(f"Puesto {at + 1}: {artist} suena dos veces seguidas")
            elif between < SEPARATION:
                notes.append(f"Puesto {at + 1}: {artist} vuelve con solo {between} de por medio")
            last[artist] = at
        peaks = peaks + 1 if energy >= PEAK else 0
        if peaks == MAX_PEAKS + 1:
            notes.append(f"Puesto {at + 1}: más de {MAX_PEAKS} cumbres seguidas; falta un respiro")
        if not at:
            continue
        _, _, energy0, bpm0, genre0 = songs[at - 1]
        if abs(energy - energy0) > ENERGY_STEP:
            notes.append(f"Puesto {at + 1}: la energía salta de {energy0} a {energy}")
        if bpm and bpm0 and tempo_gap(bpm0, bpm) > TEMPO_STEP:
            notes.append(f"Puesto {at + 1}: el tempo salta de {bpm0:g} a {bpm:g}")
        if at + 1 < len(songs) and genre and genre0 and genre != genre0 == songs[at + 1][4]:
            notes.append(f"Puesto {at + 1}: {genre} suelta en medio de {genre0}")
    return errors, notes


def curve(songs, width=60):
    """La curva de energía en una línea, para verla de un vistazo."""
    if not songs:
        return ""
    size = min(width, len(songs))
    groups = [songs[i * len(songs) // size:(i + 1) * len(songs) // size] for i in range(size)]
    means = [sum(s[2] for s in g) / len(g) for g in groups]
    return "".join("▁▂▃▄▅▆▇█"[round((m - 1) / 9 * 7)] for m in means)


def main():
    parser = argparse.ArgumentParser(description="Revisa el orden propuesto para una playlist.")
    parser.add_argument("archivo", nargs="?", help="sin él, lee la entrada estándar")
    parser.add_argument("--total", type=int, required=True, help="canciones de la lista leída")
    parser.add_argument("--sin", default="", help="números que se quitan a propósito, p. ej. 7,12")
    args = parser.parse_args()
    try:
        if args.archivo:
            with open(args.archivo, encoding="utf-8") as fh:
                text = fh.read()
        else:
            text = sys.stdin.read()
        songs = parse(text)
        removed = [int(n) for n in args.sin.split(",") if n.strip()]
    except (OSError, ValueError) as exc:
        sys.exit(f"Error: {exc}")
    errors, notes = check(songs, args.total, removed)
    print(f"Energía: {curve(songs)}")
    for title, lines in (("ERRORES", errors), ("Avisos", notes)):
        if lines:
            print(f"\n{title} ({len(lines)}):")
            print("\n".join(f"  - {line}" for line in lines))
    if not errors and not notes:
        print("Todo en orden.")
    if not errors:
        print("\nnumbers=" + ",".join(str(s[0]) for s in songs))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
