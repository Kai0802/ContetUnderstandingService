# Video Creative Quality Understanding Service — Design Document

Status: Draft for review
Author: Content Understanding Team
Audience: VP, Product Eng
Last updated: 2026-08-08

## 1. Executive Summary

This document proposes a service that ingests short-form video ad creative and returns a structured "creative quality" report: scene-change timing, on-screen text (OCR), detected objects and brand marks, pacing statistics, and a hook-in-first-3-seconds signal.

The central risk in a project like this is not the CV/ML pipeline — scene detection, OCR, and object detection are commodity technology in 2026. The risk is that we ship a scorer that sounds authoritative but is not actually connected to anything real, and advertisers or internal creative teams start making decisions off a number we cannot defend. Section 3 addresses this directly: we do not have a validated definition of "quality" yet, and this document treats that as the primary open problem, not a footnote.

Recommendation: build this in two decoupled layers. Layer 1 is a rule-based diagnostic report against known creative best practices (interpretable, defensible, shippable in weeks, immediately useful even with zero labeled data). Layer 2 is a proxy-metric prediction model (engagement/watch-through) that requires a labeled corpus we do not currently have and will take a quarter or more to validate properly. We should sell Layer 1 as the V1 deliverable and treat Layer 2 as a research-track effort with an explicit go/no-go gate, not promise both on the same timeline.

## 2. What This Project Does

Input: a short-form video ad (5-90 seconds, MP4/MOV, TikTok/Reels/Shorts aspect ratios) plus optional metadata (advertiser, campaign, vertical).

Output: a structured JSON report plus a human-readable summary containing:

- Scene/shot boundaries with timestamps
- On-screen text extraction (OCR) with timing and screen position
- Detected objects and brand logos with timestamps and bounding boxes
- Pacing statistics (cuts per second, average shot length, distribution)
- A hook classification: does something change (cut, text, motion, face) within the first 3 seconds
- Either (a) a rule-based diagnostic checklist ("no on-screen text in first 2 seconds," "static shot longer than 8 seconds detected at 0:14," "no human face detected") or (b) a predicted engagement-proxy score, depending on which mode is enabled — see Section 3

What this project explicitly does NOT do in V1:

- It does not predict revenue, ROAS, or conversion. That requires attribution data this system has no access to and no claim to.
- It does not claim causality ("this ad underperformed because of X"). Correlational signals only, clearly labeled as such.
- It does not moderate content or do brand-safety/compliance review, even though object/logo detection is a shared building block. That is a separate workstream with a separate compliance owner.
- It does not generate creative or suggest edits automatically in V1. Diagnostics only.

## 3. What Does "Quality" Actually Mean Here

This is the section where the project either earns credibility or loses it. Below is the skeptical pass.

### 3.1 The naive version of this project (what to avoid)

The naive pitch is: "extract some CV signals, train a model that outputs a quality score 0-100." This sounds like it validates itself but does not, for three reasons:

1. There is no ground truth for "quality" as an intrinsic property of a video. Quality is not a property of the pixels; it is a property of the relationship between the video and an outcome, an audience, and a placement context. The same ad can be "high quality" for one audience/objective and poor for another.
2. If the target label is an engagement metric (watch-through, CTR, likes), you are not predicting quality, you are predicting the proxy metric, and you should say so explicitly instead of laundering it through the word "quality." This is not pedantic — it changes what you're allowed to claim, what errors are tolerable, and how you evaluate the model.
3. If there is no label at all, and the "score" comes from a hand-tuned weighted sum of CV features, that is not a model, it is a rubric. Rubrics are legitimate (see 3.3) but must be presented as opinion-encoded-as-rules, not as something we validated statistically.

### 3.2 Candidate definition A: predict an observable proxy metric

Definition: quality = a model trained to predict an observable, logged outcome — most defensibly early-watch-through-rate (percentage of viewers still watching at 3s/6s/15s) or completion rate, conditioned on placement and audience, since these are closest in the causal chain to the creative itself and least confounded by targeting/bid strategy. CTR and conversion are further downstream and much more confounded by targeting, offer, and landing page — do not use them as the first target.

