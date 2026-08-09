# Creative Quality Understanding Service

Scoped reference implementation of `docs/creative_quality_service_design.md`.
Single machine, no GPU tier, no autoscaling, no Track A model.

Ingests a short-form video ad, extracts structured signals, and returns a
rule-based diagnostic report. The report is diagnostic, not predictive: nothing
in it estimates how an ad will perform, and there is deliberately no composite
score (design 3.1, 3.4).

## Current state

This is the thinnest end-to-end path, built first so the seams are exercised
before more extractors land: one video in through the API, scene detection,
one rule, report out, on a real async worker with real persistence.

Implemented:

| Piece | Status |
|---|---|
| `POST /v1/creatives` multipart ingest, sync validate + enqueue | done |
| Async worker process, DB-backed queue, retry with attempt cap | done |
| ffmpeg decode + fixed-rate frame sampling | done |
| Shot boundary detection (RGB histogram distance) | done |
| Pacing statistics | done |
| Rules engine (pure function) with R5 `pacing.shot_variety` | done |
| Feature store and report store, separate, content-addressed | done |
| Rescore without re-extraction (`scripts/rescore.py`) | done |
| Content dedupe on resubmission | done |

Not implemented yet, deliberately:

- **OCR** - blocks R2 `text.onset_within_3s` and R3 `text.coverage_minimum`.
- **Motion energy and hook detection** - blocks R1 `hook.event_within_3s`
  (the highest-confidence rule in the approved set) and R4
  `pacing.long_static_shot`. The frame-distance array that motion energy is
  derived from is already computed and returned by `extract/scenes.py`.
- **Adaptive frame sampling** - sampling is fixed-rate. Densifying around cuts
  is only worth doing once a per-frame extractor exists to consume the extra
  frames.
- **Ingest by `video_url`, webhook registration** - both additive to the
  existing API contract rather than changes to it.

Out of scope per `CLAUDE.md`: object/logo detection, Track A model, GPU
serving, Kafka, Temporal, K8s, audio.

## Run it

Requires `ffmpeg` and `ffprobe` on PATH.

```bash
python3 -m venv .venv
./.venv/bin/pip install -e ".[dev]"
bash scripts/make_fixtures.sh          # synthetic test clips
./.venv/bin/pytest                     # 36 tests
```

Two processes:

```bash
./.venv/bin/uvicorn ccq.api.main:app --port 8077     # API
./.venv/bin/python -m ccq.worker.runner              # worker
```

```bash
curl -X POST http://127.0.0.1:8077/v1/creatives \
  -F "file=@tests/fixtures/varied_shots.mp4" -F "vertical=ecommerce"
# -> 202 {"creative_id": "...", "status": "queued"}

curl http://127.0.0.1:8077/v1/creatives/<creative_id>          # status, report when done
curl http://127.0.0.1:8077/v1/creatives/<creative_id>/report   # 409 until completed
curl http://127.0.0.1:8077/v1/creatives/<creative_id>/reports  # report history
```

Rescore against the current ruleset without re-extracting:

```bash
./.venv/bin/python scripts/rescore.py <creative_id>
./.venv/bin/python scripts/rescore.py --all
```

## Layout

```
src/ccq/
  config.py            infrastructure + extractor settings (NOT rule thresholds)
  models.py            FeatureSet and Report - the stored shapes
  api/                 FastAPI app; validate, store, enqueue, nothing else
  worker/              polling worker process + pipeline stage orchestration
  extract/             ffmpeg decode, shot detection, signal aggregation
  rules/               catalog (rules as data), engine (pure), version constants
  storage/             job DB + queue, blob store, feature store, report store
scripts/
  make_fixtures.sh     synthetic clips with known ground-truth cut positions
  rescore.py           re-run rules over stored features; imports no extractor
```

## Design decisions worth arguing about

**The jobs table is the queue.** Design 6.5 says one worker off a queue is
plenty at 1-10 videos/day, so a broker would be a service to operate for no
throughput gain. The claim is a single atomic `UPDATE ... RETURNING`, so
multiple workers are safe against one SQLite file. Postgres means changing the
URL and adding `SKIP LOCKED`; a real broker means replacing `claim_job()` alone.

**Shot detection uses RGB histograms, not luma.** A grayscale histogram is
blind to a cut between two colours of equal brightness - pure red and mid green
differ by one point of luma out of 255, and a detector that misses that cut
reports 3 shots where there are 4. `tests/fixtures/varied_shots.mp4` contains
exactly that cut, and `test_equal_luma_colour_change_is_still_detected` pins it.

**The shot detector is not yet trustworthy on real footage.** First real TikTok
clip tested produced a false positive: a classroom projector switching off
mid-take scored 0.320 against the 0.300 threshold and split one continuous shot
into two. This is the Phase 0 concern from design 8 - "validate accuracy by hand
against a few hundred diverse manually-reviewed videos" - arriving on video
number one, and it is the class of error synthetic fixtures structurally cannot
catch, since a fixture has no lighting. Full analysis and the remaining
limitations are in the `extract/scenes.py` docstring. **Do not treat shot counts
from this build as validated.**

**`not_evaluated` is a first-class rule status, and the engine gates on
extraction warnings.** An OCR stage that returns nothing because it crashed and
one that returns nothing because the ad has no text produce the same empty list;
only the warning distinguishes them. Without the gate, a degraded pipeline
silently reports passes. Design 7 names silent partial failure as the most
likely incident in a multi-stage async pipeline.

**Rule thresholds are published inside every rule result.** A rubric that hides
its constants invites being trusted; one that prints `{"min_shot_length_cv":
0.35}` invites the reader to disagree with the number, which is the correct
relationship to have with a `team_opinion` rule.

**No composite score, anywhere.** `summary` is counts by status and by evidence
tier. A single number would be read as a model output, and there is no model
here - `test_no_composite_score_field` pins this.

**`scripts/rescore.py` is a test of the architecture, not a utility.** It
reads a stored `feature_set_id`, runs the current ruleset, and appends a new
report. It imports nothing from `ccq.extract` and never opens a video. If a
future change makes rescoring require ffmpeg, the feature/report split from
design 6.3 has broken and this script is where it shows.

## Versioning

- `report_version` (`0.1.0`) - document shape. Goes 1.0.0 when the full signal
  set is present; `signals.on_screen_text` and `signals.hook` are absent rather
  than present-and-null, so a consumer cannot mistake "not implemented" for
  "nothing found".
- `ruleset_version` (`2026.08.0`) - the rule catalog. Bumps on any rule add,
  remove, or threshold change; a threshold edit changes what the report says, so
  it is a version event even though no code shape changed. `.1` is reserved for
  the full five-rule set.
- `feature_set_version` (`0.1.0`) - a bump means stored features must be
  re-extracted rather than rescored.
- Reports are immutable. A rescore appends a new report record pointing at the
  same `feature_set_id`, which is the audit trail design 6.3 asks for.

## Evidence tiers

Per design 3.3, every rule carries one of `platform_research`,
`industry_consensus`, `team_opinion`.

**No rule in this build is `platform_research`, and none can be.** That tier
means validated against observed outcome data, which requires the Track A
dataset from design 4.2 - explicitly out of scope. R5 is `team_opinion`: it
traces to the "shot length variety" practice in design 3.3, its threshold is
ours, and it can only ever `warn`, never `fail`.
