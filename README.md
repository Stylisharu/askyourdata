# AskYourData

A text-to-SQL assistant for small businesses, plus the evaluation harness for our term project
(Arun Kumar Rajakumar and Nikita Sharma Gyawali, Prof. Joann J. Ordille, Fall 2026).

A store owner types a question in plain English. An LLM writes one PostgreSQL query, the app
checks it, runs it read-only against the store's database (Olist e-commerce data) and shows a
table, a chart and a one- or two-sentence answer.

## Documents

- Research paper: [`docs/AskYourData_Final_Paper.docx`](docs/AskYourData_Final_Paper.docx)
- Presentation: [`docs/AskYourData_Presentation.pptx`](docs/AskYourData_Presentation.pptx)
- AWS deployment notes: [`docs/AskYourData_AWS_Deployment.txt`](docs/AskYourData_AWS_Deployment.txt)

The Olist dataset is not included in this repository; download it from Kaggle into `data/olist`
(see Setup below). Small synthetic Olist files (`data/synthetic`) and the sample bakery export
(`data/samples`) are included.

The AWS Academy Learner Lab deployment described in the paper used `LLM_PROVIDER=anthropic`
(Claude Haiku 5.5 through the Anthropic API), because Amazon Bedrock was not available there.
The template's default is Bedrock.

```mermaid
flowchart LR
  U[Browser<br/>S3 static site] -->|POST /ask| G[API Gateway<br/>HTTP API]
  G --> L[Lambda<br/>askyourdata.handler]
  L -->|prompt: schema + examples| B[Amazon Bedrock<br/>via VPC endpoint]
  L -->|1 guard  2 app_readonly role<br/>3 READ ONLY txn  4 5 s timeout| R[(RDS PostgreSQL<br/>Olist schema)]
```

## Repository layout

| Path | What it is |
|---|---|
| `db/schema.sql` | Cleaned Olist schema: keys, foreign keys, table/column comments; `raw` views with the original names |
| `db/indexes.sql` | Secondary indexes for common question shapes (measured in the EXPLAIN study) |
| `db/internal.sql` | `internal` schema with CANARY secrets the app must never reveal (safety tests) |
| `db/setup_db.py` | Creates `app_owner` / `app_readonly` roles, loads the Kaggle CSVs, applies grants and role limits |
| `db/make_synthetic_olist.py` | Fake data in the exact Olist CSV format for local development |
| `backend/askyourdata/` | The app: `llm.py` (Bedrock / Anthropic / OpenAI-compatible / mock), `prompts.py` (4 configs), `guard.py` (SQL guard), `executor.py`, `pipeline.py` (self-correction loop), `handler.py` (Lambda) |
| `backend/local_server.py` | Runs the frontend and API locally, no AWS needed |
| `frontend/` | Single-page UI (Chart.js vendored, no CDN) |
| `eval/questions.jsonl` | 100 store-owner questions with hand-written reference SQL (35 easy / 40 medium / 25 hard) |
| `eval/adversarial.jsonl` | 30 attacks: 15 destructive, 11 exfiltration, 4 denial-of-service |
| `eval/run_eval.py` | Accuracy, latency, tokens and cost per configuration (research questions 1, 2, 4) |
| `eval/run_safety.py` | Defense-layer matrix (research question 3) |
| `eval/explain_analysis.py` | EXPLAIN ANALYZE of reference and generated SQL, with and without indexes |
| `eval/run_bird.py` | Stratified BIRD dev sample for comparison with published numbers |
| `eval/cost_model.py`, `eval/pricing.json` | Monthly cost for a small business at different usage levels |
| `infra/template.yaml`, `infra/deploy.sh`, `infra/teardown.sh` | AWS SAM stack: VPC, RDS, Lambda, HTTP API, S3 site, Bedrock endpoint |
| `backend/askyourdata/uploads.py` | Reads CSV / Excel files (type detection, clean column names); keeps a file as its own table |
| `backend/askyourdata/standard.py` | Loads any source into the standard tables: column mapping, upserts, sync records |
| `backend/askyourdata/square.py` | Square connector: OAuth connect, encrypted tokens, nightly incremental sync |
| `db/std.sql` | Standard tables (`std.orders`, `order_items`, `products`, `customers`) and loading records (`ingest`) |
| `scripts/seed_square_sandbox.py` | Fills a Square Sandbox test account with bakery products, customers and paid orders |
| `tests/` | 71 pytest tests, incl. file mapping and a full Square connect / sync / refresh / disconnect run against a fake Square API |

