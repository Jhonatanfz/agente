import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from routes.agent import router as agent_router
from routes.chat import router as chat_router
from routes.health import router as health_router

load_dotenv()

NOMBRE_AGENTE = os.getenv("AGENT_NAME", "Asistente")

app = FastAPI(
    title=f"API — {NOMBRE_AGENTE}",
    description=f"""
## Copiloto de Agenda, Reuniones y Viajes: {NOMBRE_AGENTE}

API REST con arquitectura multi-agente construida con FastAPI, LangChain y Groq.

### Capacidades principales:
- **Pipeline Multi-Agente** (Calendario + Consejero con clima en tiempo real)
- **Búsqueda de vuelos** (precios reales vía SerpApi opcional o enlace directo a Google Flights)
- **Actividades y sitios turísticos** por destino (Wikivoyage + Wikipedia Geosearch, sin API key)
- **Conversión de zonas horarias** para reuniones internacionales
- **Cálculo exacto de fechas y plazos**
- **Conversión de divisas en tiempo real** y calculadora segura para presupuestos

### Endpoints disponibles:
- **POST /chat** — Conversar con el agente (memoria por sesión + trazabilidad)
- **POST /agent** — Ejecutar tareas específicas con contexto
- **GET /health** — Verificar estado del servicio
- **GET /health/detail** — Estado detallado, LLM y herramientas activas

### Documentación:
- Swagger UI: `/docs`
- ReDoc: `/redoc`
    """,
    version="1.1.0",
    contact={
        "name": "Seminario Agentes IA — Proyecto Final",
    },
    license_info={
        "name": "MIT",
    },
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount(
    "/static",
    StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")),
    name="static",
)

app.include_router(health_router, tags=["Monitoreo"])
app.include_router(chat_router, tags=["Chat"])
app.include_router(agent_router, tags=["Agente"])


@app.get("/", response_class=HTMLResponse, tags=["Info"])
async def root():
    index_path = os.path.join(os.path.dirname(__file__), "static", "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "8000"))
    debug = os.getenv("API_DEBUG", "True").lower() == "true"

    uvicorn.run("main:app", host=host, port=port, reload=debug)
