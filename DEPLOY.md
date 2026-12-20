# Deploying FogWatch NH-44 to AWS (ap-south-1)

Everything below runs from the repo root with the project venv active (`source .venv/bin/activate`;
it provides `sam`, `pytest`, `ruff`). Budget: ~1.5 hours end to end.

## 1. Sign in to AWS

```bash
aws login                      # or: aws configure  (access key of an IAM user, not root)
aws configure set region ap-south-1
aws sts get-caller-identity    # must print your account id
```

Free account plan -> keep `IngestionTransport=SQS` (default). Kinesis needs the Paid plan.

## 2. Build and deploy the backend

```bash
cd backend
sam validate --lint
sam build
sam deploy --guided --parameter-overrides IngestionTransport=SQS AllowedOrigin='*' AlertEmail=you@example.com
```

Accept the defaults that `samconfig.toml` already holds (stack `fogwatch-nh44`, region `ap-south-1`),
answer **y** to "Allow SAM CLI IAM role creation" and to the "may not have authorization defined" prompts
(the demo API is public by design). Confirm the changeset.

Then open the "AWS Notification - Subscription Confirmation" email and click **Confirm subscription**.

## 3. Smoke-test the live stack

```bash
export API_BASE_URL=$(aws cloudformation describe-stacks --stack-name fogwatch-nh44 --region ap-south-1 \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)
echo $API_BASE_URL
pytest tests/integration/test_aws_live_smoke.py -v
```

## 4. Point the local frontend at AWS

```bash
cd ../frontend
echo "VITE_API_BASE_URL=$API_BASE_URL" > .env.local
echo "VITE_POLL_INTERVAL_MS=3000" >> .env.local
npm run dev
```

## 5. Host the frontend on Amplify

1. Push the repo to GitHub.
2. Amplify console (ap-south-1) -> Create new app -> GitHub -> pick the repo, branch `main`.
   Tick "My app is a monorepo", app root `frontend`. The root `amplify.yml` is picked up.
3. Environment variables: `VITE_API_BASE_URL` = the ApiBaseUrl from step 3 (no trailing slash),
   `VITE_POLL_INTERVAL_MS` = `3000`.
4. Hosting -> Rewrites and redirects -> Manage -> add:
   source `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json|webp)$)([^.]+$)/>`,
   target `/index.html`, type `200 (Rewrite)`.
5. Lock CORS to the Amplify URL:

```bash
cd backend
sam deploy --parameter-overrides IngestionTransport=SQS AllowedOrigin=https://main.<appid>.amplifyapp.com AlertEmail=you@example.com
```

## Tear down after judging

```bash
sam delete --stack-name fogwatch-nh44 --region ap-south-1
```

## Notes

- Idle cost is ~zero (on-demand DynamoDB, Lambda, SQS). The decay sweeper runs every minute (~43k
  invocations/month, inside the Lambda free tier).
- The SQS queue is FIFO with one message group and Kinesis uses one shard, so the aggregator never runs
  concurrently and cell state can't be overwritten by a parallel batch. Scenario results appear a few
  seconds after the button press; the dashboard polls every 3 s.
- Reset writes a `META#NH44 / RESET` watermark so in-flight queued telemetry from before Reset is dropped;
  GSI1 is eventually consistent, so cleared vehicle markers settle within ~1 s on AWS.
- Alternative pure-CloudFormation deploy (SQS FIFO + S3/CloudFront or HTTP API proxy):
  `python infra/deploy.py --validate-only` then `python infra/deploy.py --sync-frontend`.
