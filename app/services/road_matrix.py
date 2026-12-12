"""Async OSRM road matrices, directed Redis pair cache, and deterministic fallback."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass

import httpx
import numpy as np
import redis.asyncio as redis

from backend.config import settings

Coordinate = tuple[float, float]  # latitude, longitude


@dataclass
class RoadMatrix:
    durations: list[list[int]]  # seconds
    distances: list[list[int]]  # meters
    routing_mode: str


class RoadMatrixClient:
    def __init__(
        self,
        base_url=None,
        google_api_key=None,
        redis_client=None,
        http_client=None,
        chunk_size=100,
        cache_ttl=3600,
        timeout=25,
        failure_threshold=3,
        breaker_seconds=30,
    ):
        self.base_url = (base_url or settings.osrm_base_url).rstrip("/")
        self.google_api_key = (
            settings.google_maps_api_key if google_api_key is None else google_api_key
        )
        self.redis = redis_client
        self.http = http_client
        self.chunk_size = max(2, min(100, int(chunk_size)))
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self.failure_threshold = failure_threshold
        self.breaker_seconds = breaker_seconds
        self.failures = 0
        self.open_until = 0.0
        self.own_http = http_client is None
        self.own_redis = redis_client is None

    async def _ensure_clients(self):
        if self.http is None:
            self.http = httpx.AsyncClient(timeout=self.timeout)
        if self.redis is None:
            self.redis = redis.from_url(
                settings.redis_url, decode_responses=True, socket_connect_timeout=1
            )

    async def aclose(self):
        if self.own_http and self.http is not None:
            await self.http.aclose()
            self.http = None
        if self.own_redis and self.redis is not None:
            await self.redis.aclose()
            self.redis = None

    @staticmethod
    def coordinate_key(point: Coordinate) -> str:
        return f"{point[0]:.5f},{point[1]:.5f}"

    def pair_key(self, origin: Coordinate, destination: Coordinate) -> str:
        return f"road:pair:v1:{self.coordinate_key(origin)}>{self.coordinate_key(destination)}"

    @staticmethod
    def fallback_pair(origin: Coordinate, destination: Coordinate) -> tuple[int, int]:
        if origin == destination:
            return 0, 0
        lat1, lng1 = np.radians(origin)
        lat2, lng2 = np.radians(destination)
        dlat, dlng = lat2 - lat1, lng2 - lng1
        a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlng / 2) ** 2
        km = float(6371 * 2 * np.arcsin(np.sqrt(a))) * 1.35
        return round(km / 22 * 3600), round(km * 1000)

    async def _cache_get(self, keys):
        try:
            await self._ensure_clients()
            values = await self.redis.mget(keys)
            return [json.loads(v) if v else None for v in values]
        except Exception:
            return [None] * len(keys)

    async def _cache_set(self, items):
        if not items:
            return
        try:
            await self._ensure_clients()
            pipe = self.redis.pipeline()
            for key, value in items:
                pipe.set(key, json.dumps(value), ex=self.cache_ttl)
            await pipe.execute()
        except Exception:
            pass  # Redis outages are independent of OSRM availability.

    async def _table_tile(self, points, source_count):
        coords = ";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in points)
        response = await self.http.get(
            f"{self.base_url}/table/v1/driving/{coords}",
            params={
                "annotations": "duration,distance",
                "sources": ";".join(str(i) for i in range(source_count)),
                "destinations": ";".join(str(i) for i in range(source_count, len(points))),
            },
        )
        response.raise_for_status()
        data = response.json()
        if data.get("code") != "Ok":
            raise RuntimeError(f"OSRM table error: {data.get('code', 'unknown')}")
        return data["durations"], data["distances"]

    async def _fetch_osrm(self, coords, times, meters, missing):
        tile_size = max(1, self.chunk_size // 2)
        n = len(coords)
        cached = []
        for i0 in range(0, n, tile_size):
            src = [i for i in range(i0, min(n, i0 + tile_size)) if any(missing[i])]
            if not src:
                continue
            for j0 in range(0, n, tile_size):
                dst = [
                    j for j in range(j0, min(n, j0 + tile_size)) if any(missing[i][j] for i in src)
                ]
                if not dst:
                    continue
                ds, xs = await self._table_tile(
                    [coords[i] for i in src] + [coords[j] for j in dst], len(src)
                )
                for r, i in enumerate(src):
                    for c, j in enumerate(dst):
                        if missing[i][j]:
                            if ds[r][c] is None or xs[r][c] is None:
                                raise RuntimeError("OSRM returned an unreachable pair")
                            times[i][j], meters[i][j] = round(ds[r][c]), round(xs[r][c])
                            cached.append(
                                (
                                    self.pair_key(coords[i], coords[j]),
                                    [times[i][j], meters[i][j], "OSRM"],
                                )
                            )
        await self._cache_set(cached)

    async def _fetch_google(self, coords, times, meters, missing):
        if not self.google_api_key:
            raise RuntimeError("Google Maps API key is not configured")
        writes = []
        n = len(coords)
        for i0 in range(0, n, 10):
            src = [i for i in range(i0, min(n, i0 + 10)) if any(missing[i])]
            if not src:
                continue
            for j0 in range(0, n, 10):
                dst = [j for j in range(j0, min(n, j0 + 10)) if any(missing[i][j] for i in src)]
                if not dst:
                    continue
                response = await self.http.get(
                    "https://maps.googleapis.com/maps/api/distancematrix/json",
                    params={
                        "origins": "|".join(f"{coords[i][0]},{coords[i][1]}" for i in src),
                        "destinations": "|".join(f"{coords[j][0]},{coords[j][1]}" for j in dst),
                        "key": self.google_api_key,
                    },
                )
                response.raise_for_status()
                data = response.json()
                if data.get("status") != "OK":
                    raise RuntimeError("Google Maps Distance Matrix request failed")
                for r, i in enumerate(src):
                    for c, j in enumerate(dst):
                        element = data["rows"][r]["elements"][c]
                        if missing[i][j]:
                            if element.get("status") != "OK":
                                raise RuntimeError("Google Maps returned an unreachable pair")
                            times[i][j] = int(element["duration"]["value"])
                            meters[i][j] = int(element["distance"]["value"])
                            writes.append(
                                (
                                    self.pair_key(coords[i], coords[j]),
                                    [times[i][j], meters[i][j], "GOOGLE_MAPS"],
                                )
                            )
        await self._cache_set(writes)

    async def get_matrix(self, coordinates: Sequence[Coordinate]) -> RoadMatrix:
        coords = [(float(lat), float(lng)) for lat, lng in coordinates]
        n = len(coords)
        if n == 0:
            return RoadMatrix([], [], "OSRM")
        keys = [self.pair_key(coords[i], coords[j]) for i in range(n) for j in range(n)]
        cache = await self._cache_get(keys)
        times, meters = [[0] * n for _ in range(n)], [[0] * n for _ in range(n)]
        missing = [[False] * n for _ in range(n)]
        cache_modes = set()
        k = 0
        for i in range(n):
            for j in range(n):
                item = cache[k]
                if i != j and item is None:
                    missing[i][j] = True
                elif item is not None:
                    times[i][j], meters[i][j] = int(item[0]), int(item[1])
                    cache_modes.add(item[2] if len(item) > 2 else "OSRM")
                k += 1
        if not any(any(row) for row in missing):
            mode = (
                "FALLBACK_ESTIMATE"
                if "FALLBACK_ESTIMATE" in cache_modes
                else ("GOOGLE_MAPS" if "GOOGLE_MAPS" in cache_modes else "REDIS_CACHE")
            )
            return RoadMatrix(times, meters, mode)

        await self._ensure_clients()
        now = time.monotonic()
        if now >= self.open_until:
            try:
                await self._fetch_osrm(coords, times, meters, missing)
                self.failures, self.open_until = 0, 0.0
                mode = "FALLBACK_ESTIMATE" if "FALLBACK_ESTIMATE" in cache_modes else "OSRM"
                return RoadMatrix(times, meters, mode)
            except Exception:
                self.failures += 1
                if self.failures >= self.failure_threshold:
                    self.open_until = now + self.breaker_seconds

        if self.google_api_key:
            try:
                await self._fetch_google(coords, times, meters, missing)
                mode = "FALLBACK_ESTIMATE" if "FALLBACK_ESTIMATE" in cache_modes else "GOOGLE_MAPS"
                return RoadMatrix(times, meters, mode)
            except Exception:
                pass

        writes = []
        for i in range(n):
            for j in range(n):
                if missing[i][j]:
                    times[i][j], meters[i][j] = self.fallback_pair(coords[i], coords[j])
                    writes.append(
                        (
                            self.pair_key(coords[i], coords[j]),
                            [times[i][j], meters[i][j], "FALLBACK_ESTIMATE"],
                        )
                    )
        await self._cache_set(writes)
        return RoadMatrix(times, meters, "FALLBACK_ESTIMATE")

    async def get_route_geometry(self, coordinates: Sequence[Coordinate]) -> list[list[float]]:
        await self._ensure_clients()
        if len(coordinates) < 2:
            return [[float(lng), float(lat)] for lat, lng in coordinates]
        geometry = []
        start = 0
        while start < len(coordinates) - 1:
            segment = coordinates[start : start + self.chunk_size]
            path = ";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in segment)
            response = await self.http.get(
                f"{self.base_url}/route/v1/driving/{path}",
                params={"overview": "full", "geometries": "geojson", "steps": "false"},
            )
            response.raise_for_status()
            data = response.json()
            if data.get("code") != "Ok" or not data.get("routes"):
                raise RuntimeError(f"OSRM route error: {data.get('code', 'unknown')}")
            points = data["routes"][0]["geometry"]["coordinates"]
            geometry.extend(points if not geometry else points[1:])
            start += len(segment) - 1
        return geometry
