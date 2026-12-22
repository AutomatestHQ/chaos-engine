---
name: artcraft-services
description: Local storyteller-web (:12345) OmniGen/OmniAPI backend.
license: MIT
---

# artcraft-services
- Run: `BIND_ADDRESS=0.0.0.0:12345 SQLX_OFFLINE=true cargo run -p storyteller-web` (`GET /_status`, MySQL + Redis + ES) & `VITE_USE_LOCAL_API=true npx nx dev artcraft-webapp` (`:4201`).
- REST (`Authorization: Bearer artcraft_api_<40-crockford-base32>`): `GET /v1/omni_gen/models/{image,video,audio,mesh,splat}`|`POST /v1/omni_gen/cost/{image,video,audio,mesh,splat}`|`POST /v1/omni_api/upload/{image,video,audio}`|`POST /v1/omni_api/generate/{image,video}`|`GET /v1/omni_api/job_status/job/{token}`|`GET /v1/omni_api/job_status/batch`.
