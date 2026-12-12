import asyncio
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.road_matrix import RoadMatrix, RoadMatrixClient


class FakePipeline:
    def __init__(self, parent):
        self.parent = parent
        self.pending = []

    def set(self, key, value, ex=None):
        self.pending.append((key, value, ex))

    async def execute(self):
        for key, value, ttl in self.pending:
            self.parent.values[key] = value
            self.parent.ttls[key] = ttl


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.ttls = {}

    async def mget(self, keys):
        return [self.values.get(key) for key in keys]

    def pipeline(self):
        return FakePipeline(self)


def test_osrm_matrix_preserves_asymmetric_durations_and_caches_pairs():
    calls = []

    async def handler(request):
        calls.append(request)
        query = parse_qs(urlparse(str(request.url)).query)
        assert query["annotations"] == ["duration,distance"]
        assert len(query["sources"][0].split(";")) == 2
        assert len(query["destinations"][0].split(";")) == 2
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "durations": [[111, 222], [333, 444]],
                "distances": [[1000, 2000], [3000, 4000]],
            },
        )

    async def scenario():
        redis = FakeRedis()
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = RoadMatrixClient(
            base_url="http://osrm.test", redis_client=redis, http_client=http, chunk_size=4
        )
        points = [(19.0, 73.0), (19.1, 73.1)]
        first = await client.get_matrix(points)
        assert first.routing_mode == "OSRM"
        assert first.durations == [[0, 222], [333, 0]]
        assert first.distances == [[0, 2000], [3000, 0]]
        assert all(ttl == 3600 for ttl in redis.ttls.values())

        cached_http = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(500, text="cache should prevent a request")
            )
        )
        cached = RoadMatrixClient(
            base_url="http://osrm.test", redis_client=redis, http_client=cached_http
        )
        second = await cached.get_matrix([(19.000001, 73.000001), (19.100001, 73.100001)])
        assert second.routing_mode == "REDIS_CACHE"
        assert second.durations[0][1] == 222 and second.durations[1][0] == 333
        assert len(calls) == 1
        await http.aclose()
        await cached_http.aclose()

    asyncio.run(scenario())


def test_osrm_matrix_chunks_coordinate_batches():
    calls = []

    async def handler(request):
        calls.append(request)
        query = parse_qs(urlparse(str(request.url)).query)
        source_count = len(query["sources"][0].split(";"))
        destination_count = len(query["destinations"][0].split(";"))
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "durations": [[100] * destination_count for _ in range(source_count)],
                "distances": [[1000] * destination_count for _ in range(source_count)],
            },
        )

    async def scenario():
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = RoadMatrixClient(
            base_url="http://osrm.test", redis_client=FakeRedis(), http_client=http, chunk_size=4
        )
        points = [(19 + i / 100, 73 + i / 100) for i in range(5)]
        result = await client.get_matrix(points)
        assert len(result.durations) == 5
        assert len(calls) > 1
        for request in calls:
            path = urlparse(str(request.url)).path
            coord_segment = path.split("/driving/", 1)[1]
            assert len(coord_segment.split(";")) <= 4
        await http.aclose()

    asyncio.run(scenario())


def test_unreachable_osrm_opens_breaker_and_returns_deterministic_fallback():
    calls = []

    async def handler(request):
        calls.append(request)
        return httpx.Response(503, text="unavailable")

    async def scenario():
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = RoadMatrixClient(
            base_url="http://osrm.test",
            redis_client=FakeRedis(),
            http_client=http,
            failure_threshold=1,
            breaker_seconds=30,
        )
        points_a = [(19.0, 73.0), (19.01, 73.01)]
        first = await client.get_matrix(points_a)
        expected = client.fallback_pair(*points_a)
        assert first.routing_mode == "FALLBACK_ESTIMATE"
        assert (first.durations[0][1], first.distances[0][1]) == expected
        assert client.open_until > 0

        # Distinct coordinates avoid the fallback cache and exercise the open breaker.
        second = await client.get_matrix([(19.2, 73.2), (19.21, 73.21)])
        assert second.routing_mode == "FALLBACK_ESTIMATE"
        assert len(calls) == 1
        await http.aclose()

    asyncio.run(scenario())


def test_route_geometry_reads_osrm_geojson_polyline():
    async def handler(request):
        assert "/route/v1/driving/" in request.url.path
        assert request.url.params["geometries"] == "geojson"
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {"geometry": {"coordinates": [[73.0, 19.0], [73.005, 19.005], [73.01, 19.01]]}}
                ],
            },
        )

    async def scenario():
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = RoadMatrixClient(
            base_url="http://osrm.test", redis_client=FakeRedis(), http_client=http
        )
        geometry = await client.get_route_geometry([(19, 73), (19.01, 73.01)])
        assert geometry == [[73.0, 19.0], [73.005, 19.005], [73.01, 19.01]]
        await http.aclose()

    asyncio.run(scenario())


def test_empty_matrix_and_identical_coordinate_fallback():
    async def scenario():
        client = RoadMatrixClient(redis_client=FakeRedis())
        assert await client.get_matrix([]) == RoadMatrix([], [], "OSRM")
        point = (19.0, 73.0)
        assert client.fallback_pair(point, point) == (0, 0)

    asyncio.run(scenario())
