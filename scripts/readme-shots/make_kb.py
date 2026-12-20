import json, sys, pathlib
kb = pathlib.Path(sys.argv[1]); notes = kb / "notes"; notes.mkdir(parents=True, exist_ok=True)
def q(s): return json.dumps(s, ensure_ascii=False)
def fm(d):
    out = ["---"]
    for k, v in d.items():
        out.append(f"{k}: {json.dumps(v, ensure_ascii=False) if not isinstance(v, (int, bool)) else json.dumps(v)}")
    out.append("---")
    return "\n".join(out)
N = [
 dict(slug="serving-open-weight-models-on-your-own-gpus", date="2026-12-18", kind="video", title="Serving Open-Weight Models on Your Own GPUs: What It Really Costs",
  source="https://www.youtube.com/watch?v=sample00001", channel="Inference Engineering", duration="38:12", secs=2292,
  topics=["models-and-open-source-migration","costs-and-invoices","skills-technical"],
  summary="A walkthrough of moving a support-chat workload from a hosted frontier model to a self-served open-weight model: throughput, GPU hours and the break-even point.",
  vendors=["NVIDIA","Hugging Face","Meta"], models=["Llama 3.3 70B","Qwen 2.5 32B","Claude"], tools=["vLLM","SGLang","Prometheus"], tags=["self-hosting","gpu-costs","quantization","batching"], baseline="extends",
  full=True),
 dict(slug="a-retailers-product-catalogue-agent", date="2026-12-18", kind="article", title="How a Retailer Rebuilt Product Catalogue Enrichment with an Agent",
  source="https://example.com/retail/catalogue-agent", topics=["automation","models-and-open-source-migration"],
  summary="An agent fills missing product attributes from supplier sheets and photos; humans review only low-confidence rows, cutting backlog by two thirds.",
  vendors=["Anthropic","Shopify"], models=["Claude","Llama 3.3 70B"], tools=["Airflow","dbt"], tags=["catalogue","human-in-the-loop","retail"], baseline="new"),
 dict(slug="predictable-ai-invoices-budgets-and-caps", date="2026-12-17", kind="article", title="Predictable AI Invoices: Budgets, Caps and Caching in Practice",
  source="https://example.com/finops/ai-invoices", topics=["costs-and-invoices"],
  summary="Prompt caching, per-team budgets and model routing turned a spiky monthly AI bill into one the finance team could forecast within 5%.",
  vendors=["Anthropic","OpenAI"], models=["Claude","Claude Haiku"], tools=["LiteLLM","Grafana"], tags=["finops","prompt-caching","model-routing"], baseline="extends"),
 dict(slug="teaching-store-managers-to-work-with-ai", date="2026-12-16", kind="video", title="Teaching Store Managers to Work with AI: A Six-Week Programme",
  source="https://www.youtube.com/watch?v=sample00002", channel="Future of Work Lab", duration="24:05", secs=1445, topics=["skills-business"],
  summary="A six-week programme for non-technical managers: weekly use cases, a prompt library and office hours beat a one-day workshop on adoption.",
  vendors=["Microsoft"], models=["Claude","Copilot"], tools=["Teams"], tags=["training","change-management","adoption"], baseline="new"),
 dict(slug="when-not-to-use-an-llm", date="2026-12-15", kind="article", title="When Not to Use an LLM: Rules, Search and Plain Code First",
  source="https://example.com/engineering/when-not-to-use-an-llm", topics=["automation","skills-technical"],
  summary="A checklist for routing work to rules, search or code before a model: most invoice-matching steps never needed one.",
  vendors=[], models=["Claude"], tools=["Postgres","Elasticsearch"], tags=["automation-first","architecture"], baseline="confirms"),
 dict(slug="evaluating-small-models-for-customer-service", date="2026-12-14", kind="video", title="Evaluating Small Models for Customer Service Before You Switch",
  source="https://www.youtube.com/watch?v=sample00003", channel="Applied LLMs", duration="31:47", secs=1907, topics=["models-and-open-source-migration","skills-technical"],
  summary="Build the eval set from real tickets first; a distilled 8B model matched the frontier model on 82% of intents at a tenth of the cost.",
  vendors=["Meta","Mistral"], models=["Llama 3.1 8B","Mistral Small","Claude"], tools=["promptfoo","Langfuse"], tags=["evals","distillation","customer-service"], baseline="extends"),
 dict(slug="gpu-capacity-planning-for-peak-season", date="2026-12-12", kind="article", title="GPU Capacity Planning for Peak Season",
  source="https://example.com/infra/peak-season-gpus", topics=["costs-and-invoices","skills-technical"],
  summary="Reserve the baseline, burst to hosted APIs at peak: a hybrid plan that avoids paying for idle GPUs eleven months a year.",
  vendors=["NVIDIA","AWS"], models=["Llama 3.3 70B"], tools=["Kubernetes","vLLM"], tags=["capacity","hybrid","peak-season"], baseline="new"),
 dict(slug="prompt-library-for-merchandising-teams", date="2026-12-10", kind="article", title="A Shared Prompt Library for Merchandising Teams",
  source="https://example.com/merch/prompt-library", topics=["skills-business","automation"],
  summary="Twenty reviewed prompts for range reviews, supplier emails and promo copy, owned by the team and versioned like any other document.",
  vendors=["Notion"], models=["Claude"], tools=["Notion"], tags=["prompt-library","merchandising"], baseline="confirms"),
]
for n in N:
    d = {"title": n["title"], "source": n["source"], "kind": n["kind"], "ingested": n["date"]}
    if n["kind"] == "video":
        d.update({"youtube_id": n["source"][-11:], "channel": n["channel"], "duration": n["duration"], "duration_seconds": n["secs"], "upload_date": "2026-11-28", "video_read": True})
    d["topics"] = n["topics"]; d["summary"] = n["summary"]
    for k in ("vendors","models","tools","tags"):
        if n[k]: d[k] = n[k]
    d["baseline"] = n["baseline"]
    body = [fm(d), "", f"# {n['title']}", "", "## Summary", "", n["summary"], ""]
    body += ["## Why it matters for our AI stack", "",
      "It puts real numbers on a decision we will face during the migration: which workloads stay on a frontier model and which move to models we run ourselves.", ""]
    body += ["## Against where we are today", "",
      "Today every assistant runs on one hosted frontier model, billed per token with no team budgets. This item shows a concrete next step beyond that.", ""]
    if n.get("full"):
        body += ["## Key points", "",
          "- A 70B open-weight model served with vLLM handled the support-chat load on four GPUs at peak.",
          "- Continuous batching, not raw GPU speed, decided the cost per conversation.",
          "- 4-bit quantisation cut memory in half with no measurable drop on their eval set.",
          "- Break-even against the hosted API came at roughly 40 million tokens a day.",
          "- The hosted frontier model stayed for the hardest 10% of conversations.", "",
          "## In detail", "",
          "### The workload", "", "Support chat for an online shop: short turns, a long system prompt, strong daily peaks around lunch and evening.", "",
          "### Serving stack", "", "vLLM with continuous batching behind a small router; Prometheus tracks tokens per second and queue time per request.", "",
          "### The cost model", "", "GPU hours, an engineer's on-call time and idle capacity outside the peaks, set against the hosted per-token price.", "",
          "## What we could try", "",
          "- Measure our own daily token volume per assistant before choosing anything.",
          "- Run one low-risk assistant on an open-weight model for a month, beside the hosted one.", "",
          "## Caveats", "", "- One company's traffic; the break-even moves with our prompt lengths.", "- Engineering time is estimated, not measured.", ""]
    else:
        body += ["## Key points", "", f"- {n['summary']}", "- The approach was rolled out in stages, with a measured pilot first.", ""]
    if n["kind"] == "video":
        body += ["## What the video shows", "", "Slides with throughput charts, a cost table and the serving architecture diagram.", ""]
    body += ["## Source details", "", f"- Source: {n['source']}", f"- Ingested: {n['date']}", ""]
    (notes / f"{n['date']}-{n['slug']}.md").write_text("\n".join(body))
(kb / "baseline.md").write_text("---\ntitle: \"Where we are today\"\nkind: \"baseline\"\ningested: \"2026-12-01\"\ntopics: [\"models-and-open-source-migration\", \"costs-and-invoices\", \"automation\", \"skills-technical\", \"skills-business\"]\n---\n\n# Where we are today\n\n## Summary\n\nA sample retailer: one hosted frontier model, three internal assistants, no team budgets, a few enthusiasts in each store.\n")
