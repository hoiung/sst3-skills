"""Film mode (shoot.py --film): frames are held at their time, scroll frames follow the
scroll, sheets and the list name every frame, and the normal mode is unchanged.

Needs Chromium (playwright install chromium) and Pillow. The fixture pages and the 2 s
clip (red 0-1 s, green 1-2 s) are committed, the clip as base64 text because the mirror
tool copies text files only; it is decoded into a temporary folder, so no ffmpeg is
needed. Pages are served over http with Range support (shoot.py refuses file://, and a
video seeks only where the server can send part of the file).
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

HERE = Path(__file__).resolve().parent
SHOOT = HERE.parent / "scripts" / "shoot.py"
FIXTURES = HERE / "fixtures" / "film"
PAGES = ("box", "video", "scroll", "raf", "entrance", "infinite", "beside", "reveal", "smooth")
VP = "desktop"
RED, GREEN, LIME = (255, 0, 0), (0, 170, 0), (0, 255, 0)


class RangeHandler(SimpleHTTPRequestHandler):
    """Static files with single byte-range support, so a <video> can seek."""

    def log_message(self, *args):  # keep pytest output clean
        pass

    def send_head(self):
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not rng or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        start_s, _, end_s = rng.removeprefix("bytes=").partition("-")
        start = int(start_s or 0)
        end = min(int(end_s) if end_s else size - 1, size - 1)
        f = open(path, "rb")
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self._range_left = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        left = getattr(self, "_range_left", None)
        if left is None:
            return super().copyfile(source, outputfile)
        outputfile.write(source.read(left))


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    site = tmp_path_factory.mktemp("site")
    for page in FIXTURES.glob("*.html"):
        shutil.copy(page, site / page.name)
    (site / "clip.mp4").write_bytes(base64.b64decode((FIXTURES / "clip.mp4.b64").read_text()))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(RangeHandler, directory=str(site)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def shoot(base: str, out: Path, pages: tuple[str, ...], film: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SHOOT), "--config", str(out / "none.json"), "--base-url", base,
           "--pages", ",".join(f"{p}:/{p}.html" for p in pages),
           "--viewports", f"{VP}:1440x900", "--out-dir", str(out)]
    if film:
        cmd.append("--film")
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return done


@pytest.fixture(scope="module")
def filmed(server, tmp_path_factory):
    out = tmp_path_factory.mktemp("film")
    shoot(server, out, PAGES)
    return out


def listing(out: Path, page: str) -> dict:
    return json.loads((out / f"{page}-{VP}-film.json").read_text())


def frame_at(out: Path, page: str, t: float) -> Image.Image:
    for fr in listing(out, page)["frames"]:
        if fr.get("t") == t:
            return Image.open(out / fr["file"]).convert("RGB")
    raise AssertionError(f"{page}: no frame at t={t}; have {[f.get('t') for f in listing(out, page)['frames']]}")


def left_edge(img: Image.Image, y: int, colour: tuple[int, int, int], tol: int = 60) -> int:
    """First x on row y whose pixel is within tol of colour; -1 if none."""
    for x in range(img.width):
        px = img.getpixel((x, y))
        if all(abs(a - b) <= tol for a, b in zip(px, colour)):
            return x
    return -1


def run_width(img: Image.Image, y: int, colour: tuple[int, int, int], tol: int = 60) -> int:
    return sum(1 for x in range(img.width)
               if all(abs(a - b) <= tol for a, b in zip(img.getpixel((x, y)), colour)))


def test_film_css_position_at_time(filmed):
    assert abs(left_edge(frame_at(filmed, "box", 0.5), 110, RED) - 50) <= 4
    assert abs(left_edge(frame_at(filmed, "box", 1.0), 110, RED) - 100) <= 4


def test_film_same_time_is_identical(filmed, server, tmp_path):
    shoot(server, tmp_path, ("box",))
    first = frame_at(filmed, "box", 1.0)
    second = frame_at(tmp_path, "box", 1.0)
    assert first.tobytes() == second.tobytes()


def test_film_video_frame_at_time(filmed):
    red = frame_at(filmed, "video", 0.5).getpixel((200, 112))
    green = frame_at(filmed, "video", 1.5).getpixel((200, 112))
    assert red[0] > 200 and red[1] < 60, red
    assert green[1] > 200 and green[0] < 60, green


def test_film_reduced_motion_still_full_page(filmed):
    still = Image.open(filmed / f"box-{VP}-still.png").convert("RGB")
    assert still.width == 1440 and still.height >= 3000
    assert left_edge(still, 110, (0, 0, 255)) == 0  # the reduced-motion style, not the moving one


def test_film_normal_mode_unchanged(server, tmp_path):
    shoot(server, tmp_path, ("box",), film=False)
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"box-{VP}.png"]


def test_film_scroll_step_frames(filmed):
    ys = [f["y"] for f in listing(filmed, "scroll")["frames"] if "y" in f]
    assert ys == [600, 1200, 1800, 2100]  # 3000 px page, 900 px viewport, 600 px steps, clamped


def test_film_scroll_timeline_untouched(filmed):
    # The scroll() box is first in the page, so seeking it with a time would have thrown
    # (shoot.py would exit non-zero) and left the time box running.
    assert abs(left_edge(frame_at(filmed, "scroll", 1.0), 110, GREEN) - 100) <= 4
    frames = {f["y"]: f["file"] for f in listing(filmed, "scroll")["frames"] if "y" in f}
    at600 = left_edge(Image.open(filmed / frames[600]).convert("RGB"), 310, RED)
    at1200 = left_edge(Image.open(filmed / frames[1200]).convert("RGB"), 310, RED)
    assert at600 > 0 and at1200 > at600 + 50, (at600, at1200)


@pytest.mark.parametrize("top", [1600, 1700])     # a scroll handler's frame callback; an IntersectionObserver
def test_film_scroll_step_runs_the_reveal_it_starts(filmed, top):
    # Both boxes enter view at the 1200 step: the page gets its scroll event before the
    # paused clock is run, the class is added, and the fade it starts is shown settled.
    frames = {f["y"]: f["file"] for f in listing(filmed, "reveal")["frames"] if "y" in f}
    at1200 = Image.open(filmed / frames[1200]).convert("RGB")
    assert run_width(at1200, top - 1200 + 20, GREEN) >= 190, run_width(at1200, top - 1200 + 20, GREEN)
    at600 = Image.open(filmed / frames[600]).convert("RGB")     # out of view at 600: no box drawn
    assert run_width(at600, 1, GREEN) == 0 and run_width(at600, 899, GREEN) == 0


def test_film_scroll_step_lands_on_a_smooth_scroll_page(filmed):
    # html{scroll-behavior:smooth}: each step still lands at once, so the frame labelled
    # y=600 has the bar placed at 600 at its top, and y=1200 the bar placed at 1200 (x 300).
    frames = {f["y"]: f["file"] for f in listing(filmed, "smooth")["frames"] if "y" in f}
    for y, left in ((600, 0), (1200, 300)):
        img = Image.open(filmed / frames[y]).convert("RGB")
        assert left_edge(img, 20, GREEN) == left and run_width(img, 20, GREEN) >= 190, \
            (y, left_edge(img, 20, GREEN), run_width(img, 20, GREEN))


def test_film_raf_counter_at_time(filmed):
    early = run_width(frame_at(filmed, "raf", 0.5), 110, RED)
    late = run_width(frame_at(filmed, "raf", 1.5), 110, RED)
    assert abs((late - early) - 200) <= 20, (early, late)  # 1 s of rAF time = 200 px


def test_film_entrance_held(filmed):
    # A 0.3 s entrance that runs during load is still there to seek: mid-way at 0.2 s.
    assert abs(left_edge(frame_at(filmed, "entrance", 0.2), 110, RED) - 133) <= 6


def test_film_infinite_only_spans_one_cycle(filmed):
    ts = [f["t"] for f in listing(filmed, "infinite")["frames"] if "t" in f]
    assert ts == [0.0, 0.5, 1.0, 1.5, 2.0]


def test_film_short_entrance_beside_video(filmed):
    # The 1 s box gets its own quarter points beside the 2 s video: mid-way at 0.5 s.
    assert abs(left_edge(frame_at(filmed, "beside", 0.5), 310, RED) - 100) <= 4


def test_film_sheets_and_list(filmed):
    for page in PAGES:
        lst = listing(filmed, page)
        assert lst["picture"] == f"{page}-{VP}.png" and (filmed / lst["picture"]).is_file()
        assert (filmed / lst["still"]).is_file()
        for fr in lst["frames"]:
            assert re.fullmatch(rf"{page}-{VP}-film-\d{{3}}\.png", fr["file"]) and (filmed / fr["file"]).is_file()
        assert len(lst["sheets"]) == math.ceil(len(lst["frames"]) / 6)
        for sheet in lst["sheets"]:
            assert Image.open(filmed / sheet).size == (1440, 1350)


def _shoot_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("shoot_for_pause_test", SHOOT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _RacingPage:
    """A page whose clock runs on between Date.now() and the pause, as a loaded browser's does."""

    def __init__(self, error, fail_times):
        self.reads, self.pauses, self._error, self._fail = [1_000_000.0, 1_000_400.0], [], error, fail_times
        self.clock = self

    def evaluate(self, js):
        assert js == "Date.now()"
        return self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]

    def pause_at(self, t):
        self.pauses.append(t)
        if len(self.pauses) <= self._fail:
            raise self._error("Clock.pause_at: Error: Cannot fast-forward to the past")


def test_film_pause_rereads_when_the_clock_ran_past():
    shoot = _shoot_module()
    page = _RacingPage(shoot.PlaywrightError, fail_times=1)
    t0 = shoot._pause_now(page)
    assert len(page.pauses) == 2 and t0 == page.pauses[1]
    assert t0.timestamp() == pytest.approx(1_000_400.0 / 1000 + shoot.PAUSE_LEAD_S)


def test_film_pause_other_error_not_retried():
    shoot = _shoot_module()
    page = _RacingPage(shoot.PlaywrightError, fail_times=0)
    page.pause_at = lambda t: (_ for _ in ()).throw(shoot.PlaywrightError("Target page has been closed"))
    with pytest.raises(shoot.PlaywrightError, match="closed"):
        shoot._pause_now(page)
