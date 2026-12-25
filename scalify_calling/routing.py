"""Originating-number selection.

Milestone 1 has one configured number. The allowlist is an operator restriction.
It does not mean the telephony provider can reach that country.
"""

from __future__ import annotations

from dataclasses import dataclass

from scalify_calling.config import Settings


class RouteError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class OriginationRoute:
    route_id: str
    from_number: str
    provider: str
    note: str


def select_route(settings: Settings, destination_region: str | None) -> OriginationRoute:
    if not settings.retell_from_number:
        raise RouteError("No originating number is configured.")
    if not destination_region:
        raise RouteError("The destination number has no country region, so it cannot be routed.")
    allowed = set(settings.allowed_destination_countries)
    if destination_region not in allowed:
        raise RouteError(
            f"Destination country {destination_region} is not in ALLOWED_DESTINATION_COUNTRIES."
        )
    return OriginationRoute(
        route_id="primary",
        from_number=settings.retell_from_number,
        provider="retell",
        note=(
            "Single configured originating number. "
            "A number purchased in Retell is not assumed to reach every allowlisted country."
        ),
    )
