from fastapi import APIRouter, HTTPException
from models.schemas import ChatRequest, ChatResponse, ErrorResponse
from core.agent_core import agente_service

router = APIRouter()


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Conversar con el agente",
    description="Envía un mensaje al agente y recibe su respuesta. Mantiene memoria por session_id.",
    responses={500: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def chat(request: ChatRequest):
    try:
        # Si el front manda historial (clave en Vercel porque no mantiene RAM), lo paso como dicts
        historial_externo = (
            [m.model_dump() for m in request.historial]
            if request.historial
            else None
        )
        resultado = agente_service.chat(
            mensaje=request.mensaje,
            session_id=request.session_id,
            historial_externo=historial_externo,
        )
        # chat() devuelve un dict con respuesta, calendar_url (si hubo evento) y la traza de agentes/tools
        return ChatResponse(
            respuesta=resultado["respuesta"],
            calendar_url=resultado.get("calendar_url"),
            flujo=resultado.get("flujo", "chat_general"),
            agentes_usados=resultado.get("agentes_usados", []),
            herramientas_usadas=resultado.get("herramientas_usadas", []),
            tiempo_ms=resultado.get("tiempo_ms"),
            session_id=request.session_id,
            modelo=agente_service.modelo,
        )
    except ValueError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete(
    "/chat/{session_id}",
    summary="Limpiar sesión",
    description="Elimina el historial de conversación de una sesión.",
)
async def limpiar_sesion(session_id: str):
    eliminado = agente_service.limpiar_sesion(session_id)
    if eliminado:
        return {"mensaje": f"Sesión '{session_id}' eliminada correctamente"}
    return {"mensaje": f"Sesión '{session_id}' no encontrada"}