"""Links to the same upload on the run's earlier trackers (upload.description.same_upload_links)."""

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from helpers.tracker_trace import Scenario, Server, Site, run_scenario
from helpers.uploader_dry_run import ACCOUNT_ID, USERNAME, _album, _printed_uploads, _run_up
from test_run_exit_status import dirs  # noqa: F401 (a fixture)
from test_uploader_dry_run import (
    image_uploads,  # noqa: F401 (a fixture: see pytestmark)
)

from salmon import cfg
from salmon.uploader.same_upload import SameUploads

if TYPE_CHECKING:
    from salmon.trackers.base import BaseGazelleApi

pytestmark = pytest.mark.usefixtures("image_uploads")


def _site(
    name: str,
    *,
    username: str | None = USERNAME,
    account_id: int | None = ACCOUNT_ID,
    base_url: str | None = None,
) -> "BaseGazelleApi":
    return cast(
        "BaseGazelleApi",
        cast(
            "object",
            SimpleNamespace(
                site_string=name,
                username=username,
                account_id=account_id,
                base_url=base_url or f"https://{name.lower()}.test",
            ),
        ),
    )


def _meta(format_: str = "FLAC", encoding: str = "Lossless") -> dict[str, Any]:
    return {"format": format_, "encoding": encoding}


def _enabled(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)


@pytest.fixture
def torrents(monkeypatch, tmp_path) -> Path:
    downloads, torrents = tmp_path / "downloads", tmp_path / "torrents"
    downloads.mkdir()
    torrents.mkdir()
    monkeypatch.setattr(cfg.directory, "download_directory", str(downloads))
    monkeypatch.setattr(cfg.directory, "tmp_dir", None)
    monkeypatch.setattr(cfg.directory, "library_dirs", [])
    return torrents


# The notes


def test_same_upload_links_is_off_by_default() -> None:
    assert cfg.upload.description.same_upload_links is False


def test_setting_off_leaves_notes_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", False)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED"), _meta(), "https://red.test/torrents.php?torrentid=1")

    assert same_uploads.notes(_site("OPS"), _meta(), None) is None
    assert same_uploads.notes(_site("OPS"), _meta(), "my notes") == "my notes"


