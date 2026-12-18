# Deploying FogWatch NH-44 to AWS (ap-south-1)

The live stack is **`fogwatch-nh44`**, deployed with `infra/template.yaml` by `infra/deploy.py`
(plain CloudFormation, AWS CLI v2, no SAM needed). The frontend is served from a private S3 bucket
through the `FrontendProxy` Lambda on the same API URL, so there is no CORS setup and no Amplify step.

Run everything from the repo root with the project venv active (`source .venv/bin/activate`).

## 1. Sign in (an IAM user or Identity Center login, not root)

```bash
aws login                      # or: aws configure sso
aws configure set region ap-south-1
aws sts get-caller-identity    # must print the account id, and an Arn that does not end in :root
```

## 2. Check, then deploy or update

```bash
git pull origin main
.venv/bin/pytest backend -q                      # expect: all passed, 2 skipped
python infra/deploy.py --validate-only           # change set preview, deploys nothing
python infra/deploy.py --sync-frontend           # update stack + rebuild and upload the SPA
```

Running it again on an existing stack updates it in place: same tables, same API URL, new Lambda code.
Add `--alert-email you@example.com` once to subscribe an inbox to fog alerts, then click
**Confirm subscription** in the AWS email.

## 3. Smoke-test the live stack

```bash
export API_BASE_URL=$(aws cloudformation describe-stacks --stack-name fogwatch-nh44 --region ap-south-1 \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)
curl -s -X POST $API_BASE_URL/api/v1/scenarios/reset
.venv/bin/pytest backend/tests/integration/test_aws_live_smoke.py -v
```

Open `$API_BASE_URL` in a browser for the dashboard.

## Tear down after judging

```bash
aws cloudformation delete-stack --stack-name fogwatch-nh44 --region ap-south-1
```

Tables and buckets use `DeletionPolicy: Retain`, so delete them by hand afterwards in the DynamoDB and
S3 consoles (empty the buckets first).

## Alternative: SAM template

`backend/template.yaml` is the SAM version from the original blueprint (also supports Kinesis and Amplify
hosting). `backend/samconfig.toml` deploys it as a **separate** stack, `fogwatch-nh44-sam`. Never deploy
it under the name `fogwatch-nh44`, which would overwrite the live stack.

## Notes

- Idle cost is ~zero (on-demand DynamoDB, Lambda, SQS). The decay sweeper runs every minute (~43k
  invocations/month, inside the Lambda free tier).
- The SQS queue is FIFO with one message group, so the aggregator never runs concurrently and cell state
  can't be overwritten by a parallel batch. Scenario results appear a few seconds after the button press;
  the dashboard polls every 3 s.
- Metrics are written as CloudWatch Embedded Metric Format log lines (namespace `FogWatch/NH44`), so the
  Lambdas need no `cloudwatch:PutMetricData` permission.
