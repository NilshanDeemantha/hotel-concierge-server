"""Typed side-effect accumulator collected while Xenia's tools run during a single reply."""

from dataclasses import dataclass, field


@dataclass
class ReplyEffects:
    """Captures deterministic follow-up artifacts triggered by AI tools during one answer cycle."""

    booked: list[dict] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    resend: list[dict] = field(default_factory=list)
    cancelled: list[tuple[dict, dict]] = field(default_factory=list)
    menus: list[str] = field(default_factory=list)
    spa_menu: bool = False
    dining_made: list[dict] = field(default_factory=list)
    dining_updated: list[dict] = field(default_factory=list)
    dining_cancelled: list[dict] = field(default_factory=list)

    def add_unique_booking(self, booking: dict) -> None:
        if not any(item["reference"] == booking["reference"] for item in self.booked):
            self.booked.append(booking)

    def add_unique_resend(self, booking: dict) -> None:
        if not any(item["reference"] == booking["reference"] for item in self.resend):
            self.resend.append(booking)

    def add_unique_dining(self, request: dict) -> None:
        if not any(item["reference"] == request["reference"] for item in self.dining_made):
            self.dining_made.append(request)

    def add_unique_dining_update(self, request: dict) -> None:
        if not any(item["reference"] == request["reference"] for item in self.dining_updated):
            self.dining_updated.append(request)

    def add_unique_dining_cancel(self, request: dict) -> None:
        if not any(item["reference"] == request["reference"] for item in self.dining_cancelled):
            self.dining_cancelled.append(request)

    def add_images(self, urls: list[str]) -> None:
        self.images.extend(url for url in urls if url not in self.images)
