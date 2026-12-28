"""Classifier policy and durable journal integration; no downloaded weights."""

import time

import httpx

from app.features.classifier_worker import Queue
from app.features.observation_provider import Settings, Sync, Upstream
from app.features.observation_store import Capture, Store
from app.features.species_classifier import Consensus, choose_samples, scientific_label
from app.features.tracking import TrackSample, VideoTrack


def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("PERCH_SITE", "test")
    monkeypatch.setenv("PERCH_CAMERA", "backyard")
    monkeypatch.setenv("PERCH_FRIGATE_URL", "http://frigate:5000")
    monkeypatch.setenv("PERCH_YAWAMF_ENABLED", "false")
    store = Store(tmp_path / "journal.sqlite3")
    return store, Settings()


def test_direct_import_shadow_promotion_and_legacy_replay(tmp_path, monkeypatch):
    store, settings = setup(tmp_path, monkeypatch)
    now = time.time()
    event = {
        "id": "123.0-bird",
        "camera": "backyard",
        "label": "bird",
        "start_time": now - 120,
        "end_time": now - 100,
        "has_clip": True,
        "has_snapshot": True,
        "data": {"top_score": 0.8},
    }

    def respond(request):
        assert request.url.host == "frigate"
        return httpx.Response(200, json=[event] if request.url.path == "/api/events" else [])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        sync = Sync(store, settings, Upstream(settings, client))
        assert sync.run(now - 200, now - 5)["frigate_processed"] == 1
        oid = store.list("test")[0].id
        queue = Queue(store, settings, now - 200, "test-run")
        job = queue.claim(now)
        assert job["id"] == oid
        assert queue.claim(now) is None
        assert queue.finish(job, {"outcome": "identified", "species": "House Finch", "score": 0.8})
        assert store.get("test", oid).species is None  # shadow
        assert queue.publish() == 1
        assert store.get("test", oid).species == "House Finch"
        assert queue.publish() == 0
        sync.run(now - 200, now - 5)
        store.ingest(
            Capture(
                site="test",
                camera="backyard",
                provider="yawamf",
                source_id="99",
                event_id=event["id"],
                observed_at=now - 120,
                provider_species="Other Bird",
            ),
            {"legacy": True},
        )
        assert len(store.list("test")) == 1
        assert store.get("test", oid).species == "House Finch"
        assert store.get("test", oid).model == "perch-consensus:test-run"


def test_retries_lease_and_review_during_inference(tmp_path, monkeypatch):
    store, settings = setup(tmp_path, monkeypatch)
    now = time.time()
    oid = store.ingest(
        Capture(
            site="test",
            camera="backyard",
            provider="frigate",
            source_id="123-bird",
            event_id="123-bird",
            observed_at=now - 120,
            end=now - 60,
            has_clip=True,
        ),
        {},
    )
    queue = Queue(store, settings, now - 200, "test-run")
    first = queue.claim(now)
    second = queue.claim(now + 601)
    assert second["attempts"] == 2
    assert not queue.finish(first, {"outcome": "unknown"})
    assert queue.finish(second, {"outcome": "error"}, error=True, now=now + 602)
    assert queue.claim(now + 603) is None
    third = queue.claim(now + 723)
    assert third["attempts"] == 3
    store.edit("test", oid, {"species": "Northern Cardinal"})
    queue.finish(third, {"outcome": "identified", "species": "House Finch", "score": 0.9})
    assert queue.publish() == 0
    assert store.get("test", oid).species == "Northern Cardinal"


def test_adaptive_policy_and_measured_frames():
    class Model:
        def __init__(self, label, score):
            self.label, self.score, self.calls = label, score, 0

        def predict(self, _):
            self.calls += 1
            return [{"label": self.label, "score": self.score}]

    rope = Model("Haemorhous mexicanus", 0.2)
    binocular = Model("House Finch", 0.99)
    policy = Consensus(rope, binocular, {"haemorhous mexicanus": "House Finch"})
    assert policy.frame(None)[0] is None and binocular.calls == 0
    rope.score = 0.8
    assert policy.frame(None)[0] == {"species": "House Finch", "score": 0.8}
    excluded = Consensus(rope, binocular, policy.taxonomy, ["  house FINCH "])
    calls = binocular.calls
    accepted, evidence = excluded.frame(None)
    assert accepted is None
    assert evidence["regional_exclusion"] == "House Finch"
    assert binocular.calls == calls
    binocular.label = "Purple Finch"
    assert policy.frame(None)[0] is None
    assert scientific_label("123_Aves_Fringillidae_Haemorhous_mexicanus") == "Haemorhous mexicanus"
    box = (0.2, 0.2, 0.3, 0.3)
    track = VideoTrack(
        origin=100,
        samples=[
            TrackSample(offset=0, box=box),
            TrackSample(offset=1, box=box, estimated=True),
            TrackSample(offset=2, box=box),
            TrackSample(offset=2.1, box=box),
        ],
    )
    assert [s.offset for s in choose_samples(track, 102, 5)] == [2, 0]


