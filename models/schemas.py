from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"] = Field(..., description="Rol del mensaje en la conversación")
    content: str = Field(..., min_length=1, max_length=20000, description="Contenido del mensaje")


class ChatRequest(BaseModel):
    mensaje: str = Field(..., description="Mensaje del usuario", min_length=1, max_length=2000)
    session_id: str = Field(default="default", description="ID de sesión para memoria")
    historial: Optional[list[ChatMessage]] = Field(
        default=None,
        max_length=30,
        description="Historial reciente opcional para mantener contexto en entornos serverless",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "mensaje": "¿Qué temperatura hace en Bogotá?",
                "session_id": "usuario_001",
            }
        }
    )


class AgentRequest(BaseModel):
    tarea: str = Field(..., description="Tarea a ejecutar por el agente", min_length=1, max_length=2000)
    contexto: Optional[str] = Field(default=None, description="Contexto adicional opcional")
    session_id: str = Field(default="default", description="ID de sesión")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tarea": "Organiza un plan corto para una reunión el viernes a las 3 pm en Medellín",
                "contexto": "Vengo de Bogotá y necesito tener en cuenta el clima",
                "session_id": "reunion_medellin_01",
            }
        }
    )


class ChatResponse(BaseModel):
    respuesta: str = Field(..., description="Respuesta del agente")
    calendar_url: Optional[str] = Field(default=None, description="URL de Google Calendar si se creó un evento")
    flujo: str = Field(default="chat_general", description="Flujo ejecutado: multi_agente o chat_general")
    agentes_usados: list[str] = Field(default_factory=list, description="Agentes que participaron en la respuesta")
    herramientas_usadas: list[str] = Field(default_factory=list, description="Herramientas invocadas durante la respuesta")
    tiempo_ms: Optional[int] = Field(default=None, description="Tiempo de respuesta en milisegundos")
    session_id: str = Field(..., description="ID de sesión usado")
    timestamp: datetime = Field(default_factory=datetime.now)
    modelo: str = Field(..., description="Modelo LLM usado")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "respuesta": "Tu reunión está lista. En Medellín hay 22°C parcialmente nublado.",
                "calendar_url": "https://calendar.google.com/calendar/render?action=TEMPLATE&...",
                "flujo": "multi_agente",
                "agentes_usados": ["Agente Calendario", "Agente Consejero"],
                "herramientas_usadas": ["fecha_hora_actual", "crear_evento_google", "consultar_clima"],
                "tiempo_ms": 1850,
                "session_id": "usuario_001",
                "timestamp": "2026-12-11T10:30:00",
                "modelo": "openai/gpt-oss-120b",
            }
        }
    )


class AgentResponse(BaseModel):
    resultado: str = Field(..., description="Resultado de la tarea")
    calendar_url: Optional[str] = Field(default=None, description="URL de Google Calendar si se creó un evento")
    flujo: str = Field(default="chat_general", description="Flujo ejecutado: multi_agente o chat_general")
    agentes_usados: list[str] = Field(default_factory=list, description="Agentes que participaron")
    herramientas_usadas: list[str] = Field(default_factory=list, description="Herramientas invocadas")
    tiempo_ms: Optional[int] = Field(default=None, description="Tiempo de respuesta en milisegundos")
    tarea: str = Field(..., description="Tarea ejecutada")
    session_id: str = Field(..., description="ID de sesión")
    timestamp: datetime = Field(default_factory=datetime.now)


class HealthResponse(BaseModel):
    status: str = Field(..., description="Estado del servicio")
    agente: str = Field(..., description="Nombre del agente")
    proveedor: str = Field(..., description="Proveedor LLM activo")
    version: str = Field(default="1.1.0")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "ok",
                "agente": "Bitácora",
                "proveedor": "groq",
                "version": "1.1.0",
            }
        }
    )


class ErrorResponse(BaseModel):
    error: str = Field(..., description="Descripción del error")
    detalle: Optional[str] = Field(default=None, description="Detalle técnico")