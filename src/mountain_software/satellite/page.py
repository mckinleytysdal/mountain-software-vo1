"""Build the standalone snow cover page from local scenes."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import UTC, datetime
from html import escape
from pathlib import Path

import rasterio
from PIL import Image

from .sentinel import METHOD_VERSION, _path, change

# Indexed by the GeoTIFF class value.
KEY = (("No data", "#333d4d"), ("Snow", "#d0ebf9"), ("Bare", "#9a6e49"), ("Shadow", "#6e609e"))


def _figure(row, folder, today):
    source = _path(row["image_path"])
    name = f"{row['peak_id']}_{source.name}"
    shutil.copyfile(source, folder / name)
    stamp = datetime.fromisoformat(row["acquired_utc"])
    age = (today - stamp.date()).days
    date = stamp.strftime("%Y-%m-%d %H:%M UTC")
    values = [100 - row["usable_pct"], row["snow_pct"], row["bare_pct"], row["shadow_pct"]]
    stats = "".join(
        f'<div><dt><i style="background:{KEY[i][1]}"></i>{KEY[i][0]}</dt>'
        f'<dd>{values[i]:.1f}%</dd></div>' for i in (1, 2, 3, 0))
    picture = f'<img loading="lazy" src="snow/{escape(name)}" alt="True colour, {date}">'
    if row["class_path"] and _path(row["class_path"]).is_file():
        with rasterio.open(_path(row["class_path"])) as src:
            mapped = Image.fromarray(src.read(1))
        mapped.putpalette(bytes.fromhex("".join(color[1:] for _, color in KEY)))
        png = Path(name).stem + "_map.png"
        mapped.save(folder / png, bits=2)
        picture += f'<img class="map" loading="lazy" src="snow/{escape(png)}" alt="Snow cover, {date}">'
    return f"""<figure>
      <figcaption><time>{date}</time><small>{age} day{"s" if age != 1 else ""} old</small></figcaption>
      {picture}<dl>{stats}</dl></figure>"""


def _table(result):
    if result is None:
        return ""

    def cell(stats, key):
        value = stats[key + "_pct"]
        if value is None:
            return "<td>—</td>"
        return f'<td>{value:.1f}% <small>({stats[key + "_pixels"]:,})</small></td>'

    rows = []
    for direction, stats in {"All": result["overall"], **result["aspects"]}.items():
        rows.append(f'<tr><th scope="row">{direction}</th><td>{stats["pixels"]:,}</td>'
                    f'{cell(stats, "newly_bare")}{cell(stats, "newly_snow")}</tr>')
    terrain = ("Slopes above 55° and missing terrain excluded. Flat pixels count only in All."
               if result["aspects"] else "No matching DEM. All slopes included, aspect unavailable.")
    start, end = (result[k][:16].replace("T", " ") for k in ("older", "newer"))
    return f"""<h3>Change from {start} to {end} UTC</h3>
      <p>Only pixels with snow or bare ground in both images. Counts in parentheses. {terrain}</p>
      <table><thead><tr><th>Aspect</th><th>Compared</th><th>Newly bare</th><th>Newly snow</th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table>"""


def build(conn: sqlite3.Connection, out: Path) -> Path | None:
    """Show the newest two previews per peak. Change can use an older, clearer pair."""
    groups = {}
    for row in conn.execute(
        """SELECT p.name, s.* FROM satellite_scenes s JOIN peaks p USING(peak_id)
           WHERE method_version=? AND usable_pct>=30 AND image_path IS NOT NULL
           ORDER BY p.name, acquired_utc DESC""", (METHOD_VERSION,)):
        scenes = groups.setdefault(row["peak_id"], [])
        if len(scenes) < 2 and _path(row["image_path"]).is_file():
            scenes.append(row)
    if not any(groups.values()):
        return None
    folder = out / "snow"
    folder.mkdir(parents=True, exist_ok=True)
    today = datetime.now(UTC).date()
    sections, years = [], set()
    for pid, scenes in groups.items():
        if not scenes:
            continue
        years.update(row["acquired_utc"][:4] for row in scenes)
        figures = "".join(_figure(row, folder, today) for row in scenes)
        sections.append(f"""<section><h2>{escape(scenes[0]["name"])}</h2>
          <div class="pair">{figures}</div>{_table(change(conn, pid))}</section>""")
    page = Path(__file__).with_name("snow_page.html").read_text(encoding="utf-8")
    page = page.replace("@TODAY@", str(today)).replace("@VERSION@", METHOD_VERSION)
    page = page.replace("@YEARS@", ", ".join(sorted(years))).replace("@PEAKS@", "\n".join(sections))
    path = out / "snow.html"
    path.write_text(page, encoding="utf-8")
    return path
