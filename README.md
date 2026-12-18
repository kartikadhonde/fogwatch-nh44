# FogWatch NH-44

Real-time winter fog corridor detection and upstream driver alerting for a 60 km stretch of NH-44
(Panipat North / Babarpur → Pipli Chowk / Kurukshetra).

Two modes, same handlers:

- **AWS** (`infra/template.yaml`, deployed by `infra/deploy.py`): API Gateway HTTP API, seven Python 3.12
  arm64 Lambdas, SQS FIFO, three on-demand DynamoDB tables, DynamoDB Streams, SNS, EventBridge Scheduler,
  CloudWatch EMF metrics; the React app is served from private S3 by a proxy Lambda on the same URL.
  See **[DEPLOY.md](DEPLOY.md)**. `backend/template.yaml` is an alternative SAM version (adds Kinesis, Amplify).
- **Local** (`INGESTION_TRANSPORT=LOCAL`): a stdlib HTTP server runs the same handlers against an
  in-memory stand-in for the tables. No AWS account needed.

## Run locally

```bash
# backend (Python 3.12, stdlib only at runtime)
python3.12 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python backend/src/local_server.py          # http://127.0.0.1:3000

# frontend (Node >= 20.19)
cd frontend && npm install && npm run dev            # http://localhost:5173
```

## Checks

```bash
.venv/bin/pytest backend -q            # unit, local pipeline, moto (SQS + Kinesis) pipeline tests
.venv/bin/ruff check backend
cd frontend && npx tsc --noEmit && npx vitest --run && npm run build
```

## How detection works

Each 1-km cell per carriageway (NB/SB) gets a score from four signals:
speed drop (0.35), bidirectional slowdown (0.30), crawl stability (0.17), spatial spread (0.18).
Toll plazas, one-lane incidents and stop-and-go jams are classified separately and never form fog corridors.
3+ contiguous cells ≥ 0.72 confirm a corridor; it holds while 2+ cells stay ≥ 0.55. Stale cells (no pings
for 90 s) decay ×0.60 per minute. Alerts go only to moving vehicles 2–12 minutes upstream, once per
vehicle per corridor.

Scenarios: `NORMAL_FLOW`, `BASTARA_TOLL_NORMAL`, `SINGLE_LANE_CRASH`, `DEAD_STOP_JAM`, `DENSE_FOG_KARNAL`,
`FOG_EXPANSION`, `FOG_CLEARANCE`. Scenarios stack, so press **Reset** between demos for clean alert counts.

## AI tools used

- Claude Code (Anthropic, Claude Opus 5.5): code generation, tests and debugging.
- Google Antigravity: AWS CloudFormation template, deploy script and AWS adapters (`infra/`).
