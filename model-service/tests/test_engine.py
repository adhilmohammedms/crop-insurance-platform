"""The arithmetic of the engine, checked with a stand-in model whose correct answer is known."""
import json

import numpy as np
import pytest
from conftest import WORK
from engine import flood as F
from engine.flood import CROP, FLOOD, OUTSIDE, FloodSegmenter
from engine.image_type import guess_image_type
from engine.quality import build_quality_report
from engine.roi import BoundaryError, parse_boundary, rasterize
from PIL import Image

GREEN, BLUE, BLACK = (60, 150, 60), (40, 60, 200), (5, 5, 5)


@pytest.fixture(scope="module")
def seg():
    return FloodSegmenter(WORK / "models" / "flood_colour.onnx")


def picture(path, width, height, flood=0.0, outside=0.0):
    """Left part flooded, right part outside the field, the rest crop."""
    a = np.empty((height, width, 3), np.uint8)
    a[:] = GREEN
    a[:, : round(width * flood)] = BLUE
    if outside:
        a[:, -round(width * outside):] = BLACK
    Image.fromarray(a).save(path)
    return a


def test_flood_share_is_flooded_crop_over_all_crop(seg, tmp_path):
    picture(tmp_path / "a.png", 1000, 700, flood=0.3, outside=0.2)
    r = seg.run(tmp_path / "a.png", tmp_path / "out")
    assert r.flood_percentage == pytest.approx(100 * 0.3 / 0.8, abs=0.01)     # outside is not in the ratio
    assert r.crop_pixels + r.outside_pixels == 1000 * 700
    mask = np.asarray(Image.open(tmp_path / "out" / "mask.png"))
    assert mask.shape == (700, 1000)
    assert (mask[:, :299] == FLOOD).all() and (mask[:, 302:798] == CROP).all() and (mask[:, 802:] == OUTSIDE).all()
    for name in ("photo.jpg", "flood.jpg"):
        assert Image.open(tmp_path / "out" / name).size == (1000, 700)


def test_storm_label_counts_as_ordinary_crop(seg):
    assert seg.lookup[seg.classes.index("storm_damage")] == CROP
    assert seg.lookup[seg.classes.index("healthy_corn")] == CROP


def test_no_crop_gives_no_percentage_instead_of_a_made_up_one(seg, tmp_path):
    picture(tmp_path / "a.png", 300, 300, outside=1.0)
    r = seg.run(tmp_path / "a.png", tmp_path / "out")
    assert r.flood_percentage is None
    assert "no_crop_found" in [f["code"] for f in build_quality_report(r, None, None, 0.1)["flags"]]


def test_outline_and_transparent_pixels_are_left_out(seg, tmp_path):
    a = picture(tmp_path / "a.png", 800, 600, flood=0.5)
    r = seg.run(tmp_path / "a.png", tmp_path / "o1", outline=[[0.25, 0], [1, 0], [1, 1], [0.25, 1]])
    assert r.outline_applied and r.flood_percentage == pytest.approx(100 / 3, abs=0.3)
    rgba = np.dstack([a, np.full(a.shape[:2], 255, np.uint8)])
    rgba[:, :200, 3] = 0
    Image.fromarray(rgba, "RGBA").save(tmp_path / "t.png")
    assert seg.run(tmp_path / "t.png", tmp_path / "o2").flood_percentage == pytest.approx(100 / 3, abs=0.3)


def test_known_ground_resolution_is_matched_and_the_map_keeps_its_size(seg, tmp_path):
    picture(tmp_path / "a.png", 1500, 900, flood=0.4)
    r = seg.run(tmp_path / "a.png", tmp_path / "out", gsd_m=0.05)
    assert (r.scale_matched, r.working_width, r.working_height) == (True, 750, 450)
    assert np.asarray(Image.open(tmp_path / "out" / "mask.png")).shape == (900, 1500)
    assert r.flood_percentage == pytest.approx(40, abs=0.3)


@pytest.mark.parametrize("views", [1, 2, 4, 8])
def test_every_number_of_views_gives_the_same_answer_on_an_easy_image(seg, tmp_path, views):
    picture(tmp_path / "a.png", 700, 600, flood=0.25)
    r = seg.run(tmp_path / "a.png", tmp_path / "out", views=views)
    assert r.views == views == len(r.view_flood_percentages)
    assert r.flood_percentage == pytest.approx(25, abs=0.2)


def test_views_are_exact_inverses():
    x = np.random.default_rng(0).random((1, 3, 8, 8), np.float32)
    for k in range(8):
        assert np.array_equal(F.invert_view(F.apply_view(x, k), k), x)


