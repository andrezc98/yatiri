#!/usr/bin/env bash
# Turn the GPU Decider on/off and point the hooks at it (or back at the Lambda Decider).
# Usage: scripts/decider_gpu.sh up|down|status   (live AWS: run only with approval; profile fv-lab)
# KIT = checkout of strands-decider (deploy/sagemaker), v0.4.0-12-g6d85079.
set -euo pipefail
export AWS_PROFILE=fv-lab
KIT="${KIT:?set KIT to the strands-decider checkout}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ACCT="$(aws sts get-caller-identity --query Account --output text)"
NAME=strands-decider-2b-qwen3-5-v1-2610
SM_URL="https://runtime.sagemaker.us-east-2.amazonaws.com/endpoints/$NAME/invocations"
SM_ARN="arn:aws:sagemaker:us-east-2:$ACCT:endpoint/$NAME"
L_URL="${DECIDER_LAMBDA_URL:?set DECIDER_LAMBDA_URL to the CPU Decider function URL}"
L_ARN="${DECIDER_LAMBDA_ARN:?set DECIDER_LAMBDA_ARN to its :live alias ARN}"

compute() { (cd "$ROOT" && npx -y aws-cdk@2.1149.0 deploy YatiriCompute -e --require-approval never \
  -c decider_url="$1" -c decider_arn="$2" >/dev/null); }
ts() { date -u +%FT%TZ; }

case "${1:-status}" in
  up)
    echo "$(ts) deploy GPU endpoint"
    (cd "$KIT/deploy/sagemaker" && AWS_REGION=us-east-2 npx cdk deploy --require-approval never \
      -c fallback_instance_types=ml.g5.xlarge,ml.g6e.xlarge >/dev/null)
    echo "$(ts) switch hooks -> GPU"; compute "$SM_URL" "$SM_ARN"; echo "$(ts) up" ;;
  down)
    echo "$(ts) switch hooks -> Lambda"; compute "$L_URL" "$L_ARN"   # first, so the hooks never call a deleted endpoint
    echo "$(ts) destroy GPU endpoint"
    (cd "$KIT/deploy/sagemaker" && AWS_REGION=us-east-2 npx cdk destroy --force >/dev/null)
    echo "$(ts) down" ;;
  status)
    aws sagemaker list-endpoints --region us-east-2 --query 'Endpoints[].[EndpointName,EndpointStatus]' --output text ;;
esac
