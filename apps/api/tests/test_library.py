from __future__ import annotations

from datetime import datetime
from xml.etree import ElementTree

import pytest

from leontv.library import (
    episode_paths,
    safe_name,
    season_episode,
    write_episode_nfo,
    write_tvshow_nfo,
)

SHOW = "De Wereld Draait Door"
START = datetime(2026, 11, 26, 14, 30)


def test_layout_and_names(tmp_path):
    paths = episode_paths(tmp_path, SHOW, START, "Gasten: Jansen", "mp4")
    show_dir = tmp_path / SHOW
    season_dir = show_dir / "Season 2026"
    video = season_dir / f"{SHOW} - 2026-11-26 1430 - Gasten Jansen.mp4"
    assert paths.show_dir == show_dir
    assert paths.dir == season_dir
    assert paths.video == video
    assert paths.nfo == video.with_suffix(".nfo")
    assert paths.thumb == video.with_name(video.stem + "-thumb.jpg")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('a/b\\c:d*e?f"g<h>i|j', "a b c d e f g h i j"),
        ("before\x00after\x1fend", "before after end"),
        ("   veel   ruimte  ", "veel ruimte"),
        (".", "Onbekend"),
        ("..", "Onbekend"),
        ("....", "Onbekend"),
        (" . . ", "Onbekend"),
        ("", "Onbekend"),
        ("a." * 20, "a." * 19 + "a"),  # alleen eindpunten weg
    ],
)
def test_safe_name(value, expected):
    assert safe_name(value) == expected


def test_safe_name_max_len():
    assert safe_name("a" * 150, max_len=10) == "a" * 10
    assert len(safe_name("a" * 150)) == 120
    assert safe_name("ab " + "c" * 100, max_len=4) == "ab c"


@pytest.mark.parametrize("ext", ["mp4", "mkv", "ts", "123"])
def test_ext_ok(tmp_path, ext):
    episode_paths(tmp_path, "Show", START, "T", ext)


@pytest.mark.parametrize("ext", ["MP4", "mp 4", "mp4567", ".mp4", "", "mp4/"])
def test_ext_invalid(tmp_path, ext):
    with pytest.raises(ValueError):
        episode_paths(tmp_path, "Show", START, "T", ext)


def test_path_stays_in_root(tmp_path):
    paths = episode_paths(tmp_path, "../../etc", START, "passwd", "mp4")
    root = tmp_path.resolve()
    assert paths.show_dir == root / "etc"
    for path in (paths.show_dir, paths.dir, paths.video, paths.nfo, paths.thumb):
        assert path.is_relative_to(root)


def test_symlink_escape_raises(tmp_path, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (tmp_path / "Show").symlink_to(outside)
    with pytest.raises(ValueError):
        episode_paths(tmp_path, "Show", START, "T", "mp4")


def test_episode_nfo_content(tmp_path):
    path = tmp_path / "sub" / "ep.nfo"  # mappen moeten aangemaakt worden
    write_episode_nfo(
        path,
        title="Afl. 1 — Café",
        show_title=SHOW,
        aired=datetime(2026, 11, 26, 14, 30),
        plot="Kennisgeving — Café.",
        season=2026,
        episode=11261430,
        unique_id="leon-123",
        channel_name="Leo TV",
        runtime_minutes=45,
        genres=["Nieuws", "Talk"],
    )
    assert path.read_bytes().startswith(b"<?xml")
    root = ElementTree.parse(path).getroot()
    assert root.tag == "episodedetails"
    assert root.findtext("title") == "Afl. 1 — Café"
    assert root.findtext("showtitle") == SHOW
    assert root.findtext("season") == "2026"
    assert root.findtext("episode") == "11261430"
    assert root.findtext("aired") == "2026-11-26"
    assert root.findtext("plot") == "Kennisgeving — Café."
    assert root.findtext("runtime") == "45"
    assert [g.text for g in root.findall("genre")] == ["Nieuws", "Talk"]
    assert root.findtext("studio") == "Leo TV"
    uid = root.find("uniqueid")
    assert uid.get("type") == "leontv"
    assert uid.get("default") == "true"
    assert uid.text == "leon-123"
    assert root.find("tag") is None


def test_episode_nfo_partial(tmp_path):
    path = tmp_path / "ep.nfo"
    write_episode_nfo(
        path,
        title="Afl. 2",
        show_title=SHOW,
        aired=START,
        plot="Halve.",
        season=2026,
        episode=1,
        unique_id="leon-2",
        channel_name="Leo TV",
        runtime_minutes=None,
        genres=[],
        partial=True,
    )
    root = ElementTree.parse(path).getroot()
    assert root.findtext("tag") == "gedeeltelijk"
    assert root.findtext("plot") == "Halve. (Gedeeltelijke opname.)"
    assert root.find("runtime") is None


def test_episode_nfo_utf8(tmp_path):
    path = tmp_path / "ep.nfo"
    write_episode_nfo(
        path,
        title="Öpnames",
        show_title=SHOW,
        aired=START,
        plot="Café",
        season=2026,
        episode=1,
        unique_id="u",
        channel_name="Leo TV",
        runtime_minutes=None,
        genres=[],
    )
    assert path.read_bytes().decode("utf-8").startswith("<?xml")
    assert ElementTree.parse(path).getroot().findtext("title") == "Öpnames"


def test_episode_nfo_strips_xml10_illegal_chars(tmp_path):
    path = tmp_path / "ep.nfo"
    write_episode_nfo(
        path,
        title="Afl. 3",
        show_title=SHOW,
        aired=START,
        plot="Oude\x00EPG\x01tekst\x1b[31mrood",
        season=2026,
        episode=1,
        unique_id="u",
        channel_name="Leo TV",
        runtime_minutes=None,
        genres=[],
    )
    assert ElementTree.parse(path).getroot().findtext("plot") == "OudeEPGtekst[31mrood"


def test_tvshow_nfo(tmp_path):
    show_dir = tmp_path / SHOW
    nfo = write_tvshow_nfo(
        show_dir, title=SHOW, plot="Een dagshow.", genres=["Talk"], unique_id="leon-1"
    )
    assert nfo == show_dir / "tvshow.nfo"
    root = ElementTree.parse(nfo).getroot()
    assert root.tag == "tvshow"
    assert root.findtext("title") == SHOW
    assert root.findtext("plot") == "Een dagshow."
    assert [g.text for g in root.findall("genre")] == ["Talk"]
    uid = root.find("uniqueid")
    assert uid.get("type") == "leontv"
    assert uid.text == "leon-1"
    # tweede schrijf poging mag niet overschrijven
    assert write_tvshow_nfo(show_dir, title="Anders", plot=None, genres=[], unique_id="x") == nfo
    assert ElementTree.parse(nfo).getroot().findtext("title") == SHOW


def test_season_episode():
    assert season_episode(datetime(2026, 11, 5, 9, 7)) == (2026, 11050907)
    assert season_episode(datetime(2025, 1, 2, 3, 4)) == (2025, 1020304)
