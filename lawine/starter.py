"""The parts of the app that are slow to make and rarely change, kept small enough for the repo.

They let the daily job on GitHub build a forecast without downloading every
piste, height map and past winter first.

    python -m lawine.starter     # refresh data/starter after retraining or new map data
"""
from __future__ import annotations

import gzip
from pathlib import Path

from . import sources

FOLDER = sources.ROOT / "data" / "starter"
MODEL = sources.ROOT / "data" / "model.pkl"


def parts(cache: Path | None = None, model: Path | None = None) -> dict[str, Path]:
    """{name in the starter folder: where the app looks for it}"""
    cache = cache or sources.CACHE
    out = {"terrain.json.gz": cache / "terrain.json", "region_stats.json.gz": cache / "region_stats.json",
           "model.pkl.gz": model or MODEL}
    out.update({f"{p}.json.gz": cache / "regions" / f"{p}.json" for p in sources.PROVINCES})
    return out


def pack(where: dict[str, Path], folder: Path = FOLDER) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, path in where.items():
        with (folder / name).open("wb") as raw, gzip.GzipFile("", "wb", mtime=0, fileobj=raw) as fh:
            fh.write(path.read_bytes())


def unpack(where: dict[str, Path], folder: Path = FOLDER) -> list[str]:
    """Put missing files in place. Never replaces a file that is already there."""
    done = []
    for name, path in where.items():
        if not path.exists() and (folder / name).exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.decompress((folder / name).read_bytes()))
            done.append(name)
    return done


if __name__ == "__main__":
    pack(parts())
    print("packed", sum(f.stat().st_size for f in FOLDER.iterdir()) // 1024, "KB")
