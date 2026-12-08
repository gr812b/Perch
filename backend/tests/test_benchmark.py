"""Check the evaluation math without downloading models or importing ML packages."""

from app.features.benchmark import match, nms, tiles


def test_duplicate_detection_and_missed_bird():
    truth = [(0, 0, 20, 20), (40, 40, 60, 60)]
    predictions = [(truth[0], 0.9), (truth[0], 0.8), ((80, 80, 90, 90), 0.7)]
    matched, false_positives = match(predictions, truth)
    assert matched == {0}
    assert false_positives == 2
    assert len(nms(predictions)) == 2


def test_tiles_cover_image_edges():
    windows = tiles(1300, 900, 640, 0.2)
    assert windows[0] == (0, 0, 640, 640)
    assert windows[-1] == (660, 260, 1300, 900)
    assert all(0 <= x < r <= 1300 and 0 <= y < b <= 900 for x, y, r, b in windows)
    assert tiles(100, 50, 640, 0.2) == [(0, 0, 100, 50)]
    assert tiles(1300, 900, 0, 0.2) == [(0, 0, 1300, 900)]
