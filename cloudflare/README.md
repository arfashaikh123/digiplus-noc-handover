# Cloudflare deployment (read-only snapshot)

The live dashboard runs on Cloudflare Workers + Static Assets:

**https://digiplus-noc-handover.shaikharfa2005.workers.dev**

## Architecture

```
Local machine (run.bat)                Cloudflare
─────────────────────                ─────────────────────────────
Python pipeline → FastAPI :8010  ──► export_snapshot.py ──► public/ ──► wrangler deploy
                                       (JSON datasets)      (Worker + Assets)
```

The Python pipeline cannot run on Workers, so the cloud deployment is a
**read-only snapshot**: the exporter copies the built dashboard and writes the
API datasets the Worker serves from `public/api-data/`.

- `src/index.js` — Worker implementing every GET route the dashboard calls
  (cells/incidents filtering & sorting, timeline/day slicing, per-cell
  timeseries reconstruction, interval network-map reconstruction), with the
  exact `{handover_ref: "NOC-5900", status: "success", data}` envelope.
- Write endpoints (pipeline run/upload, change-request POST) return `405`
  with instructions to re-export instead.
- Per-cell series are compacted to `[traffic_bytes, prb, status_code,
  avail_sec]` tuples; the 576-interval network map is one status-code string
  per interval (verified against the live local API during export).

## Redeploy

```powershell
# 1. Local API up (run.bat or uvicorn on :8010), frontend built
cd frontend; npm.cmd run build; cd ..

# 2. Export a fresh snapshot into cloudflare/public
.\.venv\Scripts\python.exe cloudflare\export_snapshot.py

# 3. Deploy
cd cloudflare
npm.cmd install        # first time only (wrangler)
npm.cmd exec wrangler login   # first time only
npm.cmd exec wrangler deploy
```

`cloudflare/public/` is generated output and is git-ignored; the committed
sources are `src/index.js`, `wrangler.toml`, `package.json` and
`export_snapshot.py`.
