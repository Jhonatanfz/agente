# Copiloto de Agenda, Reuniones y Viajes (Agente Multi-Agente con FastAPI + LangChain)

Aplicación web y API REST con arquitectura **multi-agente** construida con **FastAPI**, **LangChain** y **Groq**, lista para desplegar en **Vercel** (serverless).

Ayuda a planificar compromisos, reuniones internacionales y viajes: crea eventos prellenados de Google Calendar con recomendaciones según el clima real del destino, convierte zonas horarias, calcula plazos exactos, convierte divisas en tiempo real y realiza cálculos seguros de presupuesto.

---

## Arquitectura Multi-Agente

```mermaid
flowchart LR
    U[Usuario / Frontend Web] -->|POST /chat| API[FastAPI - routes/chat.py]
    API --> R{¿Solicitud de evento?}
    R -->|Sí: Pipeline Multi-Agente| A1[Agente 1: Calendario]
    A1 -->|fecha_hora_actual + crear_evento_google| URL[URL Google Calendar]
    URL --> A2[Agente 2: Consejero]
    A2 -->|consultar_clima| RES[Respuesta + Tarjeta Calendar + Trazabilidad]
    R -->|No: Chat General| AG[Copiloto General]
    AG -->|Clima, Vuelos, Actividades, Zonas Horarias, Fechas, Monedas, Calculadora| RES
    RES --> U
```

### Características clave
* **Pipeline Multi-Agente** para eventos: un agente especializado genera el enlace exacto de Google Calendar y un segundo agente consulta el clima real del destino para redactar recomendaciones útiles.
* **Trazabilidad en vivo**: cada respuesta incluye qué flujo se ejecutó (`multi_agente` o `chat_general`), qué agentes y herramientas se invocaron y el tiempo de respuesta en milisegundos.
* **100% gratuito y sin API keys adicionales**: funciona completo en Vercel únicamente con `GROQ_API_KEY` (clima vía Open-Meteo y divisas vía ExchangeRate API abierta sin registro).
* **Memoria compatible con Serverless**: el frontend envía el historial reciente acotado (`sessionStorage`) y mantiene un `session_id` único por navegador (`localStorage`).
* **Inicialización diferida (*lazy*) y seguridad**: arranque resiliente en Vercel, calculadora segura basada en AST (sin `eval`) y sanitización contra XSS.

---

## Herramientas disponibles (9)

| Herramienta | Tipo | Descripción |
|---|---|---|
| `crear_evento_google` | Local | Genera URL prellenada de Google Calendar con título, fechas, ubicación y recurrencia. |
| `fecha_hora_actual` | Local | Devuelve fecha y hora actual en español según zona horaria configurada. |
| `consultar_clima` | API pública | Clima en tiempo real (OpenWeather opcional o Open-Meteo gratis sin clave). |
| `buscar_vuelos` | Híbrida | Precios reales vía SerpApi (opcional, plan gratis sin tarjeta) o enlace directo prellenado a Google Flights. |
| `consultar_actividades_destino` | API pública | Planes y sitios turísticos en cualquier ciudad (Wikivoyage en español + Wikipedia Geosearch, sin clave). |
| `convertir_zona_horaria` | Local | Convierte horarios entre ciudades/países (Colombia, España, México, EE. UU., etc.). |
| `calcular_fechas` | Local | Calcula días faltantes para un evento, suma/resta días o diferencia entre fechas. |
| `convertir_moneda` | API pública | Conversión en tiempo real entre divisas (COP, USD, EUR, MXN, etc., sin clave). |
| `calculadora` | Local (AST) | Evaluador matemático seguro basado en `ast` para presupuestos y cuentas. |

---

## Endpoints de la API

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/` | Interfaz web de chat con botones de prueba rápida y trazabilidad. |
| `POST` | `/chat` | Envía un mensaje al agente (soporta `session_id` y `historial` opcional). |
| `DELETE` | `/chat/{session_id}` | Limpia la memoria en servidor de una sesión. |
| `POST` | `/agent` | Ejecuta una tarea puntual con contexto opcional. |
| `GET` | `/health` | Estado básico del servicio. |
| `GET` | `/health/detail` | Estado detallado: proveedor, modelo, `llm_configurado` y herramientas. |
| `GET` | `/docs` | Documentación interactiva Swagger UI. |

---

## Ejecución local

1. Clona el repositorio e instala dependencias:
   ```bash
   pip install -r requirements.txt
   ```
2. Crea tu archivo `.env` a partir de `.env.example`:
   ```bash
   cp .env.example .env
   ```
   Configura tu `GROQ_API_KEY` en `.env`.
3. Arranca el servidor:
   ```bash
   uvicorn main:app --reload --port 8000
   ```
4. Abre `http://localhost:8000` (o `http://localhost:8000/docs` para Swagger).

---

## Despliegue en Vercel

1. Sube este repositorio a GitHub (asegúrate de no subir `.env`).
2. Importa el repositorio en [Vercel](https://vercel.com/).
3. En **Project Settings → Environment Variables**, agrega al menos:
   * `GROQ_API_KEY` *(obligatoria)*
   * `LLM_PROVIDER=groq`
   * `GROQ_MODEL=openai/gpt-oss-120b`
   * `AGENT_NAME=Asistente` *(opcional)*
   * `CIUDAD_DEFAULT=Medellin` *(opcional)*
   * `TIMEZONE=America/Bogota` *(opcional)*
   * `SERPAPI_KEY=...` *(opcional — plan gratis sin tarjeta para precios de vuelos dentro del chat; si se omite genera enlace directo a Google Flights)*
4. Despliega y verifica `https://tu-proyecto.vercel.app/health/detail` (`"llm_configurado": true`).
