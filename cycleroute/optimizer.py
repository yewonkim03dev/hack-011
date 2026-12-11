"""Smart reverse-logistics route optimisation.

A neighbourhood road network is built as a graph of intersections (``networkx``),
every smart bin is snapped to the nearest intersection, and bin-to-bin distances
come from real shortest paths over that network - not from straight-line
distance.  The baseline is the legacy fixed tour that visits every bin in id
order; the optimised tour services only the bins that actually need a truck
(fill level over the trigger, or a contamination alert) and orders them with an
exact Held-Karp dynamic programme (2-opt for larger sets).

Both tours are then costed with the same diesel model so the before/after
numbers are directly comparable.
"""

from __future__ import annotations

import itertools
import math

import networkx as nx

from .config import BINS, DEPOT, LOGISTICS


# ---------------------------------------------------------------------------
# road network
# ---------------------------------------------------------------------------
def _grid_node(r: int, c: int) -> str:
    return f"n{r}_{c}"


def build_road_graph(rows: int | None = None, cols: int | None = None,
                     block_km: float | None = None) -> nx.Graph:
    rows = rows or LOGISTICS["grid_rows"]
    cols = cols or LOGISTICS["grid_cols"]
    block = block_km or LOGISTICS["block_km"]
    g = nx.Graph()
    for r in range(rows):
        for c in range(cols):
            g.add_node(_grid_node(r, c), pos=(c * block, (rows - 1 - r) * block))
    for r in range(rows):
        for c in range(cols):
            if c + 1 < cols:
                g.add_edge(_grid_node(r, c), _grid_node(r, c + 1), km=block)
            if r + 1 < rows:
                g.add_edge(_grid_node(r, c), _grid_node(r + 1, c), km=block)
    # a diagonal arterial makes the network less toy-like and lets the optimiser
    # prefer a different street than the fixed tour does
    for (r1, c1), (r2, c2) in [((0, 2), (1, 3)), ((0, 3), (1, 4)), ((2, 4), (3, 5)),
                               ((3, 4), (4, 5)), ((4, 2), (5, 3)), ((5, 4), (6, 5))]:
        g.add_edge(_grid_node(r1, c1), _grid_node(r2, c2), km=block * math.sqrt(2))
    return g


def _node_pos(g: nx.Graph, node: str) -> list[float]:
    x, y = g.nodes[node]["pos"]
    return [round(x, 4), round(y, 4)]


# ---------------------------------------------------------------------------
# tours
# ---------------------------------------------------------------------------
def _path_km(g: nx.Graph, a: str, b: str) -> float:
    if a == b:
        return 0.0
    return nx.dijkstra_path_length(g, a, b, weight="km")


def _path_nodes(g: nx.Graph, a: str, b: str) -> list[str]:
    if a == b:
        return [a]
    return nx.dijkstra_path(g, a, b, weight="km")


def _tour_geometry(g: nx.Graph, stops: list[str], depot: str) -> dict:
    """Expand a stop order into the actual street polyline and its length."""
    polyline: list[list[float]] = [_node_pos(g, depot)]
    km = 0.0
    seq = [depot] + stops + [depot]
    for a, b in zip(seq, seq[1:]):
        km += _path_km(g, a, b)
        for n in _path_nodes(g, a, b)[1:]:
            polyline.append(_node_pos(g, n))
    return {"polyline": polyline, "km": round(km, 3)}


def _held_karp(matrix: list[list[float]]) -> list[int]:
    """Exact open TSP path over nodes 1..n starting and ending at node 0."""
    n = len(matrix)
    if n <= 2:
        return [0] + list(range(1, n)) + [0]
    m = n - 1  # nodes to visit
    inf = float("inf")
    dp = [[inf] * m for _ in range(1 << m)]
    parent = [[-1] * m for _ in range(1 << m)]
    for i in range(m):
        dp[1 << i][i] = matrix[0][i + 1]
    for mask in range(1 << m):
        row = dp[mask]
        for i in range(m):
            base = row[i]
            if base == inf:
                continue
            for j in range(m):
                if mask & (1 << j):
                    continue
                nm = mask | (1 << j)
                cand = base + matrix[i + 1][j + 1]
                if cand < dp[nm][j]:
                    dp[nm][j] = cand
                    parent[nm][j] = i
    full = (1 << m) - 1
    best, best_i = inf, -1
    for i in range(m):
        cand = dp[full][i] + matrix[i + 1][0]
        if cand < best:
            best, best_i = cand, i
    order = []
    mask, i = full, best_i
    while i != -1:
        order.append(i + 1)
        prev = parent[mask][i]
        mask ^= 1 << i
        i = prev
    return [0] + list(reversed(order)) + [0]


