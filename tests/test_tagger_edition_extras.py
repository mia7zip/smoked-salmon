"""The edition's country, its labels after the first and its release types besides the main one."""

from copy import deepcopy
from itertools import product

import anyio
import pytest
from test_artist_credit_casebook import CASES, _record, parse
from test_tagger_combine import make_metadata

import salmon.tagger.review as review_module
from salmon.tagger.combine import _edition_extras, combine_metadatas
from salmon.tagger.sources.discogs import Scraper as DiscogsScraper
from salmon.tagger.sources.musicbrainz import Scraper as MusicBrainzScraper

EXTRAS = {"country": "Japan", "other_labels": [("Co", "C-1")], "other_types": ["Remix"]}
NONE = {"country": None, "other_labels": [], "other_types": []}
EDITION = {
    "label": "Main",
    "catno": "M-1",
    "edition_title": None,
    "upc": None,
    "country": "UK",
    "other_labels": [("Co", "C-1"), ("Dist", None)],
    "other_types": ["Remix"],
}


def test_musicbrainz_gives_the_labels_after_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    release = parse(_record(CASES / "bill-evans-sunday-village-vanguard.toml"), "musicbrainz", monkeypatch)

    assert release["other_labels"] == [("Original Jazz Classics", "OJCCD-140-2"), ("Riverside", "RLP-9376")]


def test_musicbrainz_gives_the_secondary_types_besides_the_release_type(monkeypatch: pytest.MonkeyPatch) -> None:
    release = parse(_record(CASES / "dj-kicks-kruder-dorfmeister.toml"), "musicbrainz", monkeypatch)

    assert (release["rls_type"], release["other_types"]) == ("Compilation", ["DJ Mix"])


@pytest.mark.parametrize(
    ("events", "country"),
    [
        ([{"date": "1990", "area": {"name": "United Kingdom", "iso-3166-1-codes": ["GB"]}}], "United Kingdom"),
        ([{"area": {"name": "[Worldwide]", "iso-3166-1-codes": ["XW"]}}], "Worldwide"),
        ([{"area": {"name": "[Unknown]"}}], None),
        ([{"date": "1990", "area": None}], None),
        ([], None),
    ],
)
def test_musicbrainz_gives_the_country_by_name_as_discogs_does(events: list, country: str | None) -> None:
    assert MusicBrainzScraper().parse_release_country({"release-events": events}) == country


def test_musicbrainz_leaves_out_a_placeholder_catno_and_a_label_info_with_no_label() -> None:
    soup = {
        "label-info": [
            {"label": {"name": "A"}, "catalog-number": "A1"},
            {"label": {"name": "B"}, "catalog-number": "[none]"},
            {"label": {"name": "C"}},
            {"label": None, "catalog-number": "D1"},
        ]
    }

    assert MusicBrainzScraper().parse_other_labels(soup) == [("B", None), ("C", None)]


def test_discogs_gives_the_country_the_labels_after_the_first_and_the_types_after_the_first() -> None:
    soup = {
        "country": "UK",
        "labels": [{"name": "A", "catno": "A1"}, {"name": "PMR Records (2)", "catno": "none"}],
        "formats": [{"name": "CD", "descriptions": ["Album", "Mini-Album", "Compilation"]}],
    }
    scraper = DiscogsScraper()

    assert scraper.parse_release_country(soup) == "UK"
    assert scraper.parse_other_labels(soup) == [("PMR Records", None)]
    assert scraper.parse_other_types(soup) == ["Compilation"]


@pytest.mark.parametrize(
    ("base", "source", "expected"),
    [
        ({"label": "Main"} | NONE, {"label": "Main"} | EXTRAS, (EXTRAS, "the same label")),
        ({"label": "Warp"} | NONE, {"label": "warp "} | EXTRAS, (EXTRAS, "the same label")),
        ({"label": None} | NONE, {"label": None} | EXTRAS, ({"other_types": ["Remix"]}, "no label")),
        ({"label": "Main"} | NONE, {"label": "Other"} | EXTRAS, ({"other_types": ["Remix"]}, "another label")),
        ({"label": "Main"} | EXTRAS, {"label": "Main", "country": "UK"}, ({}, "the same label")),
        ({"label": "Main"} | NONE, {"label": "Main"} | NONE, ({}, "the same label")),
    ],
)
def test_the_merge_takes_the_country_and_other_labels_only_under_the_same_label(
    base: dict, source: dict, expected: tuple
) -> None:
    assert _edition_extras(base, source) == expected


def test_the_merge_never_replaces_the_base_s_extras_nor_takes_another_label_s_country_or_labels() -> None:
    source = {"country": "UK", "other_labels": [("X", None)], "other_types": ["Live album"]}
    for label, has in product(("Main", "Other"), product((False, True), repeat=len(EXTRAS))):
        base = {"label": "Main"} | {key: (EXTRAS if on else NONE)[key] for key, on in zip(EXTRAS, has, strict=True)}
        extras, _why = _edition_extras(base, {"label": label} | source)

        assert not set(extras) & {key for key, value in base.items() if value}
        assert label == "Main" or not set(extras) & {"country", "other_labels"}


def test_the_merge_takes_each_extra_from_the_first_source_that_gives_it() -> None:
    files = make_metadata("Album") | {"label": "Main", "catno": "M-1"}
    musicbrainz = make_metadata("Album") | {"label": "Main", "country": "Japan", "other_labels": [("Co", "C-1")]}
    discogs = make_metadata("Album") | {"label": "Other", "country": "UK", "other_types": ["Remix"]}

    merged = combine_metadatas(("MusicBrainz", musicbrainz), ("Discogs", discogs), base=deepcopy(files))

    assert {key: merged[key] for key in EXTRAS} == EXTRAS


def test_the_edition_editor_round_trips_the_extras(monkeypatch: pytest.MonkeyPatch) -> None:
    metadata = deepcopy(EDITION)
    shown: list[str] = []

    async def fake_edit(text: str, **_kwargs) -> str:
        shown.append(text)
        return text.replace("UK", "Japan").replace("Remix", "Remix; Live album").replace("; Dist", "; Dist / D-2")

    monkeypatch.setattr(review_module.interaction, "edit", fake_edit)
    anyio.run(review_module._edit_edition_info, metadata)

    assert "Other Labels  : Co / C-1; Dist" in shown[0]
    assert metadata["country"] == "Japan"
    assert metadata["other_labels"] == [("Co", "C-1"), ("Dist", "D-2")]
    assert metadata["other_types"] == ["Remix", "Live album"]


def test_the_edition_editor_refuses_an_unknown_release_type(monkeypatch: pytest.MonkeyPatch) -> None:
    metadata = deepcopy(EDITION)
    shown: list[str] = []
    asked: list[str] = []

    async def fake_edit(text: str, **_kwargs) -> str:
        shown.append(text)
        # Asked to retry, the user closes the editor empty.
        return text.replace("UK", "Japan").replace("Remix", "Remix; Nonsense") if len(shown) == 1 else ""

    async def fake_confirm(question: str, **_kwargs) -> bool:
        asked.append(question)
        return True

    monkeypatch.setattr(review_module.interaction, "edit", fake_edit)
    monkeypatch.setattr(review_module.interaction, "confirm", fake_confirm)
    anyio.run(review_module._edit_edition_info, metadata)

    assert len(asked) == 1
    assert metadata == EDITION
