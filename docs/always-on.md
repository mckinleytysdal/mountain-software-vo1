# Always-on collection: design

Status: built 2026-12-25 (P6-11 to P6-16). Decisions: D90, D91. Commands: `mountain service on`, `off`, `status`, `stop`.

One background program on the desktop (Ryzen 7950X, 96 GB RAM, RTX 5070 Ti) keeps every source
fresh, scores the terrain when new weather arrives, and rebuilds the website. No window opens.

## How it fits together

```
 job table ──> scheduler ──> network jobs (many at once, one queue per website)
 (what is due)     │                │
                   │                v
                   │         raw files  +  SQLite (reports, facts, runs)
                   │                │
                   ├──> CPU jobs    v    score each peak for the new run
                   ├──> GPU jobs         one at a time (local model, images)
                   └──> publish          rebuild the website
```

| Part | How |
|---|---|
| Program | `mountain service run`: one Python process, standard library threads and processes |
| Job table | in SQLite: source, how often, next due, last success, failures in a row |
| Missed time | after sleep or a restart, a job that is overdue runs once, then returns to its rhythm |
| Failure | one source failing never stops another; retries wait 1, 5, 30 minutes, then 6 hours |
| Database | WAL mode and a 30 s wait, so the app can read while a collector writes |
| Big grids | GeoTIFF files with 16-bit numbers, listed in SQLite; reports and facts stay in SQLite |
| Heavy work | asks the desktop's shared queue (D85) and waits while a game or the local model runs |
| Priority | below normal, at most 12 of 16 cores |
| Start | Windows Task Scheduler at log-in; `mountain service off` removes it |
| Backup | a copy of the database each night, seven kept |

### A quiet source is not a healthy source

MIN returned an empty list for two months while every run said `ok` (D89). So each source declares
the least it should bring, for example one MIN report anywhere in Canada per winter week. Less than
that turns the source red on the Data health page, whatever the HTTP status was.

## What runs, and how often

| Source | Calm | Storm in the next 24 h | State |
|---|---|---|---|
| HRDPS for the peaks' weather cells (Open-Meteo) | every run, 4 a day | same | collector built |
| Four models at summit height | every 6 h | same | collector built |
| Avalanche Canada forecasts (links and times) | every 6 h | every 3 h | collector built |
| MIN reports | every 3 h | hourly | collector built |
| Ridge-top stations | hourly | hourly | built for 3; 57 listed in the Rockies box |
| Label candidates from MIN | after new MIN reports | same | built |
| Local model on MIN and guide reports | every 6 h, 200 texts | same | built (P6-16) |
| Posts saved with the browser button | every 10 min | same | built (P6-17) |
| Scores and website | after new weather | same | built (P6-13) |
| Database copy to C: | daily | daily | built |
| ACMG Mountain Conditions Report | daily | every 6 h | collector built |
| Explor8ion | daily | daily | collector built; never sent to a language model |
| HRDPS full grid (ECCC) | mailbox emptied every 30 min | same | built (P6-14) |
| Sentinel-2 images | daily check | same | built (P6-15) |
| More report websites | - | - | none cleared yet; see `data/sources/web_sources.toml` |

Never: signed-in Facebook or Instagram, or sites whose terms forbid it (D76, D78). At least 5 s
between requests to a website, or its own Crawl-delay if longer. The PC's speed does not change that.

## Storage

Measured on 2026-12-24 for one HRDPS hour, 34 fields on 7 levels, cut to the Rockies (228 x 205 cells):
0.93 MB stored, 49 MB downloaded.

| Kept | Size |
|---|---|
| Every hour of every run, for good | 65 GB a year |
| Sentinel-2 cut to 52 peaks (from 2 peaks measured) | under 1 GB a year |

The folders `data/raw`, `data/processed` and `data/logs` are links to `D:\MountainData`, on the 1 TB
Kingston (931 GB free, formatted 2026-12-25), so nothing needs thinning for years. The service stops storing new grids and says so when
D: has under 50 GB free, and never deletes reports. If D: is missing it stops with an error
instead of starting an empty database. The nightly backup goes to C:, the other drive.

## What the PC's power is for

Collecting is light work: most of it is waiting politely. The power goes into what follows.

- **CPU.** Every 30 m cell of 52 peaks scored for each new run, 4 times a day (about 1 s per peak today).
- **Memory.** A month of full-range weather (120 runs) is about 37 GB in memory, so a question
  across a whole month is answered without reading the disk again.
- **GPU.** One job at a time: the local model on allowed reports, or snow maps from images.

The limit on proving anything is still labels, not computing. 1,436 candidates wait for a person,
and 0 are reviewed.

## The three big additions (McKinley chose all three, 2026-12-25)

### A. Full Rockies weather (P6-14)

- **For:** covers the terrain between the peaks. Has levels above 700 hPa, which fixes the summit wind
  known to be too low at Snow Dome (D87). Every forecast keeps its issue time. Open licence, no quota
  from Open-Meteo. The decoder is already installed.
- **Against:** 2.4 GB of download per run, 9.4 GB a day. Needs ECCC's push service (AMQPS) and one new
  package for it. Still 2.5 km weather: a ridge is smaller than one cell. ECCC keeps 30 days, so
  earlier runs cannot be collected.
- **What you would see:** wind at any height anywhere in the range, and better summit wind.

### B. Satellite snow (P6-15)

- **For:** the only option that sees the snow itself, on every slope, without a person there.
  10 m detail. Free and open. A strong resume piece.
- **Against:** cloud. Counting whole scenes, 13 mostly clear days over the Icefield in all of last winter;
  counting the 6 km around one peak it is better: 11 usable images of Athabasca in six weeks of spring. North faces
  are in shadow in midwinter. An image shows snow or bare rock, not depth or a wind slab; bare
  rock can also be too steep to hold snow. Needs its own checking before it counts as a label.
- **What you would see:** before and after images of a peak around a wind storm.

### C. Reports and local AI (P6-16)

- **For:** closest to what the project needs, which is dated human observations. The model and the
  quote check exist (D84). Little disk.
- **Against:** few sites allow it: 2 of the 6 checked so far. People report where they ski, and
  mention loading far more than scouring. The model's facts have not been marked for accuracy yet.
- **What you would see:** more dated quotes on each peak page.

**Suggested order: A, C, B.** A improves every score at once and has the least doubt. B has the
highest ceiling and the highest risk.

## Sources

- HRDPS files and the 30-day archive: <https://dd.weather.gc.ca/>, checked 2026-12-24.
- ECCC usage policy (push service for regular use, contact them above 86,400 requests a day; this
  design makes about 6,500): <https://eccc-msc.github.io/open-data/en/usage-policy/>.
- Sentinel-2 search: <https://earth-search.aws.element84.com/v1>. Clear means under 30% cloud over the
  whole scene, November 2025 to April 2026, one point near Mount Athabasca.