What makes this credible:
- It is falsifiable. You can hold out data and measure correlation/AUC between predicted and actual proxy metric.
- It has a clear failure mode you can detect (model predicts well in-distribution, fails on a new vertical — measurable via a held-out vertical).

What makes this hard, and where I expect to be challenged:
- Confounding: watch-through is driven by targeting quality, novelty/frequency (has this viewer seen this ad 10 times already), placement, and time of day, not just the creative. A naive model will partially learn "this advertiser has a good targeting team" rather than "this creative is good." Mitigation: restrict training to first-impression views only, and treat this as a known limitation to disclose, not solve, in V1.
- Label leakage / circularity risk: if watch-through data comes from the recommendation system, the recommendation system's own decisions about who to show the ad to already partially determined watch-through. You are at risk of measuring the ranker, not the creative.
- Non-stationarity: what drives watch-through in Q1 changes by Q3 as trends shift (audio trends, formats). A static model will decay silently unless we commit to a retraining and drift-monitoring cadence.
- Vertical/format heterogeneity: a good beauty-brand UGC ad and a good mobile-game ad look nothing alike. A single global model will regress to generic features (fast cuts, faces) and penalize legitimately good ads in slower verticals (finance, B2B). Mitigation: segment by vertical/format at minimum for evaluation, likely for modeling.

Bottom line on A: legitimate, but it is a research project with a multi-month validation timeline and a real chance the honest answer is "predictive power is too weak to ship," not an engineering task with a knowable delivery date.

### 3.3 Candidate definition B: rule-based diagnostics against known creative best practices

Definition: quality = adherence to a checklist of practices that platform creative-strategy teams already publish and that advertisers already act on informally (e.g., hook within 3 seconds, captions present since most viewers watch muted, vertical full-bleed framing, brand/product visible early, shot length variety, clear CTA presence). This is not a prediction, it is a rules engine over extracted signals.

What makes this credible:
- The rules are sourced from established, publishable creative guidance, not invented, so we are not claiming novel insight, just automating an existing manual review process.
- It is directly explainable: "no captions detected, and 68% of viewers watch with sound off" is a sentence a creative strategist can act on today, with no model risk.
- It can be validated indirectly and honestly: we can check whether ads that pass more checklist items tend to have higher proxy metrics on average, as a directional sanity check, without claiming the checklist causes or fully predicts performance.

What makes this weaker, and where to be honest:
- It encodes today's best practices, which are themselves partly vibes — some are backed by internal research, some are received wisdom that spreads because everyone repeats it. We should tier the rules by evidence strength (published internal research vs. industry consensus vs. team opinion) and show that tier in the report so users know which flags are strong claims and which are soft suggestions.
- It will not distinguish a great ad from a merely competent one within the set that passes all checks — it has a low ceiling, it is a floor-raising tool, not a ranking tool.

### 3.4 Recommendation, stated plainly

Ship B first. It requires no labeled outcome data, is fully explainable, cannot embarrass us with a wrong causal claim, and is useful from day one. Treat A as an explicit R&D track with its own charter, its own success/kill criteria (Section 8), and do not let it block or get bundled into B's ship date. Never present B's rule-pass-rate and A's predicted-engagement-score in the same UI element without clearly separate labeling — conflating "this follows best practice" with "this will perform well" is exactly the credibility risk called out above.

## 4. Data and Labels

### 4.1 What we need, by track

- Track B (rules engine): needs zero labeled outcome data. It needs a moderate, diverse set of real short-form ads to test signal-extraction accuracy against (does our OCR/scene-cut/hook detector actually work across formats, languages, and production quality levels). Order of magnitude: a few hundred to low-thousands of videos, spanning verticals, is enough to validate extraction quality with manual spot-checks.
- Track A (proxy-metric model): needs videos paired with an observable outcome metric at reasonable volume (tens of thousands+ for a first pass, more per vertical if segmented) plus enough metadata to control for placement/targeting confounds.