def test_ops_after_red_links_red(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED"), _meta(), "https://red.test/torrents.php?torrentid=1")

    assert same_uploads.notes(_site("OPS"), _meta(), None) == (
        "The same upload by [url=https://red.test/user.php?id=42]uploader[/url] on RED: "
        "https://red.test/torrents.php?torrentid=1"
    )
    # Never a line for the same tracker.
    assert same_uploads.notes(_site("RED"), _meta(), None) is None


def test_the_uploader_is_linked_with_their_tracker_account(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(
        _site("RED", username="Alice", account_id=1234, base_url="https://redacted.sh"),
        _meta(),
        "https://redacted.sh/torrents.php?torrentid=1",
    )

    assert same_uploads.notes(_site("OPS"), _meta(), None) == (
        "The same upload by [url=https://redacted.sh/user.php?id=1234]Alice[/url] on RED: "
        "https://redacted.sh/torrents.php?torrentid=1"
    )


def test_without_an_account_id_the_username_is_not_linked(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(
        _site("RED", username="Alice", account_id=None), _meta(), "https://red.test/torrents.php?torrentid=1"
    )

    assert same_uploads.notes(_site("OPS"), _meta(), None) == (
        "The same upload by Alice on RED: https://red.test/torrents.php?torrentid=1"
    )


@pytest.mark.parametrize("username", [None, ""])
def test_without_a_username_the_line_is_unchanged(monkeypatch, username) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED", username=username), _meta(), "https://red.test/torrents.php?torrentid=1")

    assert same_uploads.notes(_site("OPS"), _meta(), None) == (
        "The same upload on RED: https://red.test/torrents.php?torrentid=1"
    )


def test_crumbs_after_red_and_ops_links_red_then_ops(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    red = "https://red.test/torrents.php?torrentid=1"
    ops = "https://ops.test/torrents.php?torrentid=2"
    same_uploads.add(_site("RED"), _meta(), red)
    same_uploads.add(_site("OPS"), _meta(), ops)

    assert same_uploads.notes(_site("CRUMBS"), _meta(), None) == (
        "The same upload by [url=https://red.test/user.php?id=42]uploader[/url] on RED: "
        f"{red}\n"
        "The same upload by [url=https://ops.test/user.php?id=42]uploader[/url] on OPS: "
        f"{ops}"
    )


@pytest.mark.parametrize(
    ("format_", "encoding"),
    [
        ("FLAC", "24bit Lossless"),
        ("FLAC", "Lossless"),
        ("MP3", "320"),
        ("MP3", "V0 (VBR)"),
    ],
)
def test_formats_do_not_cross(monkeypatch, format_, encoding) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    urls = {
        ("FLAC", "24bit Lossless"): "https://red.test/torrents.php?torrentid=24",
        ("FLAC", "Lossless"): "https://red.test/torrents.php?torrentid=16",
        ("MP3", "320"): "https://red.test/torrents.php?torrentid=320",
        ("MP3", "V0 (VBR)"): "https://red.test/torrents.php?torrentid=v0",
    }
    for (sent_format, sent_encoding), url in urls.items():
        same_uploads.add(_site("RED"), _meta(sent_format, sent_encoding), url)

    assert same_uploads.notes(_site("OPS"), _meta(format_, encoding), None) == (
        f"The same upload by [url=https://red.test/user.php?id=42]uploader[/url] on RED: {urls[(format_, encoding)]}"
    )


def test_nothing_for_a_format_no_earlier_tracker_got(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED"), _meta("FLAC", "24bit Lossless"), "https://red.test/torrents.php?torrentid=24")

    assert same_uploads.notes(_site("OPS"), _meta("FLAC", "Lossless"), None) is None
    assert same_uploads.notes(_site("OPS"), _meta("MP3", "320"), "my notes") == "my notes"


def test_user_notes_stay_on_top_with_a_blank_line(monkeypatch) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED"), _meta(), "https://red.test/torrents.php?torrentid=1")

    assert same_uploads.notes(_site("OPS"), _meta(), "Ripped by me\n\n") == (
        "Ripped by me\n\n"
        "The same upload by [url=https://red.test/user.php?id=42]uploader[/url] on RED: "
        "https://red.test/torrents.php?torrentid=1"
    )


@pytest.mark.parametrize("notes", [None, "", "  \n\t "])
def test_blank_notes_are_only_the_links(monkeypatch, notes) -> None:
    _enabled(monkeypatch)
    same_uploads = SameUploads()
    same_uploads.add(_site("RED"), _meta(), "https://red.test/torrents.php?torrentid=1")

    assert same_uploads.notes(_site("OPS"), _meta(), notes) == (
        "The same upload by [url=https://red.test/user.php?id=42]uploader[/url] on RED: "
        "https://red.test/torrents.php?torrentid=1"
    )


# The run


def _enable_same_upload_links(monkeypatch, _album_path: Path) -> None:
    monkeypatch.setattr(cfg.upload.description, "same_upload_links", True)


def _posted_uploads(server: Server) -> list[dict[str, Any]]:
    return [dict(sent.fields) for sent in server.sent if sent.method == "POST" and sent.query.get("action") == "upload"]


def test_a_later_tracker_links_the_runs_earlier_uploads(monkeypatch, capsys, dirs) -> None:  # noqa: F811
    scenario = Scenario(
        "-t RED -t OPS -yyy, same_upload_links on",
        trackers=("RED", "OPS"),
        setup=_enable_same_upload_links,
    )
    _trace, world = run_scenario(monkeypatch, capsys, scenario, dirs)

    red, ops = _posted_uploads(world.servers["RED"]), _posted_uploads(world.servers["OPS"])
    assert len(red) == len(ops) == 3
    assert all("The same upload" not in upload["release_desc"] for upload in red)
    red_urls = [upload["url"] for upload in world.records[0].uploads if upload["tracker"] == "RED"]
    assert len(red_urls) == 3
    red_base = world.servers["RED"].url
    for upload, red_url in zip(ops, red_urls, strict=True):
        assert upload["release_desc"].startswith(
            f"The same upload by [url={red_base}/user.php?id={ACCOUNT_ID}]{USERNAME}[/url] on RED: {red_url}\n\n"
        )


def test_a_failed_first_post_leaves_no_line_on_the_next_tracker(monkeypatch, capsys, dirs) -> None:  # noqa: F811
    scenario = Scenario(
        "RED refuses the FLAC POST, same_upload_links on, OPS goes on",
        trackers=("RED", "OPS"),
        sites={"RED": Site(uploads=("refused",))},
        setup=_enable_same_upload_links,
    )
    _trace, world = run_scenario(monkeypatch, capsys, scenario, dirs)

    ops = _posted_uploads(world.servers["OPS"])
    assert ops
    assert all("The same upload" not in upload["release_desc"] for upload in ops)


def test_a_dry_run_links_the_earlier_dry_run_upload(monkeypatch, tmp_path, torrents) -> None:
    _enabled(monkeypatch)
    run = _run_up(
        monkeypatch,
        _album(tmp_path / "Album"),
        torrents,
        args=("--dry-run",),
        trackers=("RED", "OPS"),
    )

    assert run.result.exit_code == 0, run.result.output
    uploads = _printed_uploads(run.result.output)
    assert len(uploads) == 6
    red = [dict(fields) for _line, fields, _torrent in uploads[:3]]
    ops = [dict(fields) for _line, fields, _torrent in uploads[3:]]
    assert all("The same upload" not in upload["release_desc"] for upload in red)
    url = f"{run.tracker.url}/torrents.php?torrentid=<ID of the uploaded torrent>"
    for upload in ops:
        assert upload["release_desc"].startswith(
            f"The same upload by [url={run.tracker.url}/user.php?id={ACCOUNT_ID}]{USERNAME}[/url] on RED: {url}\n\n"
        )