def test_regional_guard_changes_run_identity(tmp_path, monkeypatch):
    import pytest

    from app.features import species_classifier as sc

    monkeypatch.setattr(sc, "ARTIFACTS", {})
    monkeypatch.setattr(sc, "file_digest", lambda _: "catalogue-hash")
    monkeypatch.setattr(sc, "crosswalk", lambda _: {"poecile carolinensis": "Carolina Chickadee"})
    monkeypatch.setattr(sc, "OnnxClassifier", lambda *args: object())
    _, old_run, _ = sc.load_models(tmp_path, 2, 5)
    _, guarded_run, metadata = sc.load_models(tmp_path, 2, 5, ["Carolina Chickadee"])
    assert old_run != guarded_run
    assert metadata["excluded_species"] == ["carolina chickadee"]
    _, repeated_run, _ = sc.load_models(tmp_path, 2, 5, [" CAROLINA CHICKADEE "])
    assert guarded_run == repeated_run
    with pytest.raises(ValueError, match="absent from taxonomy"):
        sc.load_models(tmp_path, 2, 5, ["not a valid bird label"])


def test_corrupt_frames_and_non_bird_preservation():
    # Optional image runtime in classifier image; standard CI needs no ML dependencies.
    import io

    import pytest

    pytest.importorskip("numpy")
    image = pytest.importorskip("PIL.Image")
    from app.features.species_classifier import crop_frame

    for color, expected in [((0, 128, 0), "extreme_green"), ((100, 100, 100), None)]:
        data = io.BytesIO()
        image.new("RGB", (200, 200), color).save(data, format="PNG")
        crop, reason = crop_frame(data.getvalue(), (0.1, 0.1, 0.5, 0.5))
        assert reason == expected
        assert (crop is None) == bool(expected)


def test_recorded_frame_worker_integration(tmp_path, monkeypatch):
    import io

    import pytest

    pytest.importorskip("numpy")
    image = pytest.importorskip("PIL.Image")
    from app.features.classifier_worker import classify

    store, settings = setup(tmp_path, monkeypatch)
    now = time.time()
    event = {
        "id": "123-crop",
        "camera": "backyard",
        "label": "bird",
        "start_time": now - 120,
        "end_time": now - 100,
        "has_clip": True,
        "data": {"box": [0.1, 0.1, 0.5, 0.5], "snapshot_frame_time": now - 115},
    }
    oid = store.ingest(
        Capture(
            site="test",
            camera="backyard",
            provider="frigate",
            source_id=event["id"],
            event_id=event["id"],
            observed_at=now - 120,
            end=now - 100,
            has_clip=True,
        ),
        {},
    )
    buffer = io.BytesIO()
    image.new("RGB", (400, 200), (128, 80, 50)).save(buffer, format="JPEG")

    def respond(request):
        if request.url.path == "/api/events/123-crop":
            return httpx.Response(200, json=event)
        if request.url.path == "/api/timeline":
            return httpx.Response(200, json=[])
        assert request.url.path.startswith("/api/backyard/recordings/")
        return httpx.Response(
            200, content=buffer.getvalue(), headers={"content-type": "image/jpeg"}
        )

    class Model:
        def __init__(self, label):
            self.label = label

        def predict(self, crop):
            assert crop.width > 200 and crop.height > 100
            return [{"label": self.label, "score": 0.9}]

    queue = Queue(store, settings, now - 200, "fake")
    job = queue.claim()
    policy = Consensus(
        Model("Haemorhous mexicanus"), Model("House Finch"), {"haemorhous mexicanus": "House Finch"}
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = classify(job, settings, store, Upstream(settings, client), policy, {}, 5)
    assert result["outcome"] == "identified"
    assert result["frames"][0]["requested_at"] == event["data"]["snapshot_frame_time"]
    assert result["frames"][0]["frame_sha256"]
    queue.finish(job, result)
    assert store.get("test", oid).species is None
    assert queue.publish() == 1
    assert store.get("test", oid).species == "House Finch"