def _two_opt(order: list[int], matrix: list[list[float]], rounds: int = 40) -> list[int]:
    """Local search fallback for large stop sets (order is closed: starts/ends at 0)."""
    best = order[:]
    improved = True
    it = 0
    while improved and it < rounds:
        improved = False
        it += 1
        for i in range(1, len(best) - 2):
            for j in range(i + 1, len(best) - 1):
                a, b, c, d = best[i - 1], best[i], best[j], best[j + 1]
                if matrix[a][c] + matrix[b][d] < matrix[a][b] + matrix[c][d] - 1e-9:
                    best[i:j + 1] = reversed(best[i:j + 1])
                    improved = True
    return best


def _tsp_order(stops: list[str], depot: str, g: nx.Graph) -> list[str]:
    nodes = [depot] + stops
    matrix = [[_path_km(g, a, b) for b in nodes] for a in nodes]
    if len(stops) <= 13:
        idx = _held_karp(matrix)
    else:
        # nearest neighbour then 2-opt
        idx = [0]
        left = set(range(1, len(nodes)))
        while left:
            cur = idx[-1]
            nxt = min(left, key=lambda j: matrix[cur][j])
            idx.append(nxt)
            left.remove(nxt)
        idx.append(0)
        idx = _two_opt(idx, matrix)
    return [nodes[i] for i in idx[1:-1]]


