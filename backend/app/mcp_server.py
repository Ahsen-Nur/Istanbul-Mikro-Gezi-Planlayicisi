import asyncio
from dataclasses import dataclass
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from typing import Annotated, TypeVar

import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.travel.catalog import place_details
from app.travel.contracts import (
    AlternativeMatches,
    Coordinate,
    ItineraryCheck,
    ItineraryStop,
    Limit,
    PlaceDetails,
    PlaceCandidate,
    PlaceId,
    PlaceMatches,
    Preferences,
    Profile,
    Query,
    Route,
)
from app.travel.heigit import BASE_URL, HeiGIT, ProviderError
from app.travel.osm import NOMINATIM_LOOKUP_URL, OVERPASS_URL, OpenStreetMap, enriched_candidate
from app.travel.validation import validate
from app.travel.discovery import discover, categories_for, resolve_local_area
from app.travel.geography import in_istanbul, same_region, area_scale, within_scope
from app.travel.osm import matches_category_preference, is_visit_worthy


class MCPSettings(BaseSettings):
    model_config = Settings.model_config
    ors_api_key: SecretStr | None = None
    osm_overpass_url: str = OVERPASS_URL
    osm_nominatim_url: str = NOMINATIM_LOOKUP_URL


Result = TypeVar("Result")


@dataclass
class ProviderContext:
    heigit: HeiGIT
    osm: OpenStreetMap


async def provider_call(request: Awaitable[Result]) -> Result:
    try:
        return await request
    except ProviderError as error:
        raise ToolError(f"{error.code}: {error}") from None


