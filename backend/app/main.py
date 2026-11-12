from fastapi import FastAPI

app = FastAPI(title="Fridge Planner API")


@app.get("/health")
def health() -> dict[str, str]:
    """Process liveness only; dependency readiness will be added with DB/Worker."""
    return {"status": "ok"}
