"""Crumbs (crumbs.wtf): its release types, the fields its upload form adds, and where salmon lists it."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import pytest
from aiohttp import web
from aiolimiter import AsyncLimiter
from helpers.config_compat import _base, _load
from helpers.cross_upload import _fixture
from multidict import MultiDictProxy

import salmon.trackers
from salmon import cfg, cross_upload
from salmon.common import UploadFiles
from salmon.config.validations import GazelleTrackerSettings
from salmon.errors import UploadRefusedError
from salmon.trackers.base import HttpResponse
from salmon.trackers.crumbs import CrumbsApi, _without_images
from salmon.trackers.red import RedApi
from salmon.uploader.spectrals import make_spectral_bbcode
from salmon.uploader.upload import compile_data_new_group


@pytest.fixture(autouse=True)
def _crumbs_with_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cfg.upload.compression, "use_upc_as_catno", False)
    # The suite's config has no [tracker.crumbs]: each test runs with this one.
    monkeypatch.setattr(cfg.tracker, "crumbs", GazelleTrackerSettings(session="crumbs-cookie", api_key="crumbs-key"))


def _metadata(**changes: Any) -> dict[str, Any]:
    return {
        "title": "Test Album",
        "artists": [("Main Artist", "main")],
        "group_year": 2020,
        "label": "Test Label",
        "catno": "TL-001",
        "rls_type": "Album",
        "year": 2021,
        "edition_title": None,
        "format": "FLAC",
        "encoding": "Lossless",
        "encoding_vbr": False,
        "source": "WEB",
        "scene": False,
        "tags": "electronic",
        "comment": None,
        "urls": [],
        "date": None,
        **changes,
    }


async def _sent_form(data: dict[str, Any]) -> MultiDictProxy[Any]:
    forms: list[MultiDictProxy[Any]] = []

    async def handle_ajax(request: web.Request) -> web.Response:
        if request.query.get("action") == "upload":
            forms.append(await request.post())
            return web.json_response({"status": "success", "response": {"torrentid": 7, "groupid": 3}})
        return web.json_response({"status": "success", "response": {"id": 1, "authkey": "a", "passkey": "p"}})

    app = web.Application()
    app.router.add_route("*", "/ajax.php", handle_ajax)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    api = CrumbsApi()
    api.base_url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    # Shadow the class-wide limiter: each test runs on its own event loop.
    api._rate_limiter = AsyncLimiter(100, 1)
    try:
        assert await api.upload(data, UploadFiles(torrent_data=b"torrent")) == (7, 3)
        (form,) = forms
        return form
    finally:
        await api.close()
        await runner.cleanup()


def test_a_new_group_goes_with_crumbs_release_type_provenance_edition_details_and_cover() -> None:
    metadata = _metadata(
        rls_type="Demo",
        urls=["https://www.discogs.com/release/123-Test-Album"],
        country="Japan",
        other_labels=[("Co Label", "CL-1"), ("Distributor", None)],
        other_types=["Live album", "Remix"],
    )
    tracks = {
        "01. Track.flac": {
            "channels": 2,
            "sample rate": 44100,
            "bit rate": 900_000,
            "precision": 16,
            "duration": 200,
            "t": SimpleNamespace(discnumber="1/1", tracknumber="1", artist=["Main Artist"], title="Track"),
        }
    }
    spectral_urls = {1: ["https://img.example/1.png", "https://img.example/2.png"]}
    spectral_ids = {1: "01. Track.flac"}
    data = compile_data_new_group(
        CrumbsApi(),
        "/release",
        metadata,
        tracks,
        False,
        "https://img.example/c.jpg",
        spectral_urls,
        spectral_ids,
        None,
        source_url="https://www.deezer.com/album/1",
    )

    form = anyio.run(_sent_form, data)

    # RED's Demo (17) is DJ Mix on Crumbs.
    assert form["releasetype"] == "10"
    assert form["provenance"] == "standard"
    assert form["edition_discogs"] == "https://www.discogs.com/release/123-Test-Album"
    assert form["image"] == form["edition_cover"] == "https://img.example/c.jpg"
    descriptions = form["album_desc"] + form["release_desc"]
    assert "[img" not in descriptions
    assert "Spectrals" not in descriptions
    assert "https://img.example/1.png" not in descriptions
    assert "[url=https://www.deezer.com/album/1] Deezer[/url]" in descriptions
    assert form["edition_country"] == "Japan"
    assert form["release_types_present"] == "1"
    assert form.getall("release_types[]") == ["11", "13"]
    assert form["edition_labels_present"] == "1"
    assert form.getall("edition_label_name[]") == ["Co Label", "Distributor"]
    assert form.getall("edition_label_catalogue[]") == ["CL-1", ""]


def test_an_existing_group_goes_without_release_types() -> None:
    metadata = _metadata(other_labels=[("Co Label", "CL-1")], other_types=["Live album"])
    data = {"groupid": 3, **CrumbsApi().upload_form_fields(metadata, {})}

    form = anyio.run(_sent_form, data)

    assert "release_types_present" not in form
    assert "release_types[]" not in form
    assert form["edition_labels_present"] == "1"
    assert form.getall("edition_label_name[]") == ["Co Label"]


# What the form sends for an edition with no other types or labels: its hidden inputs.
NO_EDITION_DETAILS = {
    "release_types_present": "1",
    "release_types[]": [],
    "edition_labels_present": "1",
    "edition_label_name[]": [],
    "edition_label_catalogue[]": [],
}
LABELS = [(f"Label {i}", f"L-{i}" if i % 2 else None) for i in range(1, 22)]


@pytest.mark.parametrize(
    ("changes", "fields"),
    [
        ({}, {"provenance": "standard"}),
        ({"scene": True}, {"provenance": "scene"}),
        (
            {
                "urls": [
                    "https://www.discogs.com/master/1",
                    "https://www.discogs.com/release/2",
                    "https://www.discogs.com/release/3",
                ]
            },
            {"provenance": "standard", "edition_discogs": "https://www.discogs.com/release/2"},
        ),
        ({"country": "Japan"}, {"provenance": "standard", "edition_country": "Japan"}),
        (
            {"rls_type": "Remix", "other_types": ["Live album", "Remix", "Audiobook"]},
            {"provenance": "standard", "release_types[]": ["11"]},
        ),
        (
            {"other_labels": [("test label ", "tl-001"), *LABELS]},
            {
                "provenance": "standard",
                "edition_label_name[]": [f"Label {i}" for i in range(1, 20)],
                "edition_label_catalogue[]": [f"L-{i}" if i % 2 else "" for i in range(1, 20)],
            },
        ),
    ],
    ids=["standard", "scene", "first discogs release", "country", "other types", "19 other labels, not the main one"],
)
def test_upload_form_fields(changes: dict[str, Any], fields: dict[str, Any]) -> None:
    assert CrumbsApi().upload_form_fields(_metadata(**changes), {}) == NO_EDITION_DETAILS | fields


@pytest.mark.parametrize(
    ("description", "sent"),
    [
        (
            "[pad=0|3][url=https://www.deezer.com/album/1][img]https://i.ibb.co/zHbd0GMm/deezer.png[/img] Deezer[/url]"
            "[/pad]",
            "[pad=0|3][url=https://www.deezer.com/album/1] Deezer[/url][/pad]",
        ),
        (
            "[img]https://i.ibb.co/4R16Ktwx/hires.png[/img] [b]24 bit [color=#2E86C1]44.1[/color] kHz[/b]\n",
            " [b]24 bit [color=#2E86C1]44.1[/color] kHz[/b]\n",
        ),
        (
            make_spectral_bbcode(
                {1: "01. Track.flac", 2: "02. Track.flac"},
                {1: ["https://img.example/1.png", "https://img.example/2.png"], 2: ["https://img.example/3.png"]},
            )
            + "Released on [b]2021-01-01[/b]\n",
            "Released on [b]2021-01-01[/b]\n",
        ),
        ("[IMG=300x300]https://img.example/3.png[/IMG]", ""),
        (
            "[b]No images[/b] [url=https://example.com]here[/url]",
            "[b]No images[/b] [url=https://example.com]here[/url]",
        ),
    ],
    ids=["icon in a link", "badge", "spectrals", "image with a size", "no images"],
)
def test_spectrals_and_images_are_left_out_of_a_description(description: str, sent: str) -> None:
    assert _without_images(description) == sent


def _dsd_tracks(*channels: int) -> dict[str, Any]:
    return {f"{i:02d}. Track.dsf": {"channels": count} for i, count in enumerate(channels, 1)}


@pytest.mark.parametrize(("channels", "sent"), [((2, 2), "Stereo"), ((6, 5), "Multichannel")])
def test_a_dsd_torrent_sends_its_channels(channels: tuple[int, ...], sent: str) -> None:
    metadata = _metadata(format="DSD", encoding="DSD64")

    assert CrumbsApi().upload_form_fields(metadata, _dsd_tracks(*channels))["dsd_channels"] == sent


@pytest.mark.parametrize(("channels", "found"), [((2, 6), "2, 6"), ((1,), "1")])
def test_a_dsd_torrent_neither_stereo_nor_multichannel_is_refused(channels: tuple[int, ...], found: str) -> None:
    metadata = _metadata(format="DSD", encoding="DSD64")

    with pytest.raises(UploadRefusedError, match=f"have {found} channels"):
        CrumbsApi().upload_form_fields(metadata, _dsd_tracks(*channels))


def test_a_dsd_cross_upload_reads_the_channels_from_the_files() -> None:
    response = _fixture("red-torrent-cd-log.json")
    response["torrent"].update(media="WEB", format="DSD", encoding="DSD128")
    data = cross_upload.compile_data(response, RedApi(), CrumbsApi())
    release = cross_upload.Release(label="1", response=response, path=Path(), data=data)
    release.track_data = _dsd_tracks(2, 2)

    assert cross_upload._target_form_fields(release, CrumbsApi())["dsd_channels"] == "Stereo"


def test_crumbs_is_listed_where_trackers_are() -> None:
    assert salmon.trackers.get_class("CRUMBS") is CrumbsApi
    # The torrent's source flag, as Crumbs' rules ask for it.
    assert CrumbsApi().site_string == "CRUMBS"
    assert "CRUMBS" in cross_upload.ESCAPED_DESCRIPTIONS


def test_the_upload_is_found_on_the_group_page_by_its_permalink() -> None:
    # As a Crumbs group page links each torrent.
    page = (
        '<a href="torrents.php?id=5658&amp;torrentid=6545#torrent6545" class="tooltip" title="Permalink">PL</a>'
        '<a href="torrents.php?id=5658&amp;torrentid=6546#torrent6546" class="tooltip" title="Permalink">PL</a>'
    )

    assert CrumbsApi().parse_most_recent_torrent_and_group_id_from_group_page(page) == (6546, 5658)


def test_a_lossy_web_report_goes_as_lossy_master(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []
    tracker = CrumbsApi()
    tracker.authkey = "a"

    async def report(_method: str, _url: str, **kwargs: Any) -> HttpResponse:
        sent.append(kwargs["data"])
        return HttpResponse(text="", url="https://crumbs.wtf/torrents.php?torrentid=555", status=200)

    monkeypatch.setattr(tracker, "_request", report)

    assert anyio.run(tracker.report_lossy_master, 555, "a comment", "WEB")
    assert [data["type"] for data in sent] == ["lossyapproval"]


def test_a_crumbs_table_loads_alone_and_can_be_the_default(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raw = _base(tmp_path)
    raw["tracker"] = {"crumbs": {"session": "c", "api_key": "k"}, "default_trackers": ["crumbs"]}
    raw["seedbox"] = [{"name": "box", "trackers": ["crumbs"]}]
    raw["image"] = {"crumbs": {"cover_uploader": "catbox"}}
    raw["proxy"] = {"services": {"crumbs": ""}}

    loaded, warnings = _load(tmp_path, raw, capsys)

    assert warnings == []
    assert loaded.tracker.red is None
    assert loaded.tracker.crumbs is not None and loaded.tracker.crumbs.api_key == "k"
    assert loaded.tracker.default_trackers == ["CRUMBS"]
    assert loaded.seedbox[0].trackers == ["CRUMBS"]
