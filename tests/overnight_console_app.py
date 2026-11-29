"""Isolated UI shell for browser checks. Never imports/starts Aura runtime."""
from fastapi import FastAPI
from server.routes.console import router

app = FastAPI()
app.include_router(router)


@app.get("/api/ready")
def ready():
    return {"ready": False, "test_console_only": True}
