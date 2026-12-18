"""Package and deploy FogWatch NH-44 backend (CloudFormation) and frontend (S3 + CloudFront).

Uses Python stdlib + AWS CLI v2 so it works seamlessly with `aws login`, SSO, and IAM profiles.

Usage:
    python infra/deploy.py --validate-only
    python infra/deploy.py
    python infra/deploy.py --sync-frontend
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "infra" / "template.yaml"
BACKEND_SRC = ROOT / "backend" / "src"
ANCHORS_PATH = ROOT / "contracts" / "nh44_anchors.json"
FRONTEND_DIR = ROOT / "frontend"


def _aws(args: list[str], region: str, check: bool = True) -> subprocess.CompletedProcess:
    aws_bin = shutil.which("aws") or "aws"
    cmd = [aws_bin, *args, "--region", region, "--output", "json"]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"aws {' '.join(args)} failed:\n{proc.stderr.strip() or proc.stdout.strip()}")
    return proc


def _aws_json(args: list[str], region: str) -> dict:
    proc = _aws(args, region)
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def build_lambda_zip(out_zip: Path) -> str:
    """Create a deterministic backend deployment zip and return its SHA-256 hex digest."""
    entries: list[tuple[Path, str]] = []
    for path in sorted(BACKEND_SRC.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc" or path.name == "local_server.py":
            continue
        entries.append((path, path.relative_to(BACKEND_SRC).as_posix()))
    if not (BACKEND_SRC / "core" / "nh44_anchors.json").exists():  # avoid a duplicate zip entry
        entries.append((ANCHORS_PATH, "core/nh44_anchors.json"))

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in entries:
            info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())

    return hashlib.sha256(out_zip.read_bytes()).hexdigest()


def ensure_artifacts_bucket(account_id: str, region: str) -> str:
    """Create and harden the deployment artifacts S3 bucket if it does not exist."""
    bucket = f"fogwatch-nh44-artifacts-{account_id}-{region}"
    head = _aws(["s3api", "head-bucket", "--bucket", bucket], region, check=False)
    if head.returncode != 0:
        args = ["s3api", "create-bucket", "--bucket", bucket]
        if region != "us-east-1":
            args += ["--create-bucket-configuration", f"LocationConstraint={region}"]
        _aws(args, region)
        _aws(["s3api", "wait", "bucket-exists", "--bucket", bucket], region)

    _aws([
        "s3api", "put-public-access-block", "--bucket", bucket,
        "--public-access-block-configuration",
        "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true",
    ], region)
    _aws([
        "s3api", "put-bucket-encryption", "--bucket", bucket,
        "--server-side-encryption-configuration",
        '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}',
    ], region)
    _aws([
        "s3api", "put-bucket-versioning", "--bucket", bucket,
        "--versioning-configuration", "Status=Enabled",
    ], region)
    policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "DenyInsecureTransport",
            "Effect": "Deny",
            "Principal": "*",
            "Action": "s3:*",
            "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
            "Condition": {"Bool": {"aws:SecureTransport": "false"}},
        }],
    }
    _aws(["s3api", "put-bucket-policy", "--bucket", bucket, "--policy", json.dumps(policy)], region)
    return bucket


def stack_status(stack_name: str, region: str) -> str | None:
    proc = _aws(["cloudformation", "describe-stacks", "--stack-name", stack_name], region, check=False)
    if proc.returncode != 0:
        if "does not exist" in proc.stderr:
            return None
        raise RuntimeError(proc.stderr.strip())
    stacks = json.loads(proc.stdout).get("Stacks", [])
    return stacks[0]["StackStatus"] if stacks else None


def wait_change_set(cs_arn: str, region: str) -> dict:
    while True:
        resp = _aws_json(["cloudformation", "describe-change-set", "--change-set-name", cs_arn], region)
        if resp["Status"] in ("CREATE_COMPLETE", "FAILED"):
            return resp
        time.sleep(2)


def get_outputs(stack_name: str, region: str) -> dict[str, str]:
    stacks = _aws_json(["cloudformation", "describe-stacks", "--stack-name", stack_name], region)["Stacks"]
    return {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}


def deploy_stack(
    stack_name: str,
    region: str,
    environment: str,
    allowed_origin: str,
    alert_email: str,
    validate_only: bool,
) -> dict[str, str]:
    account_id = _aws_json(["sts", "get-caller-identity"], region)["Account"]
    bucket = ensure_artifacts_bucket(account_id, region)

    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "backend.zip"
        digest = build_lambda_zip(zip_path)
        code_key = f"lambda/{digest[:12]}.zip"
        _aws(["s3", "cp", str(zip_path), f"s3://{bucket}/{code_key}", "--sse", "AES256"], region)
        print(f"Uploaded backend package s3://{bucket}/{code_key}")

    status = stack_status(stack_name, region)
    if status in ("REVIEW_IN_PROGRESS", "ROLLBACK_COMPLETE"):
        _aws(["cloudformation", "delete-stack", "--stack-name", stack_name], region)
        _aws(["cloudformation", "wait", "stack-delete-complete", "--stack-name", stack_name], region)
        status = None

    cs_type = "UPDATE" if status else "CREATE"
    cs_name = f"deploy-{int(time.time())}"
    params = [
        f"ParameterKey=Environment,ParameterValue={environment}",
        f"ParameterKey=ArtifactsBucket,ParameterValue={bucket}",
        f"ParameterKey=CodeKey,ParameterValue={code_key}",
        f"ParameterKey=AllowedOrigin,ParameterValue={allowed_origin}",
        f"ParameterKey=AlertEmail,ParameterValue={alert_email}",
    ]

    created = _aws_json([
        "cloudformation", "create-change-set",
        "--stack-name", stack_name,
        "--template-body", f"file://{TEMPLATE_PATH}",
        "--parameters", *params,
        "--capabilities", "CAPABILITY_IAM",
        "--change-set-name", cs_name,
        "--change-set-type", cs_type,
    ], region)
    cs_arn = created["Id"]
    cs = wait_change_set(cs_arn, region)

    events_resp = _aws_json(["cloudformation", "describe-events", "--change-set-name", cs_arn], region)
    val_events = [e for e in events_resp.get("OperationEvents", []) if e.get("EventType") == "VALIDATION_ERROR"]
    for ev in val_events:
        print(
            f"[{ev.get('ValidationFailureMode', '')}] {ev.get('ValidationName', '')} "
            f"{ev.get('LogicalResourceId', '')} {ev.get('ValidationPath', '')}: "
            f"{ev.get('ValidationStatusReason', '')}"
        )

    if any(ev.get("ValidationFailureMode") == "FAIL" for ev in val_events):
        _aws(["cloudformation", "delete-change-set", "--change-set-name", cs_arn], region, check=False)
        if cs_type == "CREATE":
            _aws(["cloudformation", "delete-stack", "--stack-name", stack_name], region, check=False)
        raise RuntimeError("CloudFormation pre-deployment validation failed")

    if cs["Status"] == "FAILED":
        reason = cs.get("StatusReason", "")
        _aws(["cloudformation", "delete-change-set", "--change-set-name", cs_arn], region, check=False)
        if "didn't contain changes" in reason or "No updates are to be performed" in reason:
            print("No CloudFormation infrastructure changes to apply.")
            return get_outputs(stack_name, region)
        if cs_type == "CREATE":
            _aws(["cloudformation", "delete-stack", "--stack-name", stack_name], region, check=False)
        raise RuntimeError(f"Change set failed: {reason}")

    print(f"Pre-deployment validation passed ({len(val_events)} warnings/notes). Change set ready: {cs_name}")
    if validate_only:
        _aws(["cloudformation", "delete-change-set", "--change-set-name", cs_arn], region)
        if cs_type == "CREATE":
            _aws(["cloudformation", "delete-stack", "--stack-name", stack_name], region)
            _aws(["cloudformation", "wait", "stack-delete-complete", "--stack-name", stack_name], region)
        return {}

    _aws(["cloudformation", "execute-change-set", "--change-set-name", cs_arn], region)
    waiter = "stack-update-complete" if cs_type == "UPDATE" else "stack-create-complete"
    print(f"Waiting for {waiter} on {stack_name}...")
    _aws(["cloudformation", "wait", waiter, "--stack-name", stack_name], region)
    return get_outputs(stack_name, region)


def build_and_sync_frontend(outputs: dict[str, str], region: str) -> None:
    api_url = outputs["ApiBaseUrl"]
    bucket = outputs["FrontendBucketName"]

    env = dict(os.environ, VITE_API_BASE_URL=api_url, VITE_POLL_INTERVAL_MS="3000")
    npm_bin = shutil.which("npm") or "npm"
    print(f"Building frontend with VITE_API_BASE_URL={api_url}...")
    subprocess.run([npm_bin, "run", "build"], cwd=str(FRONTEND_DIR), env=env, check=True)

    dist_dir = FRONTEND_DIR / "dist"
    for path in sorted(dist_dir.rglob("*")):
        if not path.is_file():
            continue
        key = path.relative_to(dist_dir).as_posix()
        ctype, _ = mimetypes.guess_type(path.name)
        if path.suffix == ".svg":
            ctype = "image/svg+xml"
        cache_ctrl = ("no-cache, no-store, must-revalidate" if key == "index.html"
                      else "public, max-age=31536000, immutable")
        _aws([
            "s3", "cp", str(path), f"s3://{bucket}/{key}",
            "--content-type", ctype or "application/octet-stream",
            "--cache-control", cache_ctrl,
            "--sse", "AES256",
        ], region)
    print(f"Synced frontend assets to s3://{bucket}/")

    dist_id = outputs.get("CloudFrontDistributionId", "")
    if dist_id:
        inv = _aws_json([
            "cloudfront", "create-invalidation",
            "--distribution-id", dist_id,
            "--paths", "/*",
        ], region)
        print(f"Created CloudFront invalidation {inv['Invalidation']['Id']} for {dist_id}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy FogWatch NH-44 to AWS")
    parser.add_argument("--stack-name", default="fogwatch-nh44")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--environment", default="dev", choices=["dev", "staging", "prod"])
    parser.add_argument("--allowed-origin", default="*")
    parser.add_argument("--alert-email", default="")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--sync-frontend", action="store_true")
    args = parser.parse_args()

    try:
        outputs = deploy_stack(
            stack_name=args.stack_name,
            region=args.region,
            environment=args.environment,
            allowed_origin=args.allowed_origin,
            alert_email=args.alert_email,
            validate_only=args.validate_only,
        )
        if outputs:
            print("Stack outputs:")
            print(json.dumps(outputs, indent=2))
            if args.sync_frontend:
                build_and_sync_frontend(outputs, args.region)
        return 0
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Deployment failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