def create_server(
    api_key: str | None, *, catalog: Engine | None = None,
    transport: httpx.AsyncBaseTransport | None = None, overpass_url: str = OVERPASS_URL,
    nominatim_url: str = NOMINATIM_LOOKUP_URL,
) -> FastMCP:
    discovered_candidates: dict[str, list[PlaceCandidate]] = {}

    def _identity(candidate: PlaceCandidate) -> PlaceCandidate:
        return candidate.model_copy(update={"facts": None})

    def _seed_addendum(providers: ProviderContext, items: list[PlaceCandidate]) -> None:
        for item in items:
            extra = providers.heigit.addendum_tags.get(item.place_id)
            if extra:
                providers.osm.seed_partial_tags(item.place_id, extra)

    def remember_candidates(candidates: list[PlaceCandidate]) -> None:
        for candidate in candidates:
            base = _identity(candidate)
            versions = discovered_candidates.setdefault(candidate.place_id, [])
            if base not in versions:
                versions.append(base)

    @asynccontextmanager
    async def lifespan(_: FastMCP) -> AsyncIterator[ProviderContext]:
        async with httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=httpx.Timeout(5, connect=3),
            follow_redirects=False,
            transport=transport,
            trust_env=False,
        ) as client:
            yield ProviderContext(
                HeiGIT(client, api_key), OpenStreetMap(client, overpass_url, nominatim_url, persistent_poi_cache=transport is None),
            )

    server = FastMCP("Istanbul Mikro Gezi Planlayicisi", lifespan=lifespan, log_level="WARNING")

    @server.tool()
    async def search_places(
        query: Query, ctx: Context, limit: Limit = 5, near: Coordinate | None = None,
        search_area: Query | None = None,
    ) -> PlaceMatches:
        """İstanbul çevresinde ad veya arama terimiyle mekân adayları bulur. near, yakın sonuçlara öncelik verir."""
        providers: ProviderContext = ctx.request_context.lifespan_context
        discovered = await discover(providers.osm, query, search_area, near, providers.heigit)
        if discovered is not None:
            candidates, metadata_status = discovered
            enriched = candidates[:limit]
            if metadata_status == "unavailable":
                fallback = await provider_call(providers.heigit.search(query, limit=10, venues_only=True, near=near))
                _seed_addendum(providers, fallback)
                tags, fb_status = await providers.osm.tags_for(fallback)
                enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=fb_status) for item in fallback]
                enriched = [item for item in enriched if (not search_area or same_region(item, search_area)) and is_visit_worthy(item) and matches_category_preference(categories_for(query), item.categories)][:limit]
            elif enriched:
                tags, tag_status = await providers.osm.tags_for(enriched)
                enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=tag_status) for item in enriched]
        else:
            candidates = await provider_call(providers.heigit.search(query, limit=limit, venues_only=True, near=near))
            _seed_addendum(providers, candidates)
            tags, metadata_status = await providers.osm.tags_for(candidates)
            enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=metadata_status) for item in candidates]
            if search_area:
                enriched = [item for item in enriched if same_region(item, search_area)]
        if search_area and area_scale(search_area) == 'local':
            anchor = await resolve_local_area(providers.osm, providers.heigit, search_area)
            enriched = [p for p in enriched if anchor is not None and within_scope(p, search_area, anchor)]
        remember_candidates(enriched)
        workspace_query = bool(
            {"cafe", "library"} & set(categories_for(query))
            or any(
                token in query.casefold()
                for token in (
                    "priz", "wifi", "wi-fi", "internet", "bilgisayar",
                    "laptop", "çalış", "calis", "cowork",
                )
            )
        )
        notices = [
            "Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı; saat, ücret ve erişilebilirlik ayrıntıları ayrıca kontrol edilmelidir."
            if workspace_query
            else "Saat, ücret ve erişilebilirlik ayrıntıları ayrıca kontrol edilmelidir."
        ]
        if metadata_status == "unavailable":
            notices.append("Bölge/kategori keşif servisine ulaşılamadı; yalnızca bölgesi ve türü doğrulanabilen yedek arama sonuçları gösteriliyor.")
        source = 'heigit-poi' if enriched and enriched[0].source.provider == 'heigit-poi' else 'overpass' if discovered is not None and metadata_status == 'available' else 'pelias'
        if source == 'heigit-poi':
            notices.append("Overpass kullanılamadığı için aynı HeiGIT sağlayıcısının POI yedeği ve ilçe doğrulaması kullanıldı.")
        return PlaceMatches(candidates=enriched, osm_metadata_status=metadata_status, notices=notices, discovery_source=source)

    @server.tool()
    async def geocode_location(query: Query, ctx: Context, limit: Limit = 3) -> PlaceMatches:
        """İstanbul çevresindeki bir açık adresi veya mekân adını koordinat adaylarına çevirir."""
        providers: ProviderContext = ctx.request_context.lifespan_context
        candidates = await provider_call(providers.heigit.search(query, limit=limit))
        remember_candidates(candidates)
        return PlaceMatches(candidates=candidates)

    @server.tool()
    async def get_place_details(
        place_id: PlaceId, lookup_query: Query, ctx: Context,
        candidate: PlaceCandidate | None = None, near: Coordinate | None = None,
    ) -> PlaceDetails:
        """Aday kimliğini koruyarak mekân ayrıntılarını getirir; candidate verilmezse lookup_query kullanılır."""
        providers: ProviderContext = ctx.request_context.lifespan_context
        if candidate is None:
            candidates = await provider_call(
                providers.heigit.search(lookup_query, limit=10, venues_only=True, near=near)
            )
            _seed_addendum(providers, candidates)
            candidate = next((item for item in candidates if item.place_id == place_id), None)
            if candidate is None:
                raise ToolError("place_not_found: Mekân bulunamadı. Aramayı güncelle ve mekân kimliğini yeniden seç.")
        elif candidate.place_id != place_id:
            raise ToolError("place_id_mismatch: Mekân kimliği adayla eşleşmiyor.")
        elif _identity(candidate) not in discovered_candidates.get(place_id, []):
            raise ToolError("candidate_mismatch: Mekân adayı keşfedilen sağlayıcı kaydıyla eşleşmiyor.")
        tags_by_id, metadata_status = await providers.osm.tags_for([candidate])
        osm_tags = tags_by_id.get(candidate.place_id)
        candidate = enriched_candidate(candidate, osm_tags, osm_metadata_status=metadata_status)
        try:
            return await asyncio.to_thread(
                place_details, candidate, catalog,
                osm_tags=osm_tags, osm_metadata_status=metadata_status,
            )
        except SQLAlchemyError:
            details = place_details(
                candidate, None, osm_tags=osm_tags, osm_metadata_status=metadata_status,
            )
            if details.opening_hours.status == "unknown":
                details.opening_hours.note = "Mekân kataloğuna erişilemedi. Çalışma saatleri bilinmiyor."
            if details.admission_fee.status == "unknown":
                details.admission_fee.note = "Mekân kataloğuna erişilemedi. Giriş ücreti bilinmiyor."
            return details

    @server.tool()
    async def get_route(
        coordinates: Annotated[list[Coordinate], Field(min_length=2, max_length=50)],
        profile: Profile,
        ctx: Context,
    ) -> Route:
        """Verilen sırada ORS rotası hesaplar. Metre, saniye ve GeoJSON LineString döndürür."""
        providers: ProviderContext = ctx.request_context.lifespan_context
        return await provider_call(providers.heigit.route(coordinates, profile))

    @server.tool()
    async def validate_itinerary(
        stops: Annotated[list[ItineraryStop], Field(min_length=1, max_length=50)],
        preferences: Preferences | None = None,
        route_profile: Profile | None = None,
        ending_travel_seconds: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None,
    ) -> ItineraryCheck:
        """Ziyaret saatlerini, rota uçlarını, süreyi, bütçeyi, kategori ve erişim tercihlerini kontrol eder."""
        return validate(stops, preferences or Preferences(), route_profile, ending_travel_seconds)

    @server.tool()
    async def find_alternatives(
        query: Query, excluded_place_id: PlaceId, ctx: Context,
        limit: Annotated[int, Field(ge=1, le=9)] = 3, near: Coordinate | None = None,
        search_area: Query | None = None,
        excluded_place_ids: Annotated[list[PlaceId], Field(max_length=50)] = [],
    ) -> AlternativeMatches:
        """Uygun olmayan durağı hariç tutup alternatif adaylar arar. Adayların koşulları ayrıca doğrulanmalıdır."""
        providers: ProviderContext = ctx.request_context.lifespan_context
        discovered = await discover(providers.osm, query, search_area, near, providers.heigit)
        if discovered is not None:
            enriched, metadata_status = discovered
            if metadata_status == "unavailable":
                fallback = await provider_call(providers.heigit.search(query, limit=10, venues_only=True, near=near))
                _seed_addendum(providers, fallback)
                tags, fb_status = await providers.osm.tags_for(fallback)
                enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=fb_status) for item in fallback]
                enriched = [item for item in enriched if (not search_area or same_region(item, search_area)) and is_visit_worthy(item) and matches_category_preference(categories_for(query), item.categories)]
        else:
            candidates = await provider_call(providers.heigit.search(query, limit=limit + 1, venues_only=True, near=near))
            _seed_addendum(providers, candidates)
            tags, metadata_status = await providers.osm.tags_for(candidates)
            enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=metadata_status) for item in candidates]
            if search_area:
                enriched = [item for item in enriched if same_region(item, search_area)]
        excluded = {excluded_place_id, *excluded_place_ids}
        enriched = [place for place in enriched if place.place_id not in excluded][:limit]
        if search_area and area_scale(search_area) == 'local':
            anchor = await resolve_local_area(providers.osm, providers.heigit, search_area)
            enriched = [p for p in enriched if anchor is not None and within_scope(p, search_area, anchor)]
        if discovered is not None and metadata_status != "unavailable" and enriched:
            tags, tag_status = await providers.osm.tags_for(enriched)
            enriched = [enriched_candidate(item, tags.get(item.place_id), osm_metadata_status=tag_status) for item in enriched]
        remember_candidates(enriched)
        return AlternativeMatches(candidates=enriched, osm_metadata_status=metadata_status, discovery_source='heigit-poi' if enriched and enriched[0].source.provider == 'heigit-poi' else 'overpass' if discovered is not None and metadata_status == 'available' else 'pelias')

    return server


def main() -> None:
    settings = MCPSettings()
    api_key = settings.ors_api_key
    try:
        catalog = create_engine(
            Settings().database_url,
            connect_args={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
            pool_timeout=3,
        )
    except ValidationError:
        catalog = None
    try:
        create_server(
            api_key.get_secret_value().strip() if api_key else None,
            catalog=catalog, overpass_url=settings.osm_overpass_url,
            nominatim_url=settings.osm_nominatim_url,
        ).run(transport="stdio")
    finally:
        if catalog is not None:
            catalog.dispose()


if __name__ == "__main__":
    main()