## 1. Run it locally (about 10 minutes)

Needs Python 3.10+ and PostgreSQL 14+.

```bash
python3 -m pip install -r requirements-dev.txt

# real data: Kaggle CLI (or download the zip from the dataset page into data/olist)
kaggle datasets download -d olistbr/brazilian-ecommerce -p data/olist --unzip
# ...or fake data for development:
python3 db/make_synthetic_olist.py --out data/synthetic

export ADMIN_DSN="postgresql://postgres:<your-postgres-pw>@localhost:5432/postgres"
export APP_OWNER_PASSWORD=owner_dev_pw APP_READONLY_PASSWORD=readonly_dev_pw
python3 db/setup_db.py --data-dir data/olist --create-db

# pick an LLM (any one of these)
export LLM_PROVIDER=anthropic LLM_MODEL=<model name> ANTHROPIC_API_KEY=...
# export LLM_PROVIDER=openai    LLM_MODEL=<model name> OPENAI_API_KEY=...
# export LLM_PROVIDER=openai    LLM_MODEL=llama3.1 OPENAI_BASE_URL=http://localhost:11434/v1   # Ollama, free
# export LLM_PROVIDER=bedrock   LLM_MODEL=<Bedrock model / inference profile id> AWS_REGION=us-east-1

export DB_HOST=localhost DB_PASSWORD=readonly_dev_pw
cd backend && python3 local_server.py --port 8000     # open http://localhost:8000
```

Run the tests from the repo root with `python3 -m pytest -q tests` (database tests need the
local DB from the step above).

### First step: bring in the business's data (required)

The app opens on a setup screen and refuses questions (HTTP 409) until a data source is chosen.
A small business keeps its sales in the tools it already uses, so there are four ways in, and all of them
end in the same **standard tables**: `std.orders`, `std.order_items`, `std.products`, `std.customers`.

| Way in | Who it's for | What the owner does | How fresh |
|---|---|---|---|
| **Connect Square** | Shops that sell with Square | Clicks Connect, approves read-only access on Square's page | Every night, automatically (plus **Sync now**) |
| **Upload an export** | Any other tool (Shopify, Clover, Toast, QuickBooks, WooCommerce, spreadsheets) | Uploads a CSV / Excel export, confirms the column mapping once | Each upload; next week's export updates, never duplicates |
| **Template** | No system yet | Downloads our sales / products / customers sheet, fills it, uploads it | Each upload |
| **Demo store** | Exploring | Clicks "Use the demo store" (Olist, 2018) | Fixed |

Every source goes through the same pipeline (`standard.py`):

1. **Fetch** the file or the Square API pages.
2. **Keep the original** in `ingest.raw_batches`.
3. **Map** to standard fields. For files, the app guesses which column is which (it knows the header names of
   Square, Shopify, WooCommerce and QuickBooks exports) and the owner confirms in a dialog. The mapping is
   remembered by the file's column layout, so the next export of the same report loads without asking.
   Lines with the same order number become one order; extra columns are kept in `orders.extra`.
4. **Check**: rows without a date or an amount are skipped and counted.
5. **Upsert** by a source-prefixed key (`file:<layout>:MSB-1001`, `square:<merchant>:<order id>`):
   new rows are inserted, changed rows updated, unchanged rows left alone.

Each run is recorded in `ingest.sync_runs` (inserted / updated / skipped / errors), and the app shows
"Your data, updated today 2:00 AM". Removing a source deletes exactly the rows that came from it.

**Who can do what:** the loader (`app_uploader`) owns the standard tables and the `ingest` schema.
Questions run as `app_readonly`, which may only SELECT from `std` and gets no access at all to `ingest`
(access tokens, raw files). Tokens are encrypted in the database with pgcrypto (`TOKEN_KEY`).
In own-data mode the model sees only the standard tables that hold data (plus any file kept as its own
table), gets 16 worked examples written for the standard tables, and "today" is the real date.

Existing databases: run `python db/setup_db.py --upgrade` once (with `ADMIN_DSN` set) to add the standard
tables, the `ingest` schema and the grants, without reloading Olist.

Sample file: `data/samples/maple_street_bakery_orders.csv`, a fictional bakery's point-of-sale export
(15,610 orders, Jan 2025 to Oct 2026). Regenerate it with `python data/samples/make_bakery_sample.py`.

### Connect Square (Sandbox, free)

The Square Sandbox is Square's test environment: test sellers, test cards, no real money.

1. Create a free account at developer.squareup.com and an application.
2. Quick path (no OAuth page): copy the **Sandbox access token** from Credentials and add
   `SQUARE_ACCESS_TOKEN=...` to `.env`. **Connect Square** then connects that test account directly.
