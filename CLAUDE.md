Read docs/DESIGN.md. That's a design doc for a production system at 
platform scale. I'm building a scoped reference implementation of it as 
a portfolio project — single machine, no GPU tier, no autoscaling, no 
Track A model.

Scope for this build:
- Phase 0 extraction: ffmpeg decode + adaptive frame sampling, scene/shot 
  boundary detection, OCR with timing and screen position, pacing stats, 
  hook-in-first-3s detector
- Phase 1 slice: the Track B rules engine (pure function over the feature 
  set, deterministic, unit-testable), plus the FastAPI service and async 
  worker per section 6.1-6.3
- Feature store and report store kept separate per 6.3, so rules can be 
  re-run without re-extracting
- report_version and rule-set versioning from day one

Explicitly out of scope: object/logo detection, Track A model, GPU 
serving, Kafka, Temporal, K8s, audio.

Before writing any code: propose the repo structure, the exact report 
JSON schema, and the initial rule set with an evidence tier on each rule. 
Stop there and let me review. Don't scaffold anything until I approve 
the schema.