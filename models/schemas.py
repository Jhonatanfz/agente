from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    mensaje: str = Field(..., description="Mensaje del usuario", min_length=1, max_length=2000)
    session_id: str = Field(default="default", description="ID de sesión para memoria")

    class Config:
        json_schema_extra = {
            "example": {
                "mensaje": "¿Qué temperatura hace en Bogotá?",
                "session_id": "usuario_001",
            }
        }


class AgentRequest(BaseModel):
    tarea: str = Field(..., description="Tarea a ejecutar por el agente")
    contexto: Optional[str] = Field(default=None, description="Contexto adicional opcional")
    session_id: str = Field(default="default", description="ID de sesión")

    class Config:
        json_schema_extra = {
            "example": {
                "tarea": "Analiza las ventajas de los implantes dentales vs prótesis removibles",
                "contexto": "Paciente de 55 años con buena salud ósea",
                "session_id": "caso_clinico_001",
            }
        }


class ChatResponse(BaseModel):
    respuesta: str = Field(..., description="Respuesta del agente")
    calendar_url: Optional[str] = Field(default=None, description="URL de Google Calendar si se creó un evento")
    session_id: str = Field(..., description="ID de sesión usado")
    timestamp: datetime = Field(default_factory=datetime.now)
    modelo: str = Field(..., description="Modelo LLM usado")

    class Config:
        json_schema_extra = {
            "example": {
                "respuesta": "Tu reunión está lista. En Bogotá hay 16°C nublado, lleva chaqueta.",
                "calendar_url": "https://calendar.google.com/calendar/render?action=TEMPLATE&...",
                "session_id": "usuario_001",
                "timestamp": "2025-01-15T10:30:00",
                "modelo": "llama-3.3-70b-versatile",
            }
        }


class AgentResponse(BaseModel):
    resultado: str = Field(..., description="Resultado de la tarea")
    tarea: str = Field(..., description="Tarea ejecutada")
    session_id: str = Field(..., description="ID de sesión")
    timestamp: datetime = Field(default_factory=datetime.now)


class HealthResponse(BaseModel):
    status: str = Field(..., description="Estado del servicio")
    agente: str = Field(..., description="Nombre del agente")
    proveedor: str = Field(..., description="Proveedor LLM activo")
    version: str = Field(default="1.0.0")

    class Config:
        json_schema_extra = {
            "example": {
                "status": "ok",
                "agente": "MiAgente",
                "proveedor": "groq",
                "version": "1.0.0",
            }
        }


class ErrorResponse(BaseModel):
    error: str = Field(..., description="Descripción del error")
    detalle: Optional[str] = Field(default=None, description="Detalle técnico")