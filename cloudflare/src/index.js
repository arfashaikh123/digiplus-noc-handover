/**
 * DigiPlus NOC - Cloudflare Worker (read-only snapshot API).
 *
 * The heavy Python pipeline runs locally and periodically exports a snapshot
 * (see ../export_snapshot.py). This Worker serves that snapshot behind the
 * exact envelopes the FastAPI backend returns, so the React dashboard runs
 * unchanged on Cloudflare. Write operations (pipeline runs, uploads, change
 * requests) are intentionally rejected: re-export a fresh snapshot instead.
 */

const REF = "NOC-5900";
const FEED_START = Date.parse("2026-12-07T00:00:00Z");
const cache = new Map();

const iso = (idx) => new Date(FEED_START + idx * 300000).toISOString().replace(".000Z", "Z");
const ok = (data) => Response.json({ handover_ref: REF, status: "success", data });
const fail = (status, message) => Response.json({ handover_ref: REF, status: "error", message, data: null }, { status });

async function load(env, request, name) {
  if (cache.has(name)) return cache.get(name);
  const url = new URL(`/api-data/${name}`, request.url);
  const res = await env.ASSETS.fetch(new Request(url.toString()));
  if (!res.ok) throw new Error(`snapshot dataset missing: ${name}`);
  const json = await res.json();
  cache.set(name, json);
  return json;
}

function paginate(list, params) {
  const limit = params.has("limit") ? Number(params.get("limit")) : list.length;
  const offset = params.has("offset") ? Number(params.get("offset")) : 0;
  return { total: list.length, count: Math.min(limit, Math.max(0, list.length - offset)), items: list.slice(offset, offset + limit) };
}

function handleCells(cells, params) {
  let items = [...cells];
  const search = (params.get("search") || "").trim().toLowerCase();
  if (search) items = items.filter((c) => c.cell_id.toLowerCase().includes(search) || c.site_id.toLowerCase().includes(search));
  if (params.get("cluster")) items = items.filter((c) => c.cluster === params.get("cluster"));
  if (params.get("vendor")) items = items.filter((c) => c.vendor === params.get("vendor"));
  if (params.get("status")) {
    const want = params.get("status");
    items = items.filter((c) => (want === "decommissioned" ? c.decommissioned : !c.decommissioned));
  }
  const sort = params.get("sort") || "cell_id";
  const dir = params.get("order") === "asc" ? 1 : -1;
  items.sort((a, b) => {
    const av = a[sort];
    const bv = b[sort];
    if (av === null || av === undefined) return 1;
    if (bv === null || bv === undefined) return -1;
    const cmp = typeof av === "number" && typeof bv === "number" ? av - bv : String(av).localeCompare(String(bv));
    return cmp * dir;
  });
  return paginate(items, params);
}

function handleIncidents(data, params) {
  let items = [...data.items];
  if (params.get("classification")) items = items.filter((i) => i.classification === params.get("classification"));
  if (params.get("site_id")) items = items.filter((i) => i.site_id === params.get("site_id"));
  const search = (params.get("search") || "").trim().toLowerCase();
  if (search) {
    items = items.filter((i) =>
      [i.incident_id, i.site_id, i.explanation, i.maintenance_ticket || ""].join(" ").toLowerCase().includes(search),
    );
  }
  const page = paginate(items, params);
  return { summary: data.summary, total: page.total, count: page.count, items: page.items };
}