def test_tiles_cover_everything_and_huge_images_use_fewer_views(seg):
    for length in (1, 511, 512, 513, 1300, 5000):
        starts = F.generate_positions(length, 512, 256)
        assert starts[0] == 0 and starts[-1] + 512 >= length
        assert all(b - a <= 256 for a, b in zip(starts, starts[1:]))
    assert seg.plan(1000, 1000, 2, 50, 600)[0] == 2
    views, overlap, xs, ys = seg.plan(9000, 6000, 2, 50, 600)
    assert views * len(xs) * len(ys) <= 600


def test_disk_backed_run_gives_the_same_result(seg, tmp_path, monkeypatch):
    picture(tmp_path / "a.png", 900, 700, flood=0.35)
    first = seg.run(tmp_path / "a.png", tmp_path / "o1")
    monkeypatch.setattr(F, "RAM_BUDGET_BYTES", 1)
    second = seg.run(tmp_path / "a.png", tmp_path / "o2")
    assert (first.flood_pixels, first.crop_pixels) == (second.flood_pixels, second.crop_pixels)


def test_specks_are_found_in_bands_exactly_like_in_the_whole_image():
    rng = np.random.default_rng(5)
    for density in (0.15, 0.3, 0.45):
        binary = rng.random((400, 300)) < density
        whole = F.small_component_mask(binary, 11, rows=10_000)
        assert whole.any() and not whole.all()
        for rows in (1, 7, 64):
            assert np.array_equal(F.small_component_mask(binary, 11, rows=rows), whole), (density, rows)
    column = np.zeros((400, 5), bool)
    column[20:300, 2] = True                                                  # one long line is not a speck, wherever it is cut
    assert not F.small_component_mask(column, 11, rows=16).any()


def test_outline_rules():
    assert parse_boundary(None) is None
    for bad in ("nonsense", [[0, 0], [1, 1]], [[0, 0], [2, 0], [1, 1]], [[0, 0], [0, 0], [0, 0]]):
        with pytest.raises(BoundaryError):
            parse_boundary(bad)
    assert rasterize([[0, 0], [0.5, 0], [0.5, 1], [0, 1]], 100, 100).mean() == pytest.approx(0.5, abs=0.02)


def test_image_type_guess(tmp_path):
    rng = np.random.default_rng(1)
    base, other = (rng.random((64, 64)).repeat(8, 0).repeat(8, 1) for _ in range(2))
    noise = lambda: rng.random((512, 512)) * 0.1  # noqa: E731
    def save(name, *bands):
        Image.fromarray((np.dstack(bands) / 1.1 * 255).astype(np.uint8)).save(tmp_path / name)
        return guess_image_type(str(tmp_path / name))["guess"]
    assert save("ir.png", other + noise(), base + noise(), base + noise()) == "infrared"
    assert save("rgb.png", base + noise(), base + noise(), other + noise()) == "colour"
    assert save("grey.png", base, base, base) == "single_band"


def test_server_streams_progress_and_stays_inside_the_files_folder():
    from fastapi.testclient import TestClient
    from server import app
    client = TestClient(app)
    assert client.get("/health").json()["models"] == {"infrared": True, "colour": True}
    picture(WORK / "files" / "a.png", 900, 600, flood=0.5)
    body = {"image": "a.png", "out_dir": "scan1", "image_type": "colour"}
    events = [json.loads(line) for line in client.post("/scan", json=body).text.splitlines()]
    progress = [e["progress"] for e in events if "progress" in e]
    assert progress[0] == 0 and progress[-1] == 1 and progress == sorted(progress)
    result = events[-1]["result"]
    assert result["flood_percentage"] == pytest.approx(50, abs=0.2) and result["model"]["test_model"] is True
    assert (WORK / "files" / "scan1" / "flood.jpg").is_file()
    entered = json.loads(client.post("/scan", json={**body, "gsd_m": 0.1}).text.splitlines()[-1])["result"]
    assert entered["ground_resolution"]["source"] == "entered" and entered["ground_resolution"]["gsd_m"] == 0.1
    assert client.post("/scan", json={**body, "image": "../../secret"}).status_code == 400
    assert client.post("/scan", json={**body, "image": "missing.png"}).status_code == 404
    (WORK / "files" / "broken.png").write_bytes(b"not an image")
    broken = client.post("/scan", json={**body, "image": "broken.png"}).text.splitlines()
    assert "error" in json.loads(broken[-1])
    assert client.get("/health").json()["busy"] is False
