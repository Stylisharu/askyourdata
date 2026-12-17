#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

STACK="${STACK:-askyourdata}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
: "${DB_MASTER_PASSWORD:?set DB_MASTER_PASSWORD (12+ chars)}"
: "${APP_READONLY_PASSWORD:?set APP_READONLY_PASSWORD (12+ chars)}"
: "${APP_UPLOADER_PASSWORD:?set APP_UPLOADER_PASSWORD (12+ chars, used for file uploads)}"
: "${TOKEN_KEY:?set TOKEN_KEY (16+ random chars, e.g. openssl rand -hex 24; keep it the same on every deploy)}"
: "${LLM_MODEL:?set LLM_MODEL to a Bedrock model id / inference profile id, or an Anthropic model name}"
LLM_PROVIDER="${LLM_PROVIDER:-bedrock}"
if [[ "$LLM_PROVIDER" == "anthropic" ]]; then
  : "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY for LLM_PROVIDER=anthropic}"
fi
LAMBDA_ROLE_ARN="${LAMBDA_ROLE_ARN:-}"
if [[ "${LEARNER_LAB:-0}" == "1" && -z "$LAMBDA_ROLE_ARN" ]]; then
  ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
  LAMBDA_ROLE_ARN="arn:aws:iam::${ACCOUNT}:role/LabRole"
  echo "==> Learner Lab: using $LAMBDA_ROLE_ARN"
fi
[[ "${LEARNER_LAB:-0}" == "1" ]] && DB_STORAGE_TYPE="${DB_STORAGE_TYPE:-gp2}"
ADMIN_CIDR="${ADMIN_CIDR:-$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')/32}"

EXTRA_PARAMS=()
[[ -n "${DB_STORAGE_TYPE:-}" ]] && EXTRA_PARAMS+=("DBStorageType=$DB_STORAGE_TYPE")
[[ -n "${POSTGRES_VERSION:-}" ]] && EXTRA_PARAMS+=("PostgresVersion=$POSTGRES_VERSION")
[[ -n "$LAMBDA_ROLE_ARN" ]] && EXTRA_PARAMS+=("LambdaRoleArn=$LAMBDA_ROLE_ARN")
[[ -n "${ANTHROPIC_API_KEY:-}" ]] && EXTRA_PARAMS+=("AnthropicApiKey=$ANTHROPIC_API_KEY")
[[ -n "${SQUARE_APP_ID:-}" ]] && EXTRA_PARAMS+=("SquareAppId=$SQUARE_APP_ID" "SquareAppSecret=${SQUARE_APP_SECRET:?set SQUARE_APP_SECRET}" \
                                                "SquareEnv=${SQUARE_ENV:-sandbox}" "SquareRedirectUrl=${SQUARE_REDIRECT_URL:-}")

echo "==> Building Lambda package (manylinux wheels for python3.12)"
rm -rf build/lambda && mkdir -p build/lambda
python3 -m pip install -q -r backend/requirements.txt "typing_extensions>=4.6" --target build/lambda \
  --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all:
cp -r backend/askyourdata build/lambda/
find build/lambda -name '__pycache__' -prune -exec rm -rf {} +

echo "==> Deploying stack $STACK to $REGION (RDS creation takes ~10 minutes the first time)"
sam deploy --template-file infra/template.yaml --stack-name "$STACK" --region "$REGION" \
  --resolve-s3 --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides \
    DBMasterPassword="$DB_MASTER_PASSWORD" AppReadonlyPassword="$APP_READONLY_PASSWORD" \
    AppUploaderPassword="$APP_UPLOADER_PASSWORD" TokenKey="$TOKEN_KEY" \
    AdminCidr="$ADMIN_CIDR" LlmModelId="$LLM_MODEL" LlmProvider="$LLM_PROVIDER" \
    ${EXTRA_PARAMS[@]+"${EXTRA_PARAMS[@]}"} \
    LlmPriceInPerMTok="${LLM_PRICE_IN_PER_MTOK:-0}" LlmPriceOutPerMTok="${LLM_PRICE_OUT_PER_MTOK:-0}"

out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
API_URL="$(out ApiUrl)"; BUCKET="$(out WebsiteBucketName)"; SITE="$(out WebsiteUrl)"; DB_HOST="$(out DbEndpoint)"

if [[ "${LOAD_DATA:-0}" == "1" ]]; then
  echo "==> Loading data from ${DATA_DIR:-data/olist} into $DB_HOST"
  ADMIN_DSN="host=$DB_HOST port=5432 dbname=postgres user=postgres password=$DB_MASTER_PASSWORD sslmode=require" \
  DB_NAME=askyourdata APP_OWNER_PASSWORD="${APP_OWNER_PASSWORD:?set APP_OWNER_PASSWORD}" \
  APP_READONLY_PASSWORD="$APP_READONLY_PASSWORD" APP_UPLOADER_PASSWORD="$APP_UPLOADER_PASSWORD" \
    python3 db/setup_db.py --data-dir "${DATA_DIR:-data/olist}"
fi

echo "==> Publishing website"
rm -rf build/site && cp -r frontend build/site
printf 'window.ASKYOURDATA_API = "%s";\n' "$API_URL" > build/site/config.js
aws s3 sync build/site "s3://$BUCKET" --delete --region "$REGION" --cache-control "no-cache"

cat <<EOF

Done.
  Website : $SITE
  API     : $API_URL
  Database: $DB_HOST
Smoke test:
  curl -s -X POST "$API_URL/ask" -H 'content-type: application/json' -d '{"question":"How many orders are there?"}'
Square redirect URL to register in the Square Developer Console (then redeploy with SQUARE_REDIRECT_URL):
  $API_URL/connect/square/callback
EOF
