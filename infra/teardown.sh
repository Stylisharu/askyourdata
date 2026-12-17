#!/usr/bin/env bash
set -euo pipefail
STACK="${STACK:-askyourdata}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
BUCKET="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='WebsiteBucketName'].OutputValue" --output text 2>/dev/null || true)"
if [[ -n "$BUCKET" && "$BUCKET" != "None" ]]; then
  aws s3 rm "s3://$BUCKET" --recursive --region "$REGION"
fi
sam delete --stack-name "$STACK" --region "$REGION" --no-prompts
echo "Stack $STACK deleted."
