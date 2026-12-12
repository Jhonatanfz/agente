from fastapi import APIRouter, HTTPException

from models.schemas import AgentRequest, AgentResponse, ErrorResponse
from core.agent_core import agente_service

router = APIRouter()


@router.post(
    "/agent",
    response_model=AgentResponse,
    summary="Ejecutar tarea con el agente",
    description="Ejecuta una tarea específica. Permite pasar contexto adicional.",
    responses={500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def ejecutar_agente(request: AgentRequest):
    try:
        resultado = agente_service.ejecutar_tarea(
            tarea=request.tarea,
            contexto=request.contexto,
            session_id=request.session_id,
        )
        return AgentResponse(
            resultado=resultado["respuesta"],
            calendar_url=resultado.get("calendar_url"),
            flujo=resultado.get("flujo", "chat_general"),
            agentes_usados=resultado.get("agentes_usados", []),
            herramientas_usadas=resultado.get("herramientas_usadas", []),
            tiempo_ms=resultado.get("tiempo_ms"),
            tarea=request.tarea,
            session_id=request.session_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
