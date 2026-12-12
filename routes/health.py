from fastapi import APIRouter

from models.schemas import HealthResponse
from core.agent_core import agente_service

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Estado del servicio",
    description="Verifica que el servicio está activo y devuelve información del agente.",
)
async def health_check():
    return HealthResponse(
        status="ok",
        agente=agente_service.nombre,
        proveedor=agente_service.proveedor,
    )


@router.get(
    "/health/detail",
    summary="Estado detallado",
    description="Información detallada del servicio incluyendo herramientas disponibles.",
)
async def health_detail():
    return {
        "status": "ok",
        "agente": agente_service.nombre,
        "proveedor": agente_service.proveedor,
        "modelo": agente_service.modelo,
        "llm_configurado": agente_service.llm_configurado,
        "herramientas": agente_service.herramientas,
    }
