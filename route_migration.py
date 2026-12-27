"""Local versioned route experiment. Operators supply a trusted root per tenant and case."""
from dataclasses import dataclass
import json
from pathlib import Path
import stat

from suspension_delta import unique_fields
from suspension_stages import recover, retire_empty, scope_digest


@dataclass(frozen=True)
class ReportRoute:
    root: Path
    tenant: str
    case: str
    name: str

    def __post_init__(self):
        if not self.tenant or not self.case:
            raise ValueError("A tenant and case are required.")
        if not self.name or self.name in (".", "..") or Path(self.name).name != self.name:
            raise ValueError("Report name must be a basename.")

    @property
    def digest(self):
        return scope_digest(Path(self.name), self.tenant, self.case)

    @property
    def marker(self):
        return self.root / (".route-v2-" + self.digest)

    def path(self, version):
        if version == "v1":
            return self.root / "parent-0" / self.name
        if version == "v2":
            bucket = int(self.digest, 16) % 4
            return self.root / "routes-v2" / f"parent-{bucket}" / self.name
        raise ValueError("Unknown route version.")

    def selected(self):
        try:
            info = self.marker.lstat()
        except FileNotFoundError:
            return "v1"
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Invalid route selector.")
        return "v2"

    def activate(self):
        # Both candidate and selector are independently installed atomically.
        # Publishers in this trusted tree always install complete assigned reports.
        self.lookup("v2")
        try:
            self.marker.mkdir(mode=0o700)
        except FileExistsError:
            if self.selected() != "v2":
                raise ValueError("Activation marker changed unexpectedly.")
            return "already-active"
        return "activated"

    def lookup(self, version=None):
        selected = self.selected() if version is None else version
        return self.parse(self.path(selected).read_bytes())

    def parse(self, content):
        return self.validate(self.decode(content))

    @staticmethod
    def decode(content):
        return json.loads(content.decode("utf-8"), object_pairs_hook=unique_fields)

    def validate(self, report):
        if not isinstance(report, dict) or report.get("tenant") != self.tenant or report.get("case") != self.case:
            raise ValueError("Report is outside the selected assignment.")
        for key in ("added", "removed"):
            ids = report.get(key)
            count = report.get(key + "_count")
            if not isinstance(ids, list) or type(count) is not int or count != len(ids):
                raise ValueError("Invalid changed ID list or count.")
            previous = ""
            encoding_error = None
            for child in ids:
                if not isinstance(child, str) or child <= previous or "\x00" in child:
                    raise ValueError("Invalid changed ID list or count.")
                previous = child
                if not child.isascii() and encoding_error is None:
                    try:
                        child.encode("utf-8")
                    except UnicodeEncodeError as error:
                        # Structural errors in this list take precedence.
                        encoding_error = error
            if encoding_error is not None:
                raise encoding_error
        if set(report["added"]).intersection(report["removed"]):
            raise ValueError("A child cannot be both added and removed.")
        if type(report.get("unchanged_count")) is not int or report["unchanged_count"] < 0:
            raise ValueError("Invalid unchanged count.")
        return report

    def recover(self, version):
        return recover(self.path(version), self.tenant, self.case)

    def retire(self, version):
        return retire_empty(self.path(version), self.tenant, self.case)