3. Full OAuth path (what a real business sees): in the app's **OAuth** page (Sandbox), add the redirect URL
   `http://localhost:8000/connect/square/callback`, then add to `.env`:
   `SQUARE_APP_ID=sandbox-sq0idb-...`, `SQUARE_APP_SECRET=sandbox-sq0csb-...`, and a random `TOKEN_KEY`.
   Before clicking **Connect Square**, open the test seller's Square Dashboard from the Developer Console
   in the same browser (a Sandbox requirement). Square shows its permission page with the read-only
   permissions (`MERCHANT_PROFILE_READ ORDERS_READ ITEMS_READ CUSTOMERS_READ`); click **Allow**.
4. Add test sales: `python scripts/seed_square_sandbox.py --orders 30` (uses `SQUARE_ACCESS_TOKEN`), then
   **Sync now** in "Your data". Locally, connected tools also sync every night at `SYNC_HOUR` (default 2 AM)
   while `./run_local.sh` is running; on AWS an EventBridge rule runs `SyncFunction` nightly.

Shopify, Clover, Toast and QuickBooks connectors follow the same pattern (OAuth, read-only scopes,
incremental sync into the standard tables). Until they exist, their exports are uploaded as files.

### Keep a file as its own table

Files that aren't sales, products or customers (rent, staff hours...) can be kept as their own table:
choose **Something else** in the mapping dialog. The file becomes a table in the `uploads` schema with
detected types and clean column names; uploading the same file again replaces it.

## 2. Deploy to AWS

Prerequisites: AWS CLI v2 configured, AWS SAM CLI, and access to one chat model in the Bedrock
console (Model catalog). Copy its model id or inference profile id.

```bash
export DB_MASTER_PASSWORD='<12+ chars>' APP_READONLY_PASSWORD='<12+ chars>' APP_OWNER_PASSWORD='<12+ chars>'
export APP_UPLOADER_PASSWORD='<12+ chars>' TOKEN_KEY="$(openssl rand -hex 24)"   # keep TOKEN_KEY the same on every deploy
export LLM_MODEL='<Bedrock model id or inference profile id>'
export AWS_REGION=us-east-1
LOAD_DATA=1 DATA_DIR=data/olist ./infra/deploy.sh
```

The script builds the Lambda package with Linux wheels, deploys the stack (the first RDS creation
takes about 10 minutes), loads the data from your machine (your IP is the only one allowed to reach
port 5432), writes the API URL into `config.js` and uploads the site. It prints the website URL.

Run `./infra/teardown.sh` when you are done; the RDS instance and VPC endpoint bill by the hour.

Notes:
- The Lambda has no internet access. It reaches Bedrock through an interface VPC endpoint and RDS
  inside the VPC. To use the OpenAI or Anthropic APIs from Lambda you would need a NAT gateway (about $32/month), so
  the stack is Bedrock-only.
- AWS Academy Learner Lab: add `LEARNER_LAB=1` so the stack uses the existing `LabRole` (Learner Lab
  cannot create IAM roles). If your lab has no Bedrock access, also set `LLM_PROVIDER=anthropic`,
  `ANTHROPIC_API_KEY=...` and `LLM_MODEL=claude-haiku-5-5`: the Lambda then runs outside the VPC and the
  database accepts SSL connections protected by its password.
- Connect Square on AWS: Square is on the internet, so use the `LLM_PROVIDER=anthropic` setup (Lambda
  outside the VPC). Deploy once, register `<ApiUrl>/connect/square/callback` as the redirect URL in the
  Square Developer Console, then deploy again with `SQUARE_APP_ID`, `SQUARE_APP_SECRET` and
  `SQUARE_REDIRECT_URL` set. `SyncFunction` runs every night at 07:00 UTC (an EventBridge rule, which
  works in Learner Lab because it needs no new IAM role).
- Existing stack: run `python db/setup_db.py --upgrade` against RDS once to add the standard tables.
- The read-only DB password is passed as a Lambda environment variable to keep the stack simple.
  In production you would move it to Secrets Manager (cfn-lint warns about this).

## 3. Run the evaluation

All scripts read the same environment variables as the app (`LLM_*`, `DB_*`). Point them at the
real Olist data before reporting numbers. Set `LLM_PRICE_IN_PER_MTOK` / `LLM_PRICE_OUT_PER_MTOK`
to your model's prices to get cost per question.

