from __future__ import annotations

import argparse
import json
import statistics as st

from common import EVAL_DIR, load_jsonl


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--config", default="self_correct")
    ap.add_argument("--pricing", default=str(EVAL_DIR / "pricing.json"))
    ap.add_argument("--price-in", type=float, help="LLM USD per 1M input tokens")
    ap.add_argument("--price-out", type=float, help="LLM USD per 1M output tokens")
    ap.add_argument("--questions-per-day", default="10,50,200")
    ap.add_argument("--explain-tokens", type=int, default=350,
                    help="extra tokens per question for the explanation call if the run used --no-explain")
    a = ap.parse_args()

    p = json.loads(open(a.pricing).read())
    pin = a.price_in if a.price_in is not None else p["llm_input_per_mtok"]
    pout = a.price_out if a.price_out is not None else p["llm_output_per_mtok"]
    rs = [r for r in load_jsonl(a.runs) if r["config"] == a.config]
    if not rs:
        raise SystemExit(f"no rows for config {a.config}")
    tin = st.mean(r["input_tokens"] for r in rs)
    tout = st.mean(r["output_tokens"] for r in rs)
    if st.mean(r["explain_ms"] for r in rs) == 0:
        tin += a.explain_tokens * 0.8
        tout += a.explain_tokens * 0.2
    dur_s = st.mean(r["total_ms"] for r in rs) / 1000 + 0.05

    llm_q = (tin * pin + tout * pout) / 1e6
    lambda_q = p["lambda_per_million_requests"] / 1e6 + dur_s * p["lambda_memory_gb"] * p["lambda_per_gb_second"]
    api_q = p["http_api_per_million_requests"] / 1e6
    vpce_q = p["kb_transferred_per_question"] / 1e6 * p["vpc_endpoint_per_gb"]
    per_q = llm_q + lambda_q + api_q + vpce_q
    fixed = {
        "RDS instance": p["rds_instance_per_hour"] * p["hours_per_month"],
        "RDS storage": p["rds_storage_gb"] * p["rds_storage_per_gb_month"],
        "Bedrock VPC endpoint": p["vpc_endpoint_per_az_hour"] * p["vpc_endpoint_azs"] * p["hours_per_month"],
        "S3 + CloudWatch": p["s3_and_cloudwatch_per_month"],
    }
    fixed_total = sum(fixed.values())

    print(f"Config {a.config}: {len(rs)} measured questions, mean {tin:.0f} in / {tout:.0f} out tokens, {dur_s:.2f} s per request")
    if pin == 0 and pout == 0:
        print("WARNING: LLM prices are 0 - pass --price-in/--price-out for your model")
    print(f"\nPer question: LLM ${llm_q:.5f} + Lambda ${lambda_q:.6f} + API ${api_q:.6f} + endpoint data ${vpce_q:.7f}"
          f" = ${per_q:.5f}")
    print("\nFixed per month:")
    for k, v in fixed.items():
        print(f"  {k:<22} ${v:8.2f}")
    print(f"  {'total':<22} ${fixed_total:8.2f}")
    print("\n| questions/day | variable $/month | fixed $/month | total $/month |\n|---|---|---|---|")
    for qpd in (int(x) for x in a.questions_per_day.split(",")):
        var = per_q * qpd * 30
        print(f"| {qpd} | {var:.2f} | {fixed_total:.2f} | **{var + fixed_total:.2f}** |")


if __name__ == "__main__":
    main()
