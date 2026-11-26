"""Tests for leontv.xmltv (synthetic XML only, no network)."""

from datetime import UTC, datetime

import pytest
from defusedxml import DefusedXmlException
from leontv.xmltv import parse_xmltv, parse_xmltv_time

UTC = UTC


def _doc(programmes: str, channels: str = "") -> bytes:
    return (f'<?xml version="1.0" encoding="UTF-8"?><tv generator-info="test">{channels}{programmes}</tv>').encode()


def test_basic_parse():
    data = _doc(
        channels=(
            '<channel id="one.example.com">'
            '<display-name lang="nl">Een</display-name>'
            "<display-name>One</display-name>"
            '<icon src="https://example.com/one.png"/>'
            "</channel>"
        ),
        programmes=(
            '<programme start="20260101200000 +0000" stop="20260101210000 +0000" '
            'channel="one.example.com">'
            "<title>First</title>"
            "<sub-title>Sub EN</sub-title>"
            '<sub-title lang="nl">Sub NL</sub-title>'
            '<desc lang="nl">Beschrijving</desc>'
            "<category>Drama</category><category>Thriller</category>"
            '<icon src="https://example.com/first.png"/>'
            "</programme>"
        ),
    )
    channels, programmes = parse_xmltv(data)
    assert len(channels) == 1
    ch = channels[0]
    assert ch.id == "one.example.com"
    assert ch.names == ["Een", "One"]
    assert ch.icon == "https://example.com/one.png"
    assert len(programmes) == 1
    p = programmes[0]
    assert p.channel == "one.example.com"
    assert p.start == datetime(2026, 1, 1, 20, 0, tzinfo=UTC)
    assert p.stop == datetime(2026, 1, 1, 21, 0, tzinfo=UTC)
    assert p.title == "First"
    assert p.subtitle == "Sub NL"
    assert p.desc == "Beschrijving"
    assert p.categories == ["Drama", "Thriller"]
    assert p.icon == "https://example.com/first.png"
    assert p.season is None and p.episode is None


def test_offsets_converted_to_utc():
    data = _doc(
        '<programme start="20260601120000 +0100" stop="20260601130000 +0100" '
        'channel="a.example.com"><title>A</title></programme>'
        '<programme start="20260601140000 +0200" stop="20260601150000 +0200" '
        'channel="a.example.com"><title>B</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [p.start for p in programmes] == [
        datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
        datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
    ]