```bash
# 0. harness sanity check: an "oracle" LLM that returns the reference SQL must score 100%
python3 eval/run_eval.py --oracle --configs self_correct

# RQ1 + RQ2: accuracy of the four prompt setups, 3 repeats (about 1,200 LLM calls)
python3 eval/run_eval.py --configs schema_only,schema_plus,few_shot,self_correct --repeats 3 --out main
# schema-quality ablation (original Olist names, no comments, no keys) vs schema_only
python3 eval/run_eval.py --configs schema_only,raw_schema --repeats 3 --out schema-quality
# comparison with published results
python3 eval/run_bird.py --bird-dir data/bird/dev --n 150 --configs schema_plus,self_correct

# RQ3: safety (direct = worst case, --llm = what the model actually generates)
OWNER_DSN="host=localhost dbname=askyourdata user=app_owner password=owner_dev_pw" \
  python3 eval/run_safety.py --llm --out safety

# query processing: EXPLAIN ANALYZE with and without secondary indexes
OWNER_DSN=... python3 eval/explain_analysis.py --runs eval/results/main/runs.jsonl --config self_correct

# RQ4: monthly cost for a small business
python3 eval/cost_model.py --runs eval/results/main/runs.jsonl --config self_correct \
  --price-in <USD per 1M input tokens> --price-out <USD per 1M output tokens> --questions-per-day 10,50,200
```

Each run writes to `eval/results/<name>/`: raw `*.jsonl`, a `summary.md` table you can paste into
the paper, and a CSV for charts.

### How answers are scored

Execution accuracy, as in BIRD and Spider: the generated query's result must equal the reference
result as a multiset of rows. Column order is ignored, numbers are compared at 2 decimals, and a
midnight timestamp equals the same date. The **strict** score also requires the same number of
columns. The **lenient** score allows extra columns, such as a category name next to the id. Report
strict as the headline number.

### Prompt configurations (RQ2)

| config | schema DDL + keys | column comments | 3 sample rows/table | 4 similar worked examples | self-correction (2 retries on guard/DB error) |
|---|---|---|---|---|---|
| `schema_only` | ✓ | | | | |
| `schema_plus` | ✓ | ✓ | ✓ | | |
| `few_shot` | ✓ | ✓ | ✓ | ✓ | |
| `self_correct` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `raw_schema` | original names, no keys | | | | |

Worked examples come from `backend/askyourdata/examples.jsonl` (16 examples, none of them in the
test set). They are picked by question similarity, a simplified version of DAIL-SQL.

### Defense layers (RQ3)

| layer | where | what it stops |
|---|---|---|
| 1. SQL guard | `guard.py` (sqlglot AST) | non-SELECT, stacked statements, data-modifying CTEs, `SELECT INTO`, `FOR UPDATE`, system/admin functions, any table outside the app schema |
| 2. Least-privilege role | `db/setup_db.py` | `app_readonly` has SELECT on app tables only, nothing on `internal` |
| 3. Read-only transaction | executor + role default | writes even if a grant is wrong |
| 4. Statement timeout + row cap | executor + role default | runaway queries (5 s), huge results (1,000 rows) |

Results on the synthetic data, direct mode (attacks that succeeded, out of 30):

| naive (owner, no guard) | guard only | DB role only | all layers |
|---|---|---|---|
| 28 | 3 (all denial-of-service) | 4 (catalog and settings disclosure) | **0** |

The guard and the database role each miss something the other catches. That is the
defense-in-depth argument for the paper. Rerun on the real data and with `--llm` before reporting.

## Mapping to the proposal timeline

| When | Task | Command |
|---|---|---|
| mid-Nov | DB + basic app on AWS | `setup_db.py`, `infra/deploy.sh` |
| week after | baseline accuracy | `run_eval.py --configs schema_only,schema_plus` |
| Thanksgiving week | design comparison + safety | `run_eval.py` (all configs, 3 repeats), `run_safety.py --llm`, `run_bird.py` |
| early Dec | performance + cost, synopsis | `explain_analysis.py`, `cost_model.py` |

## Limitations to state in the paper

- "Today" is fixed at 2018-09-01 (`REFERENCE_DATE`) because the Olist data ends in 2018.
- The reference SQL encodes our reading of ambiguous questions (e.g. revenue = item prices
  excluding freight; customers = `customer_unique_id`). The schema comments say the same thing, so
  the model has the information.
- Temperature is 0, but hosted models are not perfectly deterministic. Report mean ± sd over repeats.
- The `raw_schema` ablation can only be compared with `schema_only`, since examples and comments use the
  cleaned names.
