"""Fake-SDK/resource tests only; these are not real webcam/model evidence."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from mirrorbot.perception.capture import CaptureSource
from mirrorbot.perception.mediapipe_tracker import MediaPipeHandTracker


class Frame:
    shape = (2, 3, 3)
    dtype = "uint8"

    def __init__(self, *, rgb=False, mirrored=False):
        self.rgb = rgb
        self.mirrored = mirrored


class FakeCapture:
    def __init__(self, frames=(), *, opened=True, fps=25.0, frame_count=0):
        self.frames = iter(frames)
        self.opened = opened
        self.fps = fps
        self.frame_count = frame_count
        self.releases = 0

    def isOpened(self):
        return self.opened

    def read(self):
        return next(self.frames, (False, None))

    def get(self, property_id):
        return self.fps if property_id == 5 else self.frame_count

    def release(self):
        self.releases += 1
        self.opened = False


@pytest.fixture
def fake_sdk(monkeypatch):
    class CvError(Exception):
        pass

    cv2 = SimpleNamespace(
        CAP_ANY=0, CAP_DSHOW=700, CAP_MSMF=1400,
        CAP_PROP_FPS=5, CAP_PROP_FRAME_COUNT=7,
        COLOR_BGR2RGB=4, error=CvError,
        cvtColor=lambda frame, code: Frame(rgb=True, mirrored=frame.mirrored),
        flip=lambda frame, axis: Frame(rgb=frame.rgb, mirrored=True),
    )
    engine = SimpleNamespace(results=[], calls=[], closes=0, options=None)

    def detect(image, timestamp):
        engine.calls.append((image, timestamp))
        result = engine.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close():
        engine.closes += 1

    engine.detect_for_video = detect
    engine.close = close

    def create(options):
        engine.options = options
        return engine

    class BaseOptions:
        Delegate = SimpleNamespace(CPU="CPU")

        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    mp = SimpleNamespace(
        tasks=SimpleNamespace(
            BaseOptions=BaseOptions,
            vision=SimpleNamespace(
                RunningMode=SimpleNamespace(VIDEO="VIDEO"),
                HandLandmarkerOptions=lambda **kwargs: SimpleNamespace(**kwargs),
                HandLandmarker=SimpleNamespace(create_from_options=create),
            ),
        ),
        ImageFormat=SimpleNamespace(SRGB="SRGB"),
        Image=lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    return SimpleNamespace(cv2=cv2, mp=mp, engine=engine)


@pytest.fixture
def model_file(tmp_path):
    path = tmp_path / "fake-model.task"
    path.write_bytes(b"fake-sdk-test-only")
    return path


def hand_result(*, count=21, score=0.91):
    points = [SimpleNamespace(x=i / 30, y=0.4, z=-0.01) for i in range(count)]
    return SimpleNamespace(hand_landmarks=[points], handedness=[[
        SimpleNamespace(category_name="Left", score=score),
    ]])


def test_tracker_requires_existing_nonempty_model_before_imports(tmp_path):
    with pytest.raises(RuntimeError, match="not found"):
        MediaPipeHandTracker(tmp_path / "missing.task")
    empty = tmp_path / "empty.task"
    empty.touch()
    with pytest.raises(RuntimeError, match="empty"):
        MediaPipeHandTracker(empty)


def test_tasks_video_cpu_rgb_adapter_and_handedness_metadata(fake_sdk, model_file):
    fake_sdk.engine.results = [hand_result(), SimpleNamespace(hand_landmarks=[], handedness=[])]
    with MediaPipeHandTracker(model_file, 0.6, 0.7) as tracker:
        observations = tracker.detect(Frame(), 10)
        assert len(observations) == 1
        assert len(observations[0].landmarks) == 21
        assert observations[0].timestamp_ms == 10
        assert observations[0].landmarks[8].z == -0.01
        assert tracker.latest_handedness[0].label == "Left"
        assert tracker.latest_handedness[0].score == 0.91
        options = fake_sdk.engine.options
        assert options.running_mode == "VIDEO"
        assert options.base_options.delegate == "CPU"
        assert options.min_hand_detection_confidence == 0.6
        assert options.min_tracking_confidence == 0.7
        assert fake_sdk.engine.calls[0][0].data.rgb
        assert tracker.detect(Frame(), 11) == []
        assert tracker.latest_handedness == []
    tracker.close()
    assert fake_sdk.engine.closes == 1
    with pytest.raises(RuntimeError, match="closed"):
        tracker.detect(Frame(), 12)


@pytest.mark.parametrize("timestamp", [10, 9, -1, True, 10.0])
def test_tracker_rejects_nonincremental_or_invalid_timestamp(fake_sdk, model_file, timestamp):
    fake_sdk.engine.results = [hand_result()]
    with MediaPipeHandTracker(model_file) as tracker:
        tracker.detect(Frame(), 10)
        with pytest.raises(ValueError, match="timestamp"):
            tracker.detect(Frame(), timestamp)
    assert len(fake_sdk.engine.calls) == 1


def test_tracker_rejects_bad_frame_and_native_result_and_cleans_up(fake_sdk, model_file):
    fake_sdk.engine.results = [hand_result(count=20)]
    with MediaPipeHandTracker(model_file) as tracker:
        with pytest.raises(ValueError, match="BGR"):
            tracker.detect(object(), 1)
        with pytest.raises(RuntimeError, match="expected 21"):
            tracker.detect(Frame(), 1)
    assert fake_sdk.engine.closes == 1


def test_tracker_preserves_native_inference_failure(fake_sdk, model_file):
    fake_sdk.engine.results = [RuntimeError("native failure")]
    with MediaPipeHandTracker(model_file) as tracker:
        with pytest.raises(RuntimeError, match="native failure"):
            tracker.detect(Frame(), 3)
        with pytest.raises(ValueError, match="strictly"):
            tracker.detect(Frame(), 3)


def test_capture_construction_is_lazy_and_camera_timestamps_stay_strict(fake_sdk):
    calls = []
    capture = FakeCapture([(True, Frame()), (True, Frame())])

    def factory(*args):
        calls.append(args)
        return capture

    source = CaptureSource(capture_factory=factory, clock=lambda: 1.0)
    assert calls == []
    with pytest.raises(RuntimeError, match="explicitly"):
        source.read()
    with source:
        first, timestamp_a = source.read()
        _, timestamp_b = source.read()
        assert first.mirrored
        assert (timestamp_a, timestamp_b) == (0, 1)
    source.close()
    assert capture.releases == 1


def test_windows_backend_fallback_releases_failed_camera(fake_sdk, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    failed = FakeCapture(opened=False)
    usable = FakeCapture([(True, Frame())])
    backends = []

    def factory(source, backend):
        backends.append(backend)
        return failed if backend == 700 else usable

    with CaptureSource(capture_factory=factory) as source:
        assert source.backend == "MSMF"
        assert source.read() is not None
    assert backends == [700, 1400]
    assert failed.releases == usable.releases == 1


def test_camera_open_failure_and_dropped_frames_are_not_eof(fake_sdk):
    candidates = []

    def factory(*args):
        candidate = FakeCapture(opened=False)
        candidates.append(candidate)
        return candidate

    with pytest.raises(RuntimeError, match="Cannot open camera"):
        CaptureSource(capture_factory=factory).open()
    assert all(c.releases == 1 for c in candidates)
    capture = FakeCapture()
    source = CaptureSource(capture_factory=lambda *args: capture).open()
    with pytest.raises(RuntimeError, match="3 read attempts"):
        source.read()
    assert source.read_failures == 3
    assert capture.releases == 1
    assert not source.is_open


def test_camera_transient_drop_is_bounded_and_counted(fake_sdk):
    capture = FakeCapture([(False, None), (True, Frame())])
    with CaptureSource(capture_factory=lambda *args: capture) as source:
        assert source.read() is not None
        assert source.read_failures == 1


def test_video_uses_frame_index_timestamps_and_releases_at_eof(fake_sdk, tmp_path):
    video = tmp_path / "input.avi"
    video.touch()
    capture = FakeCapture([(True, Frame()), (True, Frame())], frame_count=2)
    with CaptureSource(video, mirror=False, capture_factory=lambda *args: capture) as source:
        first, timestamp_a = source.read()
        _, timestamp_b = source.read()
        assert not first.mirrored
        assert (timestamp_a, timestamp_b) == (0, 40)
        assert source.read() is None
        assert source.read() is None
    assert capture.releases == 1


def test_video_decode_failure_before_known_eof_is_reported(fake_sdk, tmp_path):
    video = tmp_path / "broken.avi"
    video.touch()
    capture = FakeCapture([], frame_count=3)
    with CaptureSource(video, capture_factory=lambda *args: capture) as source:
        with pytest.raises(RuntimeError, match="before the reported end"):
            source.read()
    assert capture.releases == 1


def test_video_missing_file_or_fps_fails_clearly(fake_sdk, tmp_path):
    with pytest.raises(RuntimeError, match="Video file not found"):
        CaptureSource(tmp_path / "missing.avi").open()
    video = tmp_path / "input.avi"
    video.touch()
    capture = FakeCapture(fps=0)
    with pytest.raises(RuntimeError, match="frame rate"):
        CaptureSource(video, capture_factory=lambda *args: capture).open()
    assert capture.releases == 1


def test_capture_reopen_keeps_timestamps_increasing(fake_sdk):
    captures = iter([FakeCapture([(True, Frame())]), FakeCapture([(True, Frame())])])
    source = CaptureSource(capture_factory=lambda *args: next(captures), clock=lambda: 1.0)
    with source:
        _, first = source.read()
    with source:
        _, second = source.read()
    assert second > first


@pytest.mark.parametrize("source", [-1, True, None])
def test_capture_invalid_source_is_rejected_without_camera(source):
    with pytest.raises(ValueError):
        CaptureSource(source)