# ---------------------------------------------------------------------------
# scenario + KPIs
# ---------------------------------------------------------------------------
class Scenario:
    """Mutable bin state so the dashboard can simulate sensor reads."""

    def __init__(self, bins: list[dict] | None = None, tick: int = 0):
        self.tick = tick
        self.bins = [dict(b) for b in (bins or BINS)]
        self.graph = build_road_graph()

    # -- state ------------------------------------------------------------
    def snapshot(self) -> list[dict]:
        out = []
        for b in self.bins:
            node = _grid_node(*b["grid"])
            x, y = self.graph.nodes[node]["pos"]
            out.append({
                **{k: b[k] for k in ("id", "name", "fill", "alert", "purity", "material")},
                "x": round(x, 4), "y": round(y, 4),
                "km_to_depot": round(_path_km(self.graph, _grid_node(*DEPOT["grid"]), node), 3),
            })
        return out

    def sensor_tick(self) -> int:
        """One simulated hour of campus life: fills grow, alerts appear and clear."""
        self.tick += 1
        for i, b in enumerate(self.bins):
            growth = 3 + ((self.tick * 7 + i * 13) % 11)  # deterministic pseudo-noise
            b["fill"] = int(min(100, b["fill"] + growth))
            if b["fill"] >= 97:
                b["alert"] = True
            elif b["fill"] < 70 and b["alert"] and (self.tick + i) % 3 == 0:
                b["alert"] = False
            b["purity"] = round(max(55.0, b["purity"] - 0.4 * (b["fill"] / 100.0)), 2)
        return self.tick

    # -- optimisation -----------------------------------------------------
    def optimise(self, fill_threshold: float | None = None,
                 km_per_l: float | None = None,
                 co2_per_l: float | None = None) -> dict:
        threshold = LOGISTICS["fill_trigger_pct"] if fill_threshold is None else float(fill_threshold)
        kml = km_per_l or LOGISTICS["truck_km_per_l"]
        co2l = co2_per_l or LOGISTICS["diesel_kg_co2e_per_l"]
        g = self.graph
        depot_node = _grid_node(*DEPOT["grid"])

        nodes = {b["id"]: _grid_node(*b["grid"]) for b in self.bins}
        capacity = {b["id"]: self._capacity(b) for b in self.bins}

        # baseline: legacy fixed tour, every bin, id order
        baseline_stops = [b["id"] for b in self.bins]
        baseline_geom = _tour_geometry(g, [nodes[i] for i in baseline_stops], depot_node)

        required = [b for b in self.bins
                    if b["fill"] >= threshold or b["alert"] or b["fill"] >= LOGISTICS["critical_fill_pct"]]
        if not required:  # never report an empty truck: take the fullest bin
            required = [max(self.bins, key=lambda b: b["fill"])]
        required_ids = [b["id"] for b in required]
        ordered = _tsp_order([nodes[i] for i in required_ids], depot_node, g)
        node_to_id = {nodes[i]: i for i in required_ids}
        opt_ids = [node_to_id[n] for n in ordered]
        opt_geom = _tour_geometry(g, ordered, depot_node)

        def kpi(geom, stop_ids, purity_rule):
            km = geom["km"]
            fuel = km / kml
            stops = len(stop_ids)
            drive_min = km / 18.0 * 60.0 + stops * 2.4
            kg = 0.0
            bale_kg = 0.0
            bale_purity = 0.0
            for sid in stop_ids:
                b = next(x for x in self.bins if x["id"] == sid)
                m = capacity[sid] * b["fill"] / 100.0
                kg += m
                if purity_rule(b):
                    bale_kg += m
                    bale_purity += m * b["purity"]
            purity = (bale_purity / bale_kg) if bale_kg else 0.0
            return {
                "stops": stops,
                "distance_km": round(km, 2),
                "drive_min": round(drive_min, 1),
                "fuel_l": round(fuel, 2),
                "co2_kg": round(fuel * co2l, 2),
                "collected_kg": round(kg, 1),
                "bale_kg": round(bale_kg, 1),
                "purity_pct": round(purity, 2),
            }

        base = kpi(baseline_geom, baseline_stops, lambda b: True)
        base["purity_pct"] = round(base["purity_pct"] * LOGISTICS["baseline_mixing_penalty"], 2)
        # contaminated (alert) bins are diverted to the contaminated stream in the
        # optimised plan, so they no longer dilute the recycling bale
        opt = kpi(opt_geom, opt_ids, lambda b: not b["alert"])

        saved_km = base["distance_km"] - opt["distance_km"]
        saved_fuel = base["fuel_l"] - opt["fuel_l"]
        result = {
            "tick": self.tick,
            "threshold": threshold,
            "baseline": {**base, "route": {"stops": baseline_stops, **baseline_geom}},
            "optimised": {**opt, "route": {"stops": opt_ids, **opt_geom}},
            "savings": {
                "distance_km": round(saved_km, 2),
                "distance_pct": round(100.0 * saved_km / base["distance_km"], 1) if base["distance_km"] else 0.0,
                "fuel_l": round(saved_fuel, 2),
                "co2_kg": round(saved_fuel * co2l, 2),
                "stops": base["stops"] - opt["stops"],
                "drive_min": round(base["drive_min"] - opt["drive_min"], 1),
                "purity_pts": round(opt["purity_pct"] - base["purity_pct"], 2),
                "weekly_km": round(saved_km * 3, 2),
                "weekly_co2_kg": round(saved_fuel * co2l * 3, 2),
            },
            "serviced": [b["id"] for b in required],
            "skipped": [b["id"] for b in self.bins if b["id"] not in required_ids],
            "bins": self.snapshot(),
            "depot": {"x": round(g.nodes[depot_node]["pos"][0], 4),
                      "y": round(g.nodes[depot_node]["pos"][1], 4)},
            "network": {
                "rows": LOGISTICS["grid_rows"], "cols": LOGISTICS["grid_cols"],
                "block_km": LOGISTICS["block_km"],
                "width_km": round((LOGISTICS["grid_cols"] - 1) * LOGISTICS["block_km"], 2),
                "height_km": round((LOGISTICS["grid_rows"] - 1) * LOGISTICS["block_km"], 2),
                "edges": [[g.nodes[a]["pos"], g.nodes[b]["pos"], d["km"]]
                          for a, b, d in g.edges(data=True)],
            },
            "params": {"km_per_l": kml, "co2_kg_per_l": co2l,
                       "critical_fill_pct": LOGISTICS["critical_fill_pct"]},
        }
        return result

    @staticmethod
    def _capacity(b: dict) -> float:
        return {"PET": 85.0, "HDPE": 90.0, "ALUMINUM_CAN": 70.0,
                "PAPER_CARTON": 75.0, "MIXED": 95.0}.get(b["material"], 80.0)


if __name__ == "__main__":  # pragma: no cover - manual run
    import json
    sc = Scenario()
    print(json.dumps(sc.optimise()["savings"], indent=2))
