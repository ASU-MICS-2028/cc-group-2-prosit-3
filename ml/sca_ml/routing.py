"""Which bins should the collection truck visit, and in what order?

This is a *vehicle routing problem*: choose stops and an order that keep the
most important bins from overflowing, within a shift, while driving as little
as possible. We use Google OR-Tools, a free solver used by logistics companies:

* each bin gets a **priority** (how soon it will overflow, and, before rain,
  whether it sits near a flood-prone drain),
* skipping a bin costs a **penalty** equal to its priority, so the solver
  drops only the least urgent bins when time runs out,
* travel time is road distance (straight line x 1.4) at 15 km/h in market
  traffic, plus 4 minutes to empty each bin.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

ROAD_FACTOR = 1.4
SPEED_M_PER_MIN = 15_000 / 60
SERVICE_MIN = 4


@dataclass
class Stop:
    sensor_id: str
    lat: float
    lng: float
    fill: float
    hours_to_full: float | None
    near_drain: bool = False
    reasons: list[str] = field(default_factory=list)
    priority: float = 0.0


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6_371_000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h)) * ROAD_FACTOR


def prioritise(stops: list[Stop], rain_expected: bool) -> list[Stop]:
    """Score each bin. Rain coming? Bins next to drains go first: their litter would block the drain."""
    for s in stops:
        hrs = 72.0 if s.hours_to_full is None else max(s.hours_to_full, 0.0)
        s.priority = 10.0 / (hrs + 0.5) + (3.0 if s.fill >= 90 else 0.0)
        if s.fill >= 99:
            s.reasons.append("overflowing now")
        elif s.hours_to_full is not None and s.hours_to_full <= 4:
            s.reasons.append(f"full in about {s.hours_to_full:.1f} h")
        if rain_expected and s.near_drain and s.fill >= 50:
            s.priority += 4.0
            s.reasons.append("next to a drain, rain expected")
    return sorted(stops, key=lambda s: -s.priority)


@dataclass
class Route:
    stops: list[Stop]
    dropped: list[Stop]
    km: float
    minutes: float
    eta_min: list[float]


def plan(depot: tuple[float, float], candidates: list[Stop], shift_minutes: int = 180, max_stops: int | None = None,
         time_limit_s: float = 1.0) -> Route:
    """Solve the route. Returns stops in driving order (and the ones left out)."""
    cands = [s for s in candidates if s.priority > 0.3]
    if max_stops is not None:
        cands = sorted(cands, key=lambda s: -s.priority)[:max_stops]
    if not cands:
        return Route([], [], 0.0, 0.0, [])
    points = [depot] + [(s.lat, s.lng) for s in cands]
    n = len(points)
    travel = [[0 if i == j else int(distance_m(points[i], points[j]) / SPEED_M_PER_MIN) + (SERVICE_MIN if j else 0)
               for j in range(n)] for i in range(n)]

    manager = pywrapcp.RoutingIndexManager(n, 1, 0)
    routing = pywrapcp.RoutingModel(manager)

    def cost(i: int, j: int) -> int:
        return travel[manager.IndexToNode(i)][manager.IndexToNode(j)]

    cb = routing.RegisterTransitCallback(cost)
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    routing.AddDimension(cb, 0, shift_minutes, True, "Time")
    for node in range(1, n):
        routing.AddDisjunction([manager.NodeToIndex(node)], int(cands[node - 1].priority * 100))

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(time_limit_s * 1000))
    sol = routing.SolveWithParameters(params)
    if sol is None:
        return Route([], cands, 0.0, 0.0, [])

    order, etas, idx, t = [], [], routing.Start(0), 0
    metres = 0.0
    prev_node = 0
    while not routing.IsEnd(idx):
        nxt = sol.Value(routing.NextVar(idx))
        node = manager.IndexToNode(nxt)
        if not routing.IsEnd(nxt):
            t += travel[prev_node][node]
            metres += distance_m(points[prev_node], points[node])
            order.append(cands[node - 1])
            etas.append(float(t))
            prev_node = node
        idx = nxt
    metres += distance_m(points[prev_node], points[0])  # back to the depot
    visited = {s.sensor_id for s in order}
    return Route(order, [s for s in cands if s.sensor_id not in visited], round(metres / 1000, 2),
                 float(t + travel[prev_node][0]), etas)