### 4.2 Sourcing options and constraints

- Internal platform data (if this team has access to TikTok's own ad-serving logs and creative assets): by far the strongest option for Track A, since watch-through/completion telemetry already exists and is tied to real placements. Constraint: this is the most sensitive data category on the platform — advertiser creative and performance data is subject to strict internal data-access controls, per-advertiser data-use agreements, and almost certainly requires a formal data-access review, a defined retention policy, and legal/privacy sign-off before a research or production pipeline can touch it. This is not a fallback plan, it's the default assumption for approval lead time — budget for it explicitly rather than assuming engineering can start on day one.
- Public ad transparency libraries (Meta Ad Library, TikTok Creative Center/Top Ads, Google Ads Transparency Center): usable for Track B's extraction-validation corpus. Not usable for Track A in any rigorous way — these libraries generally do not expose per-ad watch-through/completion metrics, and terms of use for several of these libraries restrict bulk scraping, redistribution, and commercial reuse; each one's ToS needs individual legal review before we build a scraper against it, and we should assume rate limits and no guarantee of continued access.
- Licensed stock/ad-creative datasets or academic datasets (e.g., prior ad-effectiveness research datasets): worth a survey, but historically small, US/brand-skewed, and not short-form-vertical-video-native, so likely useful only as a secondary validation set, not a primary corpus.
- Self-generated corpus: have the internal creative team (or a contracted panel) produce/collect a rated set of ads with structured human ratings against the same rubric used in Track B, rather than relying on an organic performance label. This gives a defensible "expert-agreement" label we can validate models against, and sidesteps most licensing issues since we control provenance. This is the recommended fallback if internal platform data access is delayed or public sourcing proves too legally constrained: it directly supports validating Track B (does our automated checklist agree with expert human raters) and can bootstrap a weak label for early Track A experimentation while the real data-access request is in flight.

### 4.3 Fallback if no labeled data materializes

If Track A's data access stalls indefinitely, the honest fallback is not to fake it with a weaker proxy — it's to not build Track A, and to invest further in Track B: broaden the rule set, add more languages/verticals to the extraction pipeline, and add inter-rater-validated human ratings as an optional "expert review" tier layered on top of the automated checklist. This is a legitimate, shippable, and honest V1+V2 product on its own.

## 5. Signal Extraction: What Correlates vs. What's Just Easy to Extract

This has to be answered against a specific definition of the outcome (Section 3), since "correlates with what" is not a well-formed question otherwise. Below, signals are graded against Track A's proxy metric (early watch-through) where there is reasonable external/industry precedent, and separately against their role in Track B.

| Signal | Plausible link to watch-through (Track A) | Role in Track B (rules) | Verdict |
|---|---|---|---|
| Hook in first 3 seconds (motion/cut/text/face change) | Strong, well-supported by industry creative research and consistent with how short-form recommendation/attention works | Core rule | Include — highest-confidence signal in the set |
| Captions/on-screen text presence in first few seconds | Strong — majority of mobile viewing is sound-off | Core rule | Include |
| Shot length / pacing distribution | Plausible directionally (very long static shots correlate with early drop-off) but weak and vertical-dependent (finance/testimonial ads legitimately run longer static shots) | Secondary rule, vertical-aware | Include with caveats, do not treat as universal |
| Face presence early in video | Plausible (faces draw attention) but confounded by vertical (UGC vs. product-demo ads) | Secondary rule | Include with caveats |
| Brand/logo visibility timing | Weak/no direct evidence tied to watch-through; this is a brand-recall and compliance concern, not an attention concern | Not a Track A feature; keep in Track B as a distinct "brand presence" diagnostic, not a quality signal | Include, but label separately from performance-adjacent signals |
| Generic object detection (e.g., "contains a dog," "contains a car") | No credible a priori link to performance unless tied to a specific vertical hypothesis | None currently | Exclude from V1 — this is the textbook example of a signal that's easy to extract (COCO-class object detectors are commodity) but has no argued connection to the outcome. Do not include it just because the model exists. |
| Color palette / brightness histograms | Weak, unvalidated | None currently | Exclude from V1 pending an actual hypothesis and test |
| Audio signals (music presence, speech, tempo) | Plausible, arguably as important as visual pacing for short-form, but out of scope for a CV/OCR-centric pipeline | Not in V1 | Flag as a known gap — a "creative quality" system for short-form video that ignores audio entirely is missing a first-order channel; call this out to the VP explicitly as a V2 scoping decision, not an oversight |

The discipline this table is meant to enforce: every signal in the report needs a one-sentence, falsifiable argument for why it's there. "We can extract it" is not that argument.

## 6. Service Architecture

### 6.1 API contract

```
POST /v1/creatives
  multipart upload or {video_url}, + optional metadata (advertiser_id, vertical, campaign_id)
  -> 202 Accepted { creative_id, status: "queued" }

GET /v1/creatives/{creative_id}
  -> { creative_id, status: "queued|processing|completed|failed",
       report: { ... } | null,
       error: { code, message } | null }

GET /v1/creatives/{creative_id}/report
  -> full structured report (only when status == completed)

POST /v1/creatives/{creative_id}/webhook  (registration, optional)
  -> caller-provided callback URL, invoked on completion/failure
```

Design choices and rationale:

- Ingestion is synchronous only up to validation (file format, duration, resolution, size limits) and enqueueing — the client gets a fast 202 with an ID. Actual processing is always asynchronous. Video CV pipelines (decode, scene detection, OCR, object detection) run seconds to low-minutes per video; forcing a client to hold a synchronous HTTP connection open for that is an anti-pattern that will cause timeouts and retries under any real load.
- Poll-or-webhook, not a required websocket/streaming contract — most integrating systems (internal dashboards, batch creative-review tooling) are fine polling every few seconds or registering a webhook; keep the contract simple.
- Idempotency: uploads should accept a client-provided idempotency key so retried uploads of the same creative don't double-process and double-bill compute.
- Versioned report schema (`report_version` field in the payload) from day one, since the rule set and (eventually) the model will change, and downstream consumers need to know what schema/rule-version produced a given report — treat rule-set changes like model version changes for reproducibility.

### 6.2 Pipeline stages (async worker path)

1. Ingest/validate: format check, transcode to a canonical intermediate (e.g., normalized frame rate/resolution) if needed, store raw asset.
2. Decode/sample: extract frames at a fixed sampling rate for scene-detection and OCR/object passes (full-frame CV on every frame of a 30-second 30fps video is wasteful; sample adaptively, denser around detected scene changes).
3. Scene/shot boundary detection (CPU-bound, cheap, e.g., histogram/perceptual-hash-based cut detection).
4. Parallel fan-out per sampled frame batch: OCR pass, object/logo detection pass — these are the GPU-bound stages.
5. Aggregation: merge per-frame detections into timed segments/entities, compute pacing statistics, evaluate hook detector.
6. Rules engine (Track B): pure function over the aggregated feature set, no ML inference, cheap, deterministic, easy to unit test.
7. (Track A, when it exists): proxy-metric model inference over the same feature set, versioned and logged separately from the rules output.
8. Report assembly and persistence; trigger webhook if registered.

### 6.3 Storage layout

- Object storage (blob store): raw uploaded video, normalized/transcoded video, and extracted keyframes. Content-addressed (hash-based) storage keys so identical re-uploads don't duplicate storage.
- Metadata/job database (relational): creative_id, status, timestamps, advertiser/campaign metadata, pipeline version, report schema version — the operational source of truth for job state.
- Feature store: per-creative extracted features (scene boundaries, OCR tokens with timing, detections with bounding boxes) — this is the reusable artifact. Store it separately from the final report so that when the rules engine or model version changes, we can re-run scoring without re-running the expensive CV extraction.
- Report store: final structured report, versioned, immutable once written (a new rule/model version produces a new report record, not an overwrite) — needed for auditability if an advertiser or internal team disputes a flag, and for offline evaluation of rule/model changes against historical creatives.

### 6.4 Where ML inference sits

- CV inference (scene detection, OCR, object/logo detection) runs as a dedicated inference service behind the async worker, not embedded in the API layer — this is the GPU-bound, autoscaled tier, kept stateless and horizontally scalable independent of the API/ingestion tier.
- Use existing, proven components rather than training custom detectors for V1: an off-the-shelf scene-cut detector, a hosted or open-weight OCR model, and a general object-detection model fine-tuned only for the specific brand-logo-detection need (that part likely does need custom training/fine-tuning against a logo dataset; the rest does not).
- Track A's proxy-metric model, once it exists, is a separate versioned model artifact served from the same inference tier but logically distinct from the CV extractors — it consumes their output as features rather than raw video, so it can be retrained/redeployed independently and cheaply (no need to re-run video decode) as long as the feature store is stable.

### 6.5 Scaling from 1 video to 10,000

- At 1-10 videos/day: a single-node worker pulling off a queue is plenty; do not build autoscaling infrastructure for this volume, it's pure premature optimization.
- At the 10,000-video range (batch campaign review, or a self-serve tool with real traffic): the queue + horizontally-scaled stateless worker pool pattern above already covers this without redesign — the point of the architecture is that scaling is "add more workers/inference replicas," not a rewrite:
  - Ingestion/API tier scales independently and trivially (stateless, cheap).
  - CPU-bound stages (decode, scene detection) scale on standard autoscaled compute.
  - GPU-bound stages (OCR, object detection) are the actual cost and scaling bottleneck — batch inference requests across videos to improve GPU utilization rather than one-video-at-a-time inference calls, and autoscale the GPU pool on queue depth, not CPU, since GPU inference is the throughput-limiting step.
  - Backpressure: the queue absorbs bursts (e.g., a client submitting a 10,000-video campaign batch at once); set a max in-flight processing budget and let queue depth grow rather than trying to process everything immediately — surface expected completion time to the client via the status endpoint rather than promising instant turnaround at any volume.
  - Cost control: adaptive frame sampling (Section 6.2) and caching (identical creative re-submitted should hit the content-addressed store and skip re-processing) matter more at this volume than at small scale — worth instrumenting cost-per-video from the start so this is a measured number, not a guess, before committing to a self-serve or high-volume product surface.

## 7. Tech Stack

Principle: use boring, proven components for every stage where we are not the ones adding novel value (video decode, OCR, generic object detection, queueing, storage). Spend engineering effort only on the parts unique to this problem: the rules engine, the feature aggregation logic, brand-logo fine-tuning, and (later) the proxy-metric model.

- API/orchestration service: a typed backend service (Go or Python/FastAPI — Python if the team wants tighter integration with the ML tooling below, Go if operational simplicity/latency matters more; either is defensible, pick based on team's existing platform conventions rather than this project alone).
- Async job queue: a standard message queue (e.g., Kafka if this needs to integrate with existing platform event infrastructure, or a simpler managed queue if this is a standalone service) plus a worker framework for orchestrating the multi-stage pipeline (decode -> extract -> aggregate -> score) with retries and per-stage observability — a workflow orchestration layer (e.g., Temporal or an internal equivalent) is worth it specifically because this pipeline has multiple dependent stages with different failure modes (a transient OCR-service timeout should retry that stage, not restart the whole video from scratch).
- Video decode/frame sampling: ffmpeg (industry standard, no reason to build custom).
- Scene/shot boundary detection: an established perceptual-hash or histogram-diff cut detector (e.g., PySceneDetect or equivalent); this does not need deep learning.
- OCR: a proven off-the-shelf OCR model/service; evaluate build-vs-use against whatever OCR capability already exists elsewhere on the platform (e.g., for content moderation) before building a new one — there is a real chance this already exists internally and this project should be a consumer, not a builder, of OCR.
- Object/logo detection: a standard object-detection architecture, fine-tuned specifically for brand-logo recognition against a curated logo dataset; general object classes (Section 5) are explicitly not a V1 investment.
- Feature store: a lightweight structured store (could be as simple as versioned JSON documents in the metadata DB for V1 — do not over-engineer a dedicated feature-store platform before Track A's model actually needs point-in-time feature retrieval for training).
- Metadata/job DB: a standard relational database (Postgres-class) — this is operational job-state data, not big-data-scale, no need for anything exotic.
- Object/blob storage: standard object storage (S3-class or internal equivalent).
- Inference serving: containerized inference services behind an autoscaled GPU pool (Kubernetes + a GPU-aware autoscaler, or an internal ML-serving platform if one exists — check before building one).
- Observability: standard metrics/tracing/logging stack, with per-pipeline-stage latency and failure-rate dashboards from day one, since a multi-stage async pipeline is exactly the kind of system where silent partial failures (e.g., OCR quietly returning empty results) are the most likely production incident.

## 8. Phased Roadmap

Phase 0 (2-3 weeks): Extraction pipeline + validation corpus. Build scene detection, OCR, hook detector. Validate accuracy by hand against a few hundred diverse manually-reviewed videos (Section 4.1). No rules, no scoring yet — the deliverable is "we trust the extracted signals."

Phase 1 (4-6 weeks): Rules engine (Track B) + API + async service shell, per Section 6. Ship to a small internal pilot group (e.g., internal creative strategists) for real usage and feedback before any external/self-serve exposure. Success criteria: extraction accuracy holds up on real traffic, pilot users find the flags actionable (measure via direct feedback, not a proxy metric — this phase has no model to evaluate quantitatively yet).

Phase 2 (parallel, ongoing R&D track, not gating Phase 1 ship): Track A data-access request and validation work per Section 4.2. Explicit checkpoint at end of Phase 2: either we have (a) a legally cleared, sufficiently large, adequately deconfounded labeled dataset and a model that beats a naive baseline (e.g., "predict the vertical average") by a meaningful, pre-agreed margin on held-out data — in which case we proceed to integrate it as an optional, separately-labeled signal in the report — or (b) we do not, in which case Track A is shelved or narrowed, and we say so plainly rather than quietly shipping a weak model under the "quality score" name.

Phase 3: broaden Track B rule coverage (more verticals, more languages, audio signals per the Section 5 gap), and/or scale-out work per Section 6.5 if usage volume justifies it.

## 9. Risks and Open Questions

- Data access timeline for Track A is the single biggest schedule risk and is largely outside engineering's control (legal/privacy review). Do not let Phase 1's ship date depend on it.
- Rule-set legitimacy: Section 3.3's evidence-tiering only works if we actually do the work of sourcing which best practices are backed by real internal research versus repeated folklore — this needs input from the creative-strategy/research org, not just engineering judgment.
- Vertical generalization: both tracks risk overfitting to whatever verticals dominate the validation corpus (likely e-commerce/DTC-heavy if sourced from public ad libraries). Explicitly test and report per-vertical performance rather than a single aggregate accuracy number.
- Confounding in Track A (Section 3.2) is a real risk of shipping a model that looks validated on offline metrics but is actually measuring targeting/ranking quality, not creative quality — this needs a specific mitigation plan (first-impression-only training data, at minimum) before we trust held-out AUC as sufficient validation.
- Audio is out of scope for V1 (Section 5) — flagging this now so it's a stated scoping decision the VP has signed off on, not a gap someone discovers later and asks why it was missed.
- Scope creep risk: brand-safety/compliance is adjacent enough (shares object/logo detection) that stakeholders will likely ask to fold it in. Recommend keeping it a separate workstream with a separate owner even if some CV components are shared, since compliance has different accuracy/recall requirements (false negatives are much more costly) than a creative-diagnostics tool.
