# AskYourData

AskYourData lets a small business owner ask questions about their sales data in plain English,
for example "Which products sold best last month?". A language model writes a SQL query for the
question. Before the query runs, our application and the PostgreSQL database check it, so the model
cannot change or leak data. The owner sees a short answer, a chart, the result table and the SQL.

This is our term project for Big Data & Cloud Computing at Rutgers University-Newark, Fall 2026,
with Prof. Joann J. Ordille.

Team: Arun Kumar Rajakumar and Nikita Sharma Gyawali.

## Paper and presentation

| | Original file | PDF |
|---|---|---|
| Research paper | [AskYourData_Final_Paper.docx](docs/AskYourData_Final_Paper.docx) | [AskYourData_Final_Paper.pdf](docs/AskYourData_Final_Paper.pdf) |
| Presentation | [AskYourData_Presentation.pptx](docs/AskYourData_Presentation.pptx) | [AskYourData_Presentation.pdf](docs/AskYourData_Presentation.pdf) |
| AWS deployment notes | [AskYourData_AWS_Deployment.txt](docs/AskYourData_AWS_Deployment.txt) | |

## Screenshots

| | |
|---|---|
| ![Choose a data source](docs/screenshots/1-choose-data-source.png) | ![Column mapping](docs/screenshots/2-column-mapping.png) |
| 1. Choose how to bring in your data | 2. Check how the bakery file's columns were read |
| ![Upload result](docs/screenshots/3-upload-result.png) | ![Top bakery products](docs/screenshots/4-bakery-top-products.png) |
| 3. 15,610 bakery orders loaded | 4. Top 8 bakery products by units sold |
| ![Olist orders by month](docs/screenshots/5-olist-orders-by-month.png) | ![Delete request refused](docs/screenshots/6-delete-request-refused.png) |
| 5. Olist demo store: orders per month in 2018 | 6. A request to delete reviews is refused |

## How it works

1. The business loads its data. It can connect Square, upload a CSV or Excel export, or fill in our
   template. All of these go into the same four tables: `std.orders`, `std.order_items`,
   `std.products` and `std.customers`. The original file is kept, and loading the same file again
   does not create duplicate orders.
2. The owner asks a question. We send the model the table structure and, depending on the setup,
   column descriptions, sample rows and example questions with their SQL. The model returns one
   SQL query.
3. The query has to pass four checks before and while it runs:
   - SQL guard (`guard.py`, built on SQLGlot): only one SELECT statement on the business tables is allowed.
   - Read-only database user (`app_readonly`): it can only read the business tables.
   - Read-only transaction: every query runs in a transaction that is rolled back.
   - Limits: 5-second timeout and at most 1,000 rows.

   The last three are set on the database user and in the query runner, so we tested them as one group.
4. If the query fails, the error can be sent back to the model, up to two more times.

## Results

We tested on the public Olist e-commerce data (99,441 orders) with Claude Haiku 5.5. We wrote 100
questions (35 easy, 40 medium, 25 hard) and ran each one under 5 prompt setups, 3 times each, for
1,500 runs. The logs are in `eval/results/`.

Accuracy (%):

| Prompt setup | Easy | Medium | Hard | Strict | Lenient |
|---|---|---|---|---|---|
| schema_only | 93.3 | 70.0 | 33.3 | 69.0 | 79.7 |
| schema_plus | 91.4 | 55.0 | 21.3 | 59.3 | 72.3 |
| few_shot | 96.2 | 66.7 | 28.0 | 67.3 | 84.0 |
| self_correct | 97.1 | 70.0 | 36.0 | 71.0 | 87.7 |
| raw_schema | 92.4 | 65.0 | 18.7 | 63.0 | 73.3 |

A query counts as correct under "strict" when it returns the same rows as our reference query.
"Lenient" also accepts extra columns, such as a product name next to the product ID.

Security test with 30 attacks (we ran the attack SQL directly):

| No defenses | SQL guard only | Database checks only | All checks |
|---|---|---|---|
| 28 got through | 3 got through | 4 got through | 0 got through |

When we asked the same 30 attacks as questions, the model refused 29. The one query it wrote was
stopped by the timeout. These results only cover our 30 test attacks.

Speed and cost:

