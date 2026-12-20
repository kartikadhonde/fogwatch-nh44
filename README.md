# FogWatch NH-44

Real-time winter fog corridor detection and upstream driver alerting for a 60 km stretch of NH-44
(Panipat North / Babarpur → Pipli Chowk / Kurukshetra).

Two modes, same handlers:

- **AWS** (`backend/template.yaml`, SAM): API Gateway HTTP API, six Python 3.12 Lambdas, SQS FIFO (Free plan)
  or Kinesis (Paid plan), three on-demand DynamoDB tables, DynamoDB Streams, SNS, EventBridge Scheduler,
  CloudWatch metrics; frontend on Amplify. See **[DEPLOY.md](DEPLOY.md)**.
- **Local** (`INGESTION_TRANSPORT=LOCAL`): a stdlib HTTP server runs the same handlers against an
  in-memory stand-in for the tables. No AWS account needed.

## Run locally

```bash
# backend (Python 3.12, stdlib only at runtime)
python3.12 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python backend/src/local_server.py          # http://127.0.0.1:3000
# Windows PowerShell: .venv\Scripts\python.exe backend\src\local_server.py

# frontend (Node >= 20.19)
cd frontend && npm install && npm run dev            # http://localhost:5173
```

## Checks

```bash
.venv/bin/pytest backend -q            # unit, local pipeline, moto (SQS + Kinesis) pipeline tests
.venv/bin/ruff check backend
.venv/bin/cfn-lint backend/template.yaml infra/template.yaml
cd frontend && npx tsc --noEmit && npx vitest --run && npm run build
```

## Deploy

Two deployment paths are supported (both templates are linted in CI):
- **SAM** (`backend/template.yaml`, SQS or Kinesis): see **[DEPLOY.md](DEPLOY.md)**.
- **Pure CloudFormation + S3/CloudFront** (`infra/template.yaml`, SQS FIFO): run `python infra/deploy.py --validate-only` and `python infra/deploy.py --sync-frontend`.

## How detection works

Each 1-km cell per carriageway (NB/SB) gets a score from four signals:
speed drop (0.35), bidirectional slowdown (0.30), crawl stability (0.17), spatial spread (0.18).
Toll plazas, one-lane incidents and stop-and-go jams are classified separately and never form fog corridors.
3+ contiguous cells ≥ 0.72 confirm a corridor; it holds while 2+ cells stay ≥ 0.55. Stale cells (no pings
for 90 s) decay ×0.60 per minute (elapsed-time aware). Alerts go only to moving vehicles 2–12 minutes upstream, once per
vehicle per corridor.

Scenarios: `NORMAL_FLOW`, `BASTARA_TOLL_NORMAL`, `SINGLE_LANE_CRASH`, `DEAD_STOP_JAM`, `DENSE_FOG_KARNAL`,
`FOG_EXPANSION`, `FOG_CLEARANCE`. Scenarios stack, so press **Reset** between demos for clean alert counts.
Note: `NORMAL_FLOW` injects 600 pings directly through the scenario controller (the public batch API `/api/v1/telemetry/batch` caps at 500 pings/request).

## Known calibration & demo-scope limits

- `CELL_COUNT = 60` covers `km 0–59.999` (`120` directional cells); the final `~721 m` approaching Pipli Chowk (`km 60.0–60.721`) returns `OUT_OF_CORRIDOR_RANGE` by contract.
- Bastara Toll Plaza approach anchor snaps to `km 13.02`, while the demo toll cell baseline is configured at `km 15` (`toll_cells: {"15": 20.0}`).
- Non-toll baseline speed is a static `90 km/h` (no time-of-day or urban-flyover baseline profiles yet), and the `150 m` snap tolerance can match parallel NH-44 service roads in live GPS feeds.
- Public demo endpoints (`POST /scenarios/run`, `/scenarios/reset`, `/telemetry/batch`) have API Gateway throttling (`25 req/s`, burst `50`) but no auth; add IAM/JWT/API-key auth before production use.

## AI tools used

- Claude Code (Anthropic, Claude Opus 5.5): code generation, tests and debugging.
