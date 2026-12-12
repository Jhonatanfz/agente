from fastapi import APIRouter, HTTPException
from models.schemas import ChatRequest, ChatResponse, ErrorResponse
from core.agent_core import agente_service

router = APIRouter()


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Conversar con el agente",
    description="Envía un mensaje al agente y recibe su respuesta. Mantiene memoria por session_id.",
    responses={500: {"model": ErrorResponse}},
)
async def chat(request: ChatRequest):
    try:
        resultado = agente_service.chat(
            mensaje=request.mensaje,
            session_id=request.session_id,
        )
        # agente_service.chat ahora devuelve un dict {"respuesta": str, "calendar_url": str|None}
        return ChatResponse(
            respuesta=resultado["respuesta"],
            calendar_url=resultado.get("calendar_url"),
            session_id=request.session_id,
            modelo=agente_service.modelo,
        )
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