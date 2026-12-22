# canary: c0ffee00-0013-4000-8000-000000000013

from fastapi import FastAPI

app = FastAPI(title="python-service")

@app.get("/health")
def health():
    return {"status": "ok"}