def test_parse_time_formats():
    assert parse_xmltv_time("20260601123045 +0100") == datetime(2026, 6, 1, 11, 30, 45, tzinfo=UTC)
    assert parse_xmltv_time("20260601123045 -0530") == datetime(2026, 6, 1, 18, 0, 45, tzinfo=UTC)
    # No offset, winter date: Europe/Amsterdam is UTC+1.
    assert parse_xmltv_time("20260101120000") == datetime(2026, 1, 1, 11, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        parse_xmltv_time("2026-06-01 12:30:45")


def test_no_offset_fold_zero_around_dst():
    # 2026-03-29 02:30 does not exist (spring-forward gap); fold=0 keeps
    # the pre-transition offset (CET, +01:00) -> 01:30 UTC.
    assert parse_xmltv_time("202603290230") == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    # 2026-10-25 02:30 is ambiguous (fall-back overlap); fold=0 takes the
    # first reading (CEST, +02:00) -> 00:30 UTC.
    assert parse_xmltv_time("202610250230") == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_missing_stop_filled_and_last_dropped():
    data = _doc(
        '<programme start="20260101200000 +0000" channel="a.example.com"><title>A</title></programme>'
        '<programme start="20260101210000 +0000" stop="20260101220000 +0000" '
        'channel="a.example.com"><title>B</title></programme>'
        '<programme start="20260101220000 +0000" channel="b.example.com"><title>C</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [(p.title, p.stop) for p in programmes] == [
        ("A", datetime(2026, 1, 1, 21, 0, tzinfo=UTC)),
        ("B", datetime(2026, 1, 1, 22, 0, tzinfo=UTC)),
    ]  # C: no stop and no following programme on its channel -> dropped


def test_zero_length_programmes_skipped():
    data = _doc(
        '<programme start="20260101210000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>Zero</title></programme>'
        '<programme start="20260101220000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>Negative</title></programme>'
        '<programme start="20260101230000 +0000" stop="20260102000000 +0000" '
        'channel="a.example.com"><title>OK</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [p.title for p in programmes] == ["OK"]


def test_missing_stop_fills_past_zero_length_programme():
    # "Fill" has no stop and its immediate successor "Zero" is zero-length
    # with the same start; "Fill" must take the next *later* start (OK's)
    # instead of being dropped, and "OK" must survive.
    data = _doc(
        '<programme start="20260101210000 +0000" channel="a.example.com">'
        "<title>Fill</title></programme>"
        '<programme start="20260101210000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>Zero</title></programme>'
        '<programme start="20260101230000 +0000" stop="20260102000000 +0000" '
        'channel="a.example.com"><title>OK</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [(p.title, p.stop) for p in programmes] == [
        ("Fill", datetime(2026, 1, 1, 23, 0, tzinfo=UTC)),
        ("OK", datetime(2026, 1, 2, 0, 0, tzinfo=UTC)),
    ]


def test_episode_numbers():
    data = _doc(
        '<programme start="20260101200000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>A</title>'
        '<episode-num system="xmltv_ns">2.4.</episode-num></programme>'
        '<programme start="20260101210000 +0000" stop="20260101220000 +0000" '
        'channel="a.example.com"><title>B</title>'
        '<episode-num system="onscreen">S01E05</episode-num></programme>'
        '<programme start="20260101220000 +0000" stop="20260101230000 +0000" '
        'channel="a.example.com"><title>C</title>'
        '<episode-num system="xmltv_ns">2/3.5.</episode-num></programme>'
    )
    _, programmes = parse_xmltv(data)
    # xmltv_ns is 0-based; "2.4." -> (3, 5); fraction "2/3.5." -> (3, 6).
    assert [(p.season, p.episode) for p in programmes] == [(3, 5), (1, 5), (3, 6)]


def test_episode_numbers_missing_stop_precedence():
    # D has no stop and a zero-length successor (C) with the same start;
    # D must survive with its stop filled from the next later programme,
    # and xmltv_ns "0.1." must take precedence over onscreen "S09E10".
    data = _doc(
        '<programme start="20260101230000 +0000" channel="a.example.com">'
        "<title>D</title>"
        '<episode-num system="onscreen">S09E10</episode-num>'
        '<episode-num system="xmltv_ns">0.1.</episode-num></programme>'
        '<programme start="20260101230000 +0000" stop="20260101230000 +0000" '
        'channel="a.example.com"><title>C</title></programme>'
        '<programme start="20260102000000 +0000" stop="20260102010000 +0000" '
        'channel="a.example.com"><title>E</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [(p.title, p.season, p.episode) for p in programmes] == [
        ("D", 1, 2),
        ("E", None, None),
    ]
    assert programmes[0].stop == datetime(2026, 1, 2, 0, 0, tzinfo=UTC)


def test_lang_nl_preferred():
    data = _doc(
        '<programme start="20260101200000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com">'
        '<title lang="en">English Title</title>'
        '<title lang="nl">Nederlandse titel</title>'
        "<sub-title>First sub</sub-title>"
        '<sub-title lang="nl">Tweede sub</sub-title>'
        "<desc>First desc</desc>"
        '<desc lang="nl">Nederlandse omschrijving</desc>'
        "</programme>"
    )
    _, programmes = parse_xmltv(data)
    p = programmes[0]
    assert p.title == "Nederlandse titel"
    assert p.subtitle == "Tweede sub"
    assert p.desc == "Nederlandse omschrijving"


def test_invalid_times_and_empty_title_skipped():
    data = _doc(
        '<programme start="not-a-time" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>Bad start</title></programme>'
        '<programme start="20261301200000 +0000" stop="20261301210000 +0000" '
        'channel="a.example.com"><title>Bad month</title></programme>'
        '<programme start="20260101200000 +0000" stop="garbage" '
        'channel="a.example.com"><title>Bad stop</title></programme>'
        '<programme start="20260101200000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>   </title></programme>'
        '<programme start="20260101220000 +0000" stop="20260101230000 +0000" '
        'channel="a.example.com"><title>Good</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [p.title for p in programmes] == ["Good"]


def test_sorted_by_channel_then_start():
    data = _doc(
        '<programme start="20260101220000 +0000" stop="20260101230000 +0000" '
        'channel="b.example.com"><title>B2</title></programme>'
        '<programme start="20260101200000 +0000" stop="20260101210000 +0000" '
        'channel="a.example.com"><title>A1</title></programme>'
        '<programme start="20260101210000 +0000" stop="20260101220000 +0000" '
        'channel="b.example.com"><title>B1</title></programme>'
        '<programme start="20260101213000 +0000" stop="20260101223000 +0000" '
        'channel="a.example.com"><title>A2</title></programme>'
    )
    _, programmes = parse_xmltv(data)
    assert [(p.channel, p.title) for p in programmes] == [
        ("a.example.com", "A1"),
        ("a.example.com", "A2"),
        ("b.example.com", "B1"),
        ("b.example.com", "B2"),
    ]


def test_too_large_raises_value_error():
    with pytest.raises(ValueError):
        parse_xmltv(b"0" * 100, max_bytes=99)


def test_doctype_with_entities_rejected():
    data = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE tv [<!ENTITY x "y">]>'
        b'<tv><programme start="20260101200000 +0000" stop="20260101210000 +0000" '
        b'channel="a.example.com"><title>&x;</title></programme></tv>'
    )
    with pytest.raises(DefusedXmlException):
        parse_xmltv(data)
