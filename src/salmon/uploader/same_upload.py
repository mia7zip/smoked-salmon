"""Links to the same upload on the run's earlier trackers, for a later tracker's torrent description
(upload.description.same_upload_links)."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from salmon import cfg

if TYPE_CHECKING:
    from salmon.trackers.base import BaseGazelleApi


@dataclass
class SameUploads:
    """The torrents an upload run sent, in order, as (tracker, format, encoding, URL, uploader name, account id,
    base URL)."""

    sent: list[tuple[str, str, str, str, str | None, int | None, str]] = field(default_factory=list)

    def add(self, gazelle_site: "BaseGazelleApi", metadata: dict[str, Any], url: str) -> None:
        """Remember a torrent this run uploaded, with the URL its upload got."""
        self.sent.append(
            (
                gazelle_site.site_string,
                metadata["format"],
                metadata["encoding"],
                url,
                gazelle_site.username,
                gazelle_site.account_id,
                gazelle_site.base_url,
            )
        )

    def notes(self, gazelle_site: "BaseGazelleApi", metadata: dict[str, Any], torrent_notes: str | None) -> str | None:
        """The notes for this upload's torrent description (rule 4); torrent_notes unchanged when the setting is
        off or no earlier torrent matches."""
        if not cfg.upload.description.same_upload_links:
            return torrent_notes
        links = [
            self._line(tracker, url, username, account_id, base_url)
            for tracker, format_, encoding, url, username, account_id, base_url in self.sent
            if tracker != gazelle_site.site_string
            and format_ == metadata["format"]
            and encoding == metadata["encoding"]
        ]
        if not links:
            return torrent_notes
        joined = "\n".join(links)
        if torrent_notes is None or not torrent_notes.strip():
            return joined
        return f"{torrent_notes.rstrip()}\n\n{joined}"

    @staticmethod
    def _line(tracker: str, url: str, username: str | None, account_id: int | None, base_url: str) -> str:
        if username and account_id is not None:
            return f"The same upload by [url={base_url}/user.php?id={account_id}]{username}[/url] on {tracker}: {url}"
        if username:
            return f"The same upload by {username} on {tracker}: {url}"
        return f"The same upload on {tracker}: {url}"
