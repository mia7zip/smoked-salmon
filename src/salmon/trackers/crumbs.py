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

    def upload_form_fields(self, metadata: dict[str, Any], track_data: dict[str, Any]) -> dict[str, str]:
        """Give the provenance Crumbs requires, the edition's Discogs release and a DSD torrent's channels.

        Args:
            metadata: Release metadata of the torrent being uploaded.
            track_data: Track information of the files in that torrent.

        Returns:
            The provenance, scene or standard; the first Discogs release URL of the metadata, if any; and for DSD,
            the channels.

        Raises:
            UploadRefusedError: If the files of a DSD torrent are neither all stereo nor all multichannel.
        """
        fields = {"provenance": "scene" if metadata.get("scene") else "standard"}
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
        """Upload, sending the group's cover as the edition's cover too, and the descriptions without images.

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
        return await super().upload(data, files)


def _without_images(description: str) -> str:
    """The description without salmon's spectrals and without images."""
    return _IMAGE.sub("", _SPECTRALS.sub("", description))
