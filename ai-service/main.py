from fastapi import Depends, FastAPI
from api.routes import pdf, query, tasks_gen, music
from api.security import require_service_token

app = FastAPI()

# Server-to-server only: no CORS, so browsers can't call this service.
# Every router needs the shared token; only the "/" health check is open.
protected = [Depends(require_service_token)]

app.include_router(pdf.router,       prefix="/api/pdf",   dependencies=protected)
app.include_router(query.router,     prefix="/api/query", dependencies=protected)
app.include_router(tasks_gen.router, prefix="/api/tasks", dependencies=protected)
app.include_router(music.router, dependencies=protected)  # /generate-music


@app.get("/")
async def read_root():
    return {"status": "Chronel AI service running 🚀"}
