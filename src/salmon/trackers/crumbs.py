import re
from typing import Any

from salmon import cfg
from salmon.common import UploadFiles
from salmon.errors import UploadRefusedError
from salmon.trackers.base import BaseGazelleApi, TagRules
from salmon.trackers.credentials import credentials
from salmon.trackers.ops import OpsApi

# Crumbs refuses images in descriptions, and spectrals without their images are no use there.
_SPECTRALS = re.compile(r"\[hide=Spectrals\](?:\[hide=Zoomed\].*?\[/hide\]|.)*?\[/hide\]\n?", re.DOTALL)
# An image in a description: [img]URL[/img], [img=URL] or [img=WxH]URL[/img].
_IMAGE = re.compile(r"\[img\][^\[]*?\[/img\]|\[img=[^\]]*\](?:[^\[]*?\[/img\])?", re.IGNORECASE)


class CrumbsApi(BaseGazelleApi):
    # Crumbs runs OPS's Gazelle, with the format DSD and the bitrates DSD64 to DSD512 added to its upload form.
    TAG_RULES = TagRules(takes_dsd=True)
    # OPS's group page (its torrents' permalinks) and report types, as Crumbs runs the same software.
    parse_most_recent_torrent_and_group_id_from_group_page = (
        OpsApi.parse_most_recent_torrent_and_group_id_from_group_page
    )
    report_lossy_master = OpsApi.report_lossy_master

    def __init__(self):
        self.site_code = "CRUMBS"
        self.base_url = "https://crumbs.wtf"
        self.tracker_url = "https://tracker.crumbs.wtf"
        # Also the torrent's source flag, which Crumbs' rules ask to be CRUMBS.
        self.site_string = "CRUMBS"

        if cfg.tracker.crumbs:
            crumbs_cfg = cfg.tracker.crumbs
            if crumbs_cfg.dottorrents_dir:
                self.dot_torrents_dir = crumbs_cfg.dottorrents_dir
            else:
                self.dot_torrents_dir = cfg.directory.dottorrents_dir
        if creds := credentials("CRUMBS"):
            self.cookie = creds.session
            if creds.api_key:
                self.api_key = creds.api_key

        super().__init__()

        # OPS's release types, with Sampler and Event Pack
        self.release_types = {
            "Album": 1,
            "Soundtrack": 3,
            "EP": 5,
            "Anthology": 6,
            "Compilation": 7,
            "Sampler": 8,
            "Single": 9,
            "Demo": 10,
            "Live album": 11,
            "Split": 12,
            "Remix": 13,
            "Bootleg": 14,
            "Interview": 15,
            "Mixtape": 16,
            "DJ Mix": 17,
            "Concert Recording": 18,
            "Unknown": 21,
            "Event Pack": 22,
        }

    def upload_form_fields(self, metadata: dict[str, Any], track_data: dict[str, Any]) -> dict[str, Any]:
        """Give the provenance Crumbs requires, the edition's details and a DSD torrent's channels.

        Args:
            metadata: Release metadata of the torrent being uploaded.
            track_data: Track information of the files in that torrent.

        Returns:
            The provenance, scene or standard; the edition's other release types and other labels, each a list
            sent as one form part per item, with the hidden inputs the form sends beside them; its country and the
            first Discogs release URL of the metadata, if any; and for DSD, the channels.

        Raises:
            UploadRefusedError: If the files of a DSD torrent are neither all stereo nor all multichannel.
        """
        # The main type goes as releasetype, and may since have become one the source gave as another type.
        other_types = [kind for kind in metadata.get("other_types") or [] if kind != metadata.get("rls_type")]
        # The main label and catalogue number go as the edition's, and may since have become a pair the source gave
        # as another. The form takes 20 label pairs, the first of them the main one.
        main = _label_key(metadata.get("label"), metadata.get("catno"))
        labels = [pair for pair in metadata.get("other_labels") or [] if _label_key(*pair) != main][:19]
        fields: dict[str, Any] = {
            "provenance": "scene" if metadata.get("scene") else "standard",
            "release_types_present": "1",
            "release_types[]": [str(self.release_types[kind]) for kind in other_types if kind in self.release_types],
            "edition_labels_present": "1",
            "edition_label_name[]": [name for name, _catno in labels],
            # An empty catalogue number keeps its place: the two lists are sent as pairs.
            "edition_label_catalogue[]": [catno or "" for _name, catno in labels],
        }
        if metadata.get("country"):
            fields["edition_country"] = metadata["country"]
        if discogs := next((url for url in metadata.get("urls") or [] if "discogs.com/release/" in url), None):
            fields["edition_discogs"] = discogs
        if metadata["format"] == "DSD":
            fields["dsd_channels"] = self._dsd_channels(track_data)
        return fields

    def _dsd_channels(self, track_data: dict[str, Any]) -> str:
        """The form's channels option for these DSD files: Crumbs takes stereo and multichannel files separately."""
        channels = sorted({track["channels"] for track in track_data.values()})
        if channels == [2]:
            return "Stereo"
        if channels and channels[0] > 2:
            return "Multichannel"
        found = ", ".join(str(count) for count in channels) or "no"
        raise UploadRefusedError(
            f"{self.site_string} takes DSD files either all stereo or all multichannel, and the files of this torrent "
            f"have {found} channels: not uploading it there."
        )

    async def upload(self, data: dict, files: UploadFiles) -> tuple[int, int]:
        """Upload, sending the group's cover as the edition's cover too, the descriptions without images, and release
        types only with a new group.

        Args:
            data: Upload form data.
            files: UploadFiles containing files to upload.

        Returns:
            Tuple of (torrent_id, group_id).
        """
        data = {**data, "edition_cover": data.get("image")}
        for key in ("album_desc", "release_desc"):
            if data.get(key):
                data[key] = _without_images(data[key])
        if data.get("groupid"):
            # Release types are the group's: the form for an existing group sends none, and an empty list could
            # clear the ones it has.
            for key in ("release_types_present", "release_types[]"):
                data.pop(key, None)
        return await super().upload(data, files)


def _without_images(description: str) -> str:
    """The description without salmon's spectrals and without images."""
    return _IMAGE.sub("", _SPECTRALS.sub("", description))


def _label_key(name: str | None, catno: str | None) -> tuple[str, str]:
    """A label and catalogue number pair, compared as the merge compares labels."""
    return (name or "").strip().casefold(), (catno or "").strip().casefold()
