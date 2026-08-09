"""End-to-end tests over the real API, real SQLite, real filesystem stores.

The worker loop is not started; these call the same claim/run functions it does,
so the async boundary is exercised without a background process.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from ccq.api.main import app
from ccq.storage import db, features as feature_store, reports as report_store
from ccq.worker import runner


def submit(client: TestClient, path, **form) -> dict:
    with path.open("rb") as handle:
        response = client.post(
            "/v1/creatives",
            files={"file": (path.name, handle, "video/mp4")},
            data=form,
        )
    assert response.status_code == 202, response.text
    return response.json()


def drain() -> int:
    processed = 0
    while (job_id := db.claim_job()) is not None:
        runner.run_one(job_id)
        processed += 1
    return processed


def test_submit_returns_202_and_does_not_process_inline(isolated_data, fixtures):
    with TestClient(app) as client:
        accepted = submit(client, fixtures / "varied_shots.mp4")
        assert accepted["status"] == "queued"

        # Nothing has run the pipeline yet: this is the async boundary.
        status = client.get(f"/v1/creatives/{accepted['creative_id']}").json()
        assert status["status"] == "queued"
        assert status["report"] is None

        report_response = client.get(
            f"/v1/creatives/{accepted['creative_id']}/report"
        )
        assert report_response.status_code == 409


def test_full_path_upload_to_report(isolated_data, fixtures):
    with TestClient(app) as client:
        accepted = submit(
            client, fixtures / "varied_shots.mp4", vertical="ecommerce"
        )
        creative_id = accepted["creative_id"]

        assert drain() == 1

        status = client.get(f"/v1/creatives/{creative_id}").json()
        assert status["status"] == "completed"
        assert status["error"] is None

        report = client.get(f"/v1/creatives/{creative_id}/report").json()

        assert report["report_type"] == "rule_based_diagnostic"
        assert report["report_version"] == "0.1.0"
        assert report["ruleset_version"] == "2026.08.0"
        assert report["creative_id"] == creative_id
        assert report["pipeline"]["feature_set_id"].startswith("sha256:")

        assert report["signals"]["scenes"]["count"] == 4
        assert len(report["signals"]["scenes"]["boundaries"]) == 4
        assert report["media"]["aspect_ratio"] == "9:16"

        assert len(report["rules"]) == 1
        rule = report["rules"][0]
        assert rule["rule_id"] == "pacing.shot_variety"
        assert rule["status"] == "pass"
        assert rule["evidence_tier"] == "team_opinion"
        assert rule["thresholds"]["min_shot_length_cv"] == 0.35

        assert report["summary"]["counts"]["pass"] == 1
        assert "quality_score" not in report
        assert "score" not in report


def test_uniform_clip_warns(isolated_data, fixtures):
    with TestClient(app) as client:
        accepted = submit(client, fixtures / "uniform_shots.mp4")
        drain()
        report = client.get(f"/v1/creatives/{accepted['creative_id']}/report").json()
        assert report["rules"][0]["status"] == "warn"


def test_single_shot_clip_is_not_evaluated(isolated_data, fixtures):
    with TestClient(app) as client:
        accepted = submit(client, fixtures / "single_shot.mp4")
        drain()
        report = client.get(f"/v1/creatives/{accepted['creative_id']}/report").json()
        rule = report["rules"][0]
        assert rule["status"] == "not_evaluated"
        assert rule["not_evaluated_reason"]


def test_features_and_report_are_separately_stored(isolated_data, fixtures):
    """Design 6.3. The feature set must be readable and rescorable on its own."""
    with TestClient(app) as client:
        accepted = submit(client, fixtures / "varied_shots.mp4")
        creative_id = accepted["creative_id"]
        drain()

    # Read the feature set back through the store, no video involved.
    report = report_store.latest_for_creative(creative_id)
    features = feature_store.get(report.pipeline.feature_set_id)
    assert features.signals.scenes.count == 4
    assert features.content_id() == report.pipeline.feature_set_id


def test_rescore_appends_a_report_and_never_overwrites(isolated_data, fixtures):
    from rescore import rescore  # scripts/ is on pythonpath via pyproject

    with TestClient(app) as client:
        accepted = submit(client, fixtures / "varied_shots.mp4")
        creative_id = accepted["creative_id"]
        drain()

        first = client.get(f"/v1/creatives/{creative_id}/report").json()
        rescore(creative_id)

        history = client.get(f"/v1/creatives/{creative_id}/reports").json()
        assert len(history["reports"]) == 2
        # Same features, new report id: the extraction was not repeated.
        assert len({r["feature_set_id"] for r in history["reports"]}) == 1
        assert first["report_id"] != history["reports"][0]["report_id"]


def test_duplicate_upload_is_deduped_by_content(isolated_data, fixtures):
    with TestClient(app) as client:
        first = submit(client, fixtures / "varied_shots.mp4")
        drain()
        second = submit(client, fixtures / "varied_shots.mp4")

        assert second["creative_id"] == first["creative_id"]
        assert second["duplicate_of_existing"] is True
        assert second["status"] == "completed"
        assert drain() == 0  # no new work enqueued


def test_unreadable_upload_rejected_synchronously(isolated_data, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"definitely not a video")
    with TestClient(app) as client:
        with junk.open("rb") as handle:
            response = client.post(
                "/v1/creatives", files={"file": (junk.name, handle, "video/mp4")}
            )
    assert response.status_code == 400
    assert "unreadable video" in response.json()["detail"]


def test_unknown_creative_returns_404(isolated_data):
    with TestClient(app) as client:
        assert client.get("/v1/creatives/does-not-exist").status_code == 404


def test_failed_job_surfaces_the_stage(isolated_data, fixtures):
    """Delete the blob after ingest so the pipeline fails at a known stage."""
    from ccq.storage import blobs

    with TestClient(app) as client:
        accepted = submit(client, fixtures / "varied_shots.mp4")
        creative_id = accepted["creative_id"]

        with db.session() as sess:
            creative = sess.get(db.Creative, creative_id)
            blob_path = blobs.path_for(creative.content_sha256, creative.blob_ext)
        blob_path.unlink()

        drain()  # retries until attempts are exhausted

        status = client.get(f"/v1/creatives/{creative_id}").json()
        assert status["status"] == "failed"
        assert status["error"]["stage"] == "decode"
        assert status["error"]["code"] == "blob_missing"
        assert status["attempts"] == 3


def test_report_json_is_persisted_verbatim(isolated_data, fixtures):
    with TestClient(app) as client:
        accepted = submit(client, fixtures / "varied_shots.mp4")
        drain()
        api_report = client.get(
            f"/v1/creatives/{accepted['creative_id']}/report"
        ).json()

    from ccq import config

    path = (
        config.REPORT_DIR / accepted["creative_id"] / f"{api_report['report_id']}.json"
    )
    on_disk = json.loads(path.read_text())
    assert on_disk["report_id"] == api_report["report_id"]
    assert on_disk["rules"] == api_report["rules"]
