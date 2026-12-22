---
name: tokencraft
description: Clean-room CLI/HTTP/MCP AI routing & sealed-quote gateway.
license: MIT
---

# tokencraft
- Boundary: External CLI/HTTP/MCP process invocation only; zero upstream code copied.
- CLI (`axum` + PostgreSQL 17): `cargo run -p tokencraft -- doctor`|`cargo run -p tokencraft -- dev`|`api-gateway catalog prepare-compute-binding`|`admin-cli migrate|initialize-demo|admissions`.
- HTTP & OAuth JSON-RPC MCP (`http://127.0.0.1:4000`, quote-before-submit): `GET /health`,`GET /openapi.json`,`POST /v1/quotes`,`POST /v1/chat/completions`,`POST /v1/responses`,`POST /v1/messages`,`POST /v1/images`,`POST /v1/videos`,`/v1/audio/*`,`POST /v1/3d`,`/v1/requests/*`,`/v1/usage`.
