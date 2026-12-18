"""Links to the same upload on the run's earlier trackers, for a later tracker's torrent description
(upload.description.same_upload_links)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from helpers.tracker_trace import Scenario, Site, run_scenario
from helpers.uploader_dry_run import ACCOUNT_ID, USERNAME
from test_run_exit_status import dirs  # noqa: F401 (a fixture)

from salmon import cfg
from salmon.uploader.same_upload import SameUploads

RED_URL = "https://red.test/torrents.php?torrentid=1"
OPS_URL = "https://ops.test/torrents.php?torrentid=2"
CRUMBS_URL = "https://crumbs.test/torrents.php?torrentid=3"


def _site(
    site_string: str,
    *,
    username: str | None = USERNAME,
    account_id: int | None = ACCOUNT_ID,
    base_url: str | None = None,
) -> Any:
    return SimpleNamespace(
        site_string=site_string,
        username=username,
        account_id=account_id,
        base_url=base_url or f"https://{site_string.lower()}.test",
    )


def _flac(encoding: str = "Lossless") -> dict[str, Any]:
    return {"format": "FLAC", "encoding": encoding}


def _mp3(encoding: str) -> dict[str, Any]:
    return {"format": "MP3", "encoding": encoding}


def _link(tracker: str, username: str, account_id: int, url: str) -> str:
    return (
        f"The same upload by [url=https://{tracker.lower()}.test/user.php?id={account_id}]{username}[/url] "
        f"on {tracker}: {url}"
    )


def test_the_setting_off_leaves_notes_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", False)
    uploads = SameUploads()
    uploads.add(_site("RED"), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), "Ripped by me") == "Ripped by me"
    assert uploads.notes(_site("OPS"), _flac(), None) is None


def test_ops_links_the_earlier_red_upload(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED"), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), None) == _link("RED", USERNAME, ACCOUNT_ID, RED_URL)
    # Never a line for the same tracker.
    assert uploads.notes(_site("RED"), _flac(), None) is None


def test_the_line_links_the_uploader_with_their_tracker_account(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(
        _site("RED", username="Alice", account_id=1234, base_url="https://redacted.sh"),
        _flac(),
        "https://redacted.sh/torrents.php?torrentid=1",
    )

    assert uploads.notes(_site("OPS"), _flac(), None) == (
        "The same upload by [url=https://redacted.sh/user.php?id=1234]Alice[/url] on RED: "
        "https://redacted.sh/torrents.php?torrentid=1"
    )


def test_without_an_account_id_the_username_is_not_linked(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED", username="Alice", account_id=None), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), None) == f"The same upload by Alice on RED: {RED_URL}"


@pytest.mark.parametrize("username", [None, ""])
def test_without_a_username_the_line_is_the_old_one(monkeypatch, username: str | None) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED", username=username), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), None) == f"The same upload on RED: {RED_URL}"


def test_crumbs_links_red_then_ops(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED"), _flac(), RED_URL)
    uploads.add(_site("OPS"), _flac(), OPS_URL)

    assert uploads.notes(_site("CRUMBS"), _flac(), None) == (
        f"{_link('RED', USERNAME, ACCOUNT_ID, RED_URL)}\n{_link('OPS', USERNAME, ACCOUNT_ID, OPS_URL)}"
    )


def test_formats_and_encodings_do_not_cross(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    earlier = [
        (_flac("24bit Lossless"), "https://red.test/torrents.php?torrentid=1"),
        (_flac("Lossless"), "https://red.test/torrents.php?torrentid=2"),
        (_mp3("320"), "https://red.test/torrents.php?torrentid=3"),
        (_mp3("V0 (VBR)"), "https://red.test/torrents.php?torrentid=4"),
    ]
    for metadata, url in earlier:
        uploads.add(_site("RED"), metadata, url)

    for metadata, url in earlier:
        assert uploads.notes(_site("OPS"), metadata, None) == _link("RED", USERNAME, ACCOUNT_ID, url)
    # Nothing for a format no earlier tracker got.
    assert uploads.notes(_site("OPS"), _mp3("256"), None) is None


def test_the_users_notes_stay_on_top_with_a_blank_line(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED"), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), "Ripped by me\n\n") == (
        f"Ripped by me\n\n{_link('RED', USERNAME, ACCOUNT_ID, RED_URL)}"
    )


@pytest.mark.parametrize("notes", [None, "", "  \n\t "])
def test_blank_notes_count_as_none(monkeypatch, notes: str | None) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)
    uploads = SameUploads()
    uploads.add(_site("RED"), _flac(), RED_URL)

    assert uploads.notes(_site("OPS"), _flac(), notes) == _link("RED", USERNAME, ACCOUNT_ID, RED_URL)


# A run through the trace harness: two named trackers, RED then OPS, with the setting on. -yyy makes the FLAC's
# conversions too, so each later upload links its own earlier counterpart.


def _same_upload_links(monkeypatch, _album: Path) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)


def _run(monkeypatch, capsys, dirs, sites: dict[str, Site] | None = None):  # noqa: F811
    scenario = Scenario(
        "Same-upload links on the later tracker",
        trackers=("RED", "OPS"),
        sites=sites or {},
        setup=_same_upload_links,
    )
    _trace, world = run_scenario(monkeypatch, capsys, scenario, dirs)
    return world


def _upload_posts(world, code: str) -> list[dict[str, Any]]:
    return [
        dict(sent.fields)
        for sent in world.servers[code].sent
        if sent.method == "POST" and sent.query.get("action") == "upload"
    ]


def _label(post: dict[str, Any]) -> str:
    return f"{post['format']} {post['bitrate']}"


def test_a_later_tracker_links_the_matching_upload_on_the_earlier_tracker(monkeypatch, capsys, dirs) -> None:  # noqa: F811
    world = _run(monkeypatch, capsys, dirs)
    red, ops = _upload_posts(world, "RED"), _upload_posts(world, "OPS")

    assert [_label(post) for post in red] == ["FLAC Lossless", "MP3 320", "MP3 V0 (VBR)"]
    assert [_label(post) for post in ops] == [_label(post) for post in red]
    red_urls = [upload["url"] for upload in world.records[0].uploads if upload["tracker"] == "RED"]
    assert len(red_urls) == len(red)
    assert not any("The same upload" in str(post["release_desc"]) for post in red)
    red_base = world.servers["RED"].url
    for earlier_url, post in zip(red_urls, ops, strict=True):
        assert str(post["release_desc"]).startswith(
            f"The same upload by [url={red_base}/user.php?id={ACCOUNT_ID}]{USERNAME}[/url] on RED: {earlier_url}\n\n"
        )


def test_a_refused_first_post_leaves_no_line_on_the_second_tracker(monkeypatch, capsys, dirs) -> None:  # noqa: F811
    world = _run(monkeypatch, capsys, dirs, sites={"RED": Site(uploads=("refused",))})
    ops = _upload_posts(world, "OPS")

    assert ops
    assert not any("The same upload" in str(post["release_desc"]) for post in ops)
