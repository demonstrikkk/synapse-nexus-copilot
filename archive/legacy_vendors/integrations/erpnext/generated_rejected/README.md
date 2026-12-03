# Rejected Synapse custom-mode artifact

`erp_read_only_query_server.py` was produced by:

```powershell
synapse build --custom --new --local --provider groq --model openai/gpt-oss-120b `
  --llm-base-url https://api.groq.com/openai/v1 --llm-api-key $env:SYNAPSE_LLM_API_KEY `
  --server-name nexus-erpnext-custom --query "Read-only ERP investigation tools: ..."
```

Synapse reported success and wrote the file. It is **not used by the product** and
is kept only as evidence of what the custom track produced. It was rejected for
three concrete reasons:

1. It imports ten tools from `synapse_auto_server_2` and `synapse_auto_server_3`,
   duplicate servers the same build created. Those duplicates were removed, so
   the module is not importable.
2. It collapses every endpoint into one `erp_read_only_query(action, name)` tool,
   which is a worse contract than the eleven typed tools the auto track generated.
3. Its filtering reads `result.get("data")`, but the adapters return named
   envelopes such as `{"customers": [...]}`, so the filter never matches.

The auto track (`../synapse_auto_server.py`) is the server used in production.
See `docs/SYNAPSE_BUILD.md` for the verified build.