function handleTimeline(items, params) {
  let start = 0;
  let end = items.length;
  if (params.get("day") === "1") end = Math.min(end, 288);
  if (params.get("day") === "2") start = 288;
  if (params.has("start_index")) start = Number(params.get("start_index"));
  if (params.has("end_index")) end = Number(params.get("end_index"));
  const slice = items.slice(start, end);
  return { range: { start_index: start, end_index: Math.min(end, items.length), points: slice.length }, items: slice };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    const params = url.searchParams;

    if (!path.startsWith("/api/")) {
      return env.ASSETS.fetch(request);
    }

    if (request.method !== "GET") {
      return fail(405, "Cloud deployment is a read-only snapshot. Re-run the local pipeline and re-export (cloudflare/export_snapshot.py).");
    }

    try {
      const seg = path.split("/").filter(Boolean); // ['api', ...]
      const route = seg.slice(1).join("/");

      if (route === "health") return ok(await load(env, request, "health.json"));
      if (route === "summary") return ok(await load(env, request, "summary.json"));
      if (route === "answers") return ok(await load(env, request, "answers.json"));
      if (route === "quality") return ok(await load(env, request, "quality.json"));
      if (route === "sleeping-cells") return ok(await load(env, request, "sleeping-cells.json"));
      if (route === "vendors") return ok(await load(env, request, "vendors.json"));
      if (route === "clusters") return ok(await load(env, request, "clusters.json"));
      if (route === "maintenance") return ok(await load(env, request, "maintenance.json"));
      if (route === "change-request") return ok(await load(env, request, "change-request.json"));
      if (route === "pipeline/status") return ok(await load(env, request, "pipeline-status.json"));
      if (route === "pipeline/runs") return ok(await load(env, request, "pipeline-runs.json"));
      if (route === "pipeline/benchmark") return ok(await load(env, request, "pipeline-benchmark.json"));
      if (route === "traffic") return ok(await load(env, request, "traffic-vendor.json"));

      if (route === "prb") {
        const day = params.get("day") || "all";
        const name = day === "2" && params.get("limit") === "3" ? "prb-interval-day2-limit3.json" : `prb-interval-${day === "1" ? "day1" : day === "2" ? "day2" : "all"}.json`;
        return ok(await load(env, request, name));
      }

      if (route === "timeline") {
        const items = await load(env, request, "timeline.json");
        return ok(handleTimeline(items, params));
      }

      if (route === "cells") {
        const cells = await load(env, request, "cells.json");
        return ok(handleCells(cells.items, params));
      }

      if (route === "incidents") {
        const data = await load(env, request, "incidents.json");
        return ok(handleIncidents(data, params));
      }

      if (route.startsWith("incidents/")) {
        const id = decodeURIComponent(route.slice("incidents/".length));
        const data = await load(env, request, "incidents.json");
        const incident = data.items.find((i) => i.incident_id === id);
        if (!incident) return fail(404, `incident not found: ${id}`);
        return ok(incident);
      }

      if (route === "network-map") {
        const idx = Math.max(0, Math.min(575, Number(params.get("interval_index") || 288)));
        const map = await load(env, request, "network-map.json");
        const cells = await load(env, request, "cells.json");
        const byId = new Map(cells.items.map((c) => [c.cell_id, c]));
        const meta = await load(env, request, "series-meta.json");
        const codes = map.intervals[idx].codes;
        let cursor = 0;
        const clusters = map.skeleton.map((cluster) => ({
          cluster: cluster.cluster,
          cells: cluster.cells,
          sites: cluster.sites.map((site) => ({
            site_id: site.site_id,
            cells: site.cells.map((cellId) => {
              const code = Number(codes[cursor++]);
              const entry = byId.get(cellId) || {};
              const m = meta.statuses[String(code)] || { status: "unknown", explanation: "" };
              return {
                cell_id: cellId,
                site_id: site.site_id,
                vendor: entry.vendor ?? null,
                band_mhz: entry.band_mhz ?? null,
                cell_status: entry.status ?? null,
                status: m.status,
                status_code: code,
                status_explanation: m.explanation,
                traffic_gb: null,
                prb_norm: null,
              };
            }),
          })),
        }));
        return ok({ interval_index: idx, ts: iso(idx), counts: map.intervals[idx].counts, clusters, legend: map.legend });
      }

      if (route.startsWith("cells/")) {
        const rest = route.slice("cells/".length);
        const isSeries = rest.endsWith("/timeseries");
        const cellId = decodeURIComponent(isSeries ? rest.slice(0, -"/timeseries".length) : rest);
        const cells = await load(env, request, "cells.json");
        const entry = cells.items.find((c) => c.cell_id === cellId);
        if (!entry) return fail(404, `cell not found: ${cellId}`);

        if (isSeries) {
          const series = await load(env, request, `series/${cellId}.json`);
          const meta = await load(env, request, "series-meta.json");
          let start = 0;
          let end = series.p.length;
          if (params.get("day") === "1") end = Math.min(end, 288);
          if (params.get("day") === "2") start = 288;
          if (params.has("start_index")) start = Number(params.get("start_index"));
          if (params.has("end_index")) end = Number(params.get("end_index"));
          const points = series.p.slice(start, end).map((tuple, i) => {
            const idx = start + i;
            const [bytes, prb, code, avail] = tuple;
            const m = meta.statuses[String(code)] || { status: "unknown", explanation: "" };
            return {
              interval_index: idx,
              ts: iso(idx),
              traffic_bytes: bytes,
              traffic_gb: bytes === null ? null : Math.round((bytes / 1e9) * 1e6) / 1e6,
              avail_sec: avail,
              prb_norm: prb,
              present: code === 1 || code === 2,
              status: m.status,
              status_code: code,
              status_explanation: m.explanation,
            };
          });
          return ok({
            cell_id: cellId,
            cell: entry,
            range: { start_index: start, end_index: Math.min(end, series.p.length), points: points.length },
            total_traffic_gb: series.t,
            points,
          });
        }

        const incidents = await load(env, request, "incidents.json");
        const sleeping = await load(env, request, "sleeping-cells.json");
        const meta = await load(env, request, "series-meta.json");
        const series = await load(env, request, `series/${cellId}.json`);
        const counts = { available: 0, down: 0, unknown: 0, decommissioned: 0 };
        const nameByCode = { 0: "unknown", 1: "available", 2: "down", 3: "decommissioned" };
        for (const tuple of series.p) {
          const key = nameByCode[tuple[2]] || meta.statuses[String(tuple[2])]?.status || "unknown";
          if (key in counts) counts[key] += 1;
        }
        const candidate =
          [...(sleeping.high_confidence || []), ...(sleeping.investigation || [])].find((c) => c.cell_id === cellId) || null;
        return ok({
          cell: entry,
          totals: entry,
          incidents: incidents.items.filter((i) => i.affected_cell_ids.includes(cellId)),
          sleeping_candidate: candidate,
          status_counts: counts,
        });
      }

      return fail(404, `route not found: ${path}`);
    } catch (error) {
      return fail(500, `snapshot error: ${error.message}`);
    }
  },
};
