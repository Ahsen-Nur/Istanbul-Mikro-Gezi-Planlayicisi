import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from .geography import in_istanbul

from .contracts import (
    Coordinate,
    LineString,
    PlaceCandidate,
    Profile,
    Route,
    Seconds,
    Source,
)

BASE_URL = "https://api.heigit.org"
ATTRIBUTION = "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors"
SEARCH_URL = "https://playground.heigit.org/"
BOUNDS = {"min_lon": 27.95, "max_lon": 30.02, "min_lat": 40.75, "max_lat": 41.65}
TRANSIENT_STATUSES = {408, 500, 502, 503, 504}


class ProviderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PeliasPoint(BaseModel):
    type: Literal["Point"]
    coordinates: tuple[float, float]


class PeliasProperties(BaseModel):
    gid: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1)
    label: str | None = None
    source: str | None = None
    category: list[str] | str | None = None
    region: str | None = None
    region_a: str | None = None
    county: str | None = None
    borough: str | None = None
    layer: str | None = None
    addendum: dict[str, object] | None = None


def pelias_osm_tags(props: PeliasProperties) -> dict[str, str]:
    osm_data = (props.addendum or {}).get("osm") if isinstance(props.addendum, dict) else None
    if not isinstance(osm_data, dict):
        return {}
    return {
        str(k): str(v).strip()
        for k, v in osm_data.items()
        if isinstance(k, str) and isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip()
    }


class PeliasFeature(BaseModel):
    bbox: tuple[float, float, float, float] | None = None
    geometry: PeliasPoint
    properties: PeliasProperties


class PeliasResponse(BaseModel):
    features: list[PeliasFeature]


class RouteSummary(BaseModel):
    distance: Seconds
    duration: Seconds


class RouteProperties(BaseModel):
    summary: RouteSummary


class RouteFeature(BaseModel):
    geometry: LineString
    properties: RouteProperties


class RouteResponse(BaseModel):
    features: Annotated[list[RouteFeature], Field(min_length=1)]


class HeiGIT:
    def __init__(self, client: httpx.AsyncClient, api_key: str | None) -> None:
        self.client = client
        self._api_key = api_key
        self.addendum_tags: dict[str, dict[str, str]] = {}

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if not self._api_key:
            raise ProviderError("provider_not_configured", "Konum ve rota servisi için ORS_API_KEY gerekli.")
        if not self._api_key.isascii() or not self._api_key.isprintable():
            raise ProviderError("provider_auth", "Konum ve rota servisi için API anahtarı biçimi geçersiz.")
        for attempt in range(2):
            try:
                async with asyncio.timeout(7):
                    response = await self.client.request(
                        method, path, headers={"Authorization": self._api_key}, **kwargs
                    )
            except (httpx.TimeoutException, TimeoutError):
                error = ProviderError("provider_timeout", "Konum veya rota servisi zamanında yanıt vermedi.")
            except httpx.TransportError:
                error = ProviderError("provider_unavailable", "Konum veya rota servisine ulaşılamadı.")
            else:
                if response.is_success:
                    return response
                gateway_limit = response.status_code == 403 and any(
                    marker in response.content[:1024].lower()
                    for marker in (b"quota exceeded", b"rate limit exceeded")
                )
                if response.status_code == 429 or gateway_limit:
                    raise ProviderError("provider_quota", "Konum veya rota servisinin kullanım sınırı doldu. Daha sonra tekrar dene.")
                if response.status_code in {401, 403}:
                    raise ProviderError("provider_auth", "Konum veya rota servisi erişimi reddetti. API anahtarını ve yetkileri kontrol et.")
                if response.status_code in {400, 404, 422}:
                    raise ProviderError("provider_request_rejected", "Servis bu konum veya rota isteğini karşılayamadı.")
                error = ProviderError("provider_unavailable", "Konum veya rota servisi geçici olarak yanıt veremedi.")
                if response.status_code not in TRANSIENT_STATUSES or "Retry-After" in response.headers:
                    raise error
            if attempt == 0:
                await asyncio.sleep(0.25)
        raise error

    async def search(
        self, query: str, *, limit: int, venues_only: bool = False, near: Coordinate | None = None
    ) -> list[PlaceCandidate]:
        params: dict[str, str | float | int] = {"text": query, "size": limit, "boundary.country": "TUR"}
        params.update({f"boundary.rect.{key}": value for key, value in BOUNDS.items()})
        if venues_only:
            params["layers"] = "venue"
        if near is not None:
            params.update({"focus.point.lon": near.longitude, "focus.point.lat": near.latitude})
        response = await self._request("GET", "/pelias/v1/search", params=params)
        retrieved_at = datetime.now(UTC)
        try:
            features = PeliasResponse.model_validate_json(response.content).features
            candidates = {}
            for feature in features:
                props = feature.properties
                longitude, latitude = feature.geometry.coordinates
                coordinate = Coordinate(longitude=longitude, latitude=latitude)
                if not (BOUNDS["min_lon"] <= longitude <= BOUNDS["max_lon"]
                        and BOUNDS["min_lat"] <= latitude <= BOUNDS["max_lat"]):
                    continue
                categories = [props.category] if isinstance(props.category, str) else props.category or []
                extra_tags = pelias_osm_tags(props)
                if extra_tags:
                    self.addendum_tags[props.gid] = extra_tags
                candidates[props.gid] = PlaceCandidate(
                    place_id=props.gid, name=props.name, address_label=props.label,
                    coordinate=coordinate, categories=categories,
                    region=props.region or props.region_a, district=props.county or props.borough,
                    geographic_level=props.layer or (props.gid.split(":")[1] if ":" in props.gid else None),
                    bounding_box=feature.bbox,
                    source=Source(
                        provider="heigit-pelias", url=SEARCH_URL, attribution=ATTRIBUTION,
                        dataset=props.source, retrieved_at=retrieved_at,
                    ),
                )
        except ValidationError:
            raise ProviderError("provider_invalid_response", "Konum verisi okunamadı.") from None
        return [item for item in candidates.values() if in_istanbul(item)][:limit]

    async def route(self, coordinates: list[Coordinate], profile: Profile) -> Route:
        response = await self._request(
            "POST", f"/openrouteservice/v2/directions/{profile}/geojson",
            json={"coordinates": [[point.longitude, point.latitude] for point in coordinates]},
        )
        try:
            feature = RouteResponse.model_validate_json(response.content).features[0]
        except ValidationError:
            raise ProviderError("provider_invalid_response", "Servisten geçerli rota verisi alınamadı.") from None
        return Route(
            profile=profile, distance_m=feature.properties.summary.distance,
            duration_seconds=feature.properties.summary.duration, geometry=feature.geometry,
            source=Source(
                provider="openrouteservice", url=SEARCH_URL, attribution=ATTRIBUTION,
                dataset="openstreetmap", retrieved_at=datetime.now(UTC),
            ),
        )