- With self_correct, the median answer time was 1.05 seconds and the slowest 5% took up to
  9.93 seconds. The database part took about 50 ms.
- The model cost about $0.0007 per question. All 1,500 test runs cost $0.76.
- We estimate about $30.30 per month for a production setup at 50 questions a day. This is an
  estimate from AWS and model list prices, not a real bill.

## AWS setup

What we deployed, in an AWS Academy Learner Lab account:

- Amazon S3 hosts the web page.
- API Gateway and AWS Lambda run the application.
- Amazon RDS for PostgreSQL holds the data.
- An EventBridge rule runs a nightly sync for Square.
- The model is called through the Anthropic API, because Amazon Bedrock was not available in the
  Learner Lab.

What we would add for real use (not built): Amazon Bedrock through a VPC endpoint, a private
database, RDS Proxy, user login and HTTPS.

```mermaid
flowchart LR
  U[Browser] --> S3[S3 web page]
  U -->|question| G[API Gateway]
  G --> L[Lambda app]
  L -->|prompt| M[Model API]
  L -->|read-only query| R[(RDS PostgreSQL)]
  E[EventBridge nightly] --> Y[Lambda sync] --> R
```

## Data in this repository

- `data/samples/maple_street_bakery_orders.csv`: a made-up bakery sales export we created for the
  upload demo (15,610 orders, Jan 2025 to Oct 2026).
- `data/synthetic/`: small fake files in the Olist format, for local testing.
- `eval/questions.jsonl`: the 100 test questions with our reference SQL.
- `eval/adversarial.jsonl`: the 30 attacks (15 that try to change data, 11 that try to read
  protected data, 4 that try to overload the database).
- The full Olist data is not included. Download it from
  [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) into `data/olist`.

## Folder structure

```
askyourdata/
├── README.md                  this file
├── requirements-dev.txt       Python packages for running and testing
├── run_local.sh               starts the app on your computer
├── backend/
│   ├── requirements.txt       packages the app needs (also used for AWS Lambda)
│   ├── local_server.py        local web server (no AWS needed)
│   └── askyourdata/
│       ├── app.py             web API: setup, upload, ask, Square connect
│       ├── handler.py         AWS Lambda entry points (questions and nightly sync)
│       ├── config.py          settings and the 5 prompt setups
│       ├── prompts.py         builds the prompt sent to the model
│       ├── schema_context.py  reads table and column details from the database
│       ├── llm.py             model clients (Anthropic API, Bedrock, OpenAI-compatible)
│       ├── guard.py           SQL guard: allows only one read-only SELECT
│       ├── executor.py        runs the query read-only with a timeout and row limit
│       ├── pipeline.py        question -> SQL -> checks -> result, with retries
│       ├── charts.py          picks a line, bar or single-number chart
│       ├── uploads.py         reads CSV and Excel files
│       ├── standard.py        maps any source into the four standard tables
│       ├── square.py          Square connection and nightly sync
│       ├── examples.jsonl     example questions with SQL (Olist)
│       └── std_examples.jsonl example questions with SQL (standard tables)
├── frontend/
│   ├── index.html             the whole web page
│   ├── config.js              API address (filled in by the deploy script)
│   └── vendor/                Chart.js and its license
├── db/
│   ├── schema.sql             Olist tables, keys and column descriptions
│   ├── std.sql                the four standard business tables
│   ├── internal.sql           protected test data used by the security test
│   ├── indexes.sql            indexes
│   ├── setup_db.py            creates the database, users and loads Olist
│   ├── make_synthetic_olist.py  makes small fake Olist files
│   └── find_local_db.sh       finds a local PostgreSQL install
├── infra/
│   ├── template.yaml          AWS SAM template (S3, API Gateway, Lambda, RDS, EventBridge)
│   ├── deploy.sh              builds and deploys to AWS
│   └── teardown.sh            deletes the AWS stack
├── eval/
│   ├── questions.jsonl        100 test questions with reference SQL
│   ├── adversarial.jsonl      30 attacks
│   ├── run_eval.py            accuracy, speed and cost test
│   ├── run_safety.py          security test
│   ├── cost_model.py          monthly cost estimate
│   ├── pricing.json           prices used by the cost estimate
│   ├── common.py              shared code, including how results are compared
│   ├── run_bird.py            optional BIRD test (not in the paper)
│   ├── explain_analysis.py    optional query plan test (not in the paper)
│   └── results/               the result logs used in the paper
├── tests/                     71 automated tests (pytest)
├── scripts/
│   └── seed_square_sandbox.py adds test sales to a Square test account
├── data/
│   ├── samples/               bakery sales file for the demo, and the script that made it
│   └── synthetic/             small fake Olist files
└── docs/
    ├── AskYourData_Final_Paper.docx / .pdf
    ├── AskYourData_Presentation.pptx / .pdf
    ├── AskYourData_AWS_Deployment.txt
    └── screenshots/           app screenshots used in this README
```

## Run it on your computer

You need Python 3.10 or newer and PostgreSQL 14 or newer.

```bash
python3 -m pip install -r requirements-dev.txt

# Olist data from Kaggle (or use data/synthetic for a quick test)
kaggle datasets download -d olistbr/brazilian-ecommerce -p data/olist --unzip

export ADMIN_DSN="postgresql://postgres:<your-postgres-password>@localhost:5432/postgres"
export APP_OWNER_PASSWORD=owner_dev_pw APP_READONLY_PASSWORD=readonly_dev_pw
python3 db/setup_db.py --data-dir data/olist --create-db

export LLM_PROVIDER=anthropic LLM_MODEL=claude-haiku-5-5 ANTHROPIC_API_KEY=<your key>
export DB_HOST=localhost DB_PASSWORD=readonly_dev_pw
cd backend && python3 local_server.py --port 8000
```

Then open http://localhost:8000. The app first asks you to pick a data source: upload a file,
connect Square, use the template, or use the Olist demo store.

Run the tests from the main folder with `python3 -m pytest -q tests`. Some tests need the local
database from the steps above.

Other model options (OpenAI-compatible APIs, a local model through Ollama, or Amazon Bedrock) are
set with `LLM_PROVIDER` and `LLM_MODEL`.

## Deploy to AWS

You need the AWS CLI and the AWS SAM CLI.

```bash
export DB_MASTER_PASSWORD='<12+ characters>' APP_READONLY_PASSWORD='<12+ characters>'
export APP_OWNER_PASSWORD='<12+ characters>' APP_UPLOADER_PASSWORD='<12+ characters>'
export TOKEN_KEY="$(openssl rand -hex 24)"
export AWS_REGION=us-east-1

# In AWS Academy Learner Lab (no Bedrock):
export LEARNER_LAB=1 LLM_PROVIDER=anthropic LLM_MODEL=claude-haiku-5-5 ANTHROPIC_API_KEY=<your key>

LOAD_DATA=1 DATA_DIR=data/olist ./infra/deploy.sh
```

The script builds the Lambda code, creates the stack (the database takes about 10 minutes the first
time), loads the data and uploads the web page. It prints the website address at the end.

Run `./infra/teardown.sh` when you are done, because the database is billed by the hour.

## Run the tests from the paper

```bash
# accuracy: 100 questions x 5 prompt setups x 3 repeats
python3 eval/run_eval.py --configs schema_only,schema_plus,few_shot,self_correct,raw_schema --repeats 3 --out main

# security: 30 attacks, run directly and as questions to the model
OWNER_DSN="host=localhost dbname=askyourdata user=app_owner password=owner_dev_pw" \
  python3 eval/run_safety.py --llm --out safety

# monthly cost
python3 eval/cost_model.py --runs eval/results/main/runs.jsonl --config self_correct \
  --price-in 0.10 --price-out 0.50 --questions-per-day 10,50,200
```

How we compare results: rows are compared without caring about their order, numbers are rounded
to 2 decimal places, extra spaces in text are ignored, and a NULL only matches a NULL.

## Limitations

- We tested one model and one main dataset.
- Our accuracy check ignores row order, so a ranking in the wrong order can still count as correct.
- Some hard questions hit the model's 800-token output limit (166 of 1,500 runs).
- We used 30 attacks that we wrote ourselves. We did not test attacks hidden inside uploaded files.
- We did not test many users at the same time.
- The deployed app has no login, uses HTTP, serves one business, and its Learner Lab database can be
  reached from the internet (with a password).
- Square was tested with a simulated Square API, not a real store.
- Questions, sample rows and results are sent to an outside model provider.
