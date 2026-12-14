# Bitácora — Asistente de Agenda, Reuniones y Viajes

Proyecto desarrollado por **Jhonatan** y **Héctor** para el módulo **Electiva II**.

Es una aplicación web y API REST hecha con **FastAPI**, **LangChain** y **Groq** (con soporte opcional para Ollama en local). Permite agendar eventos en Google Calendar junto con recomendaciones según el clima del lugar, además de resolver consultas rápidas de vuelos, actividades turísticas, zonas horarias, fechas, divisas y cálculos de presupuesto.

## Cómo funciona

Cuando entra un mensaje por `POST /chat`, el servicio revisa si el usuario quiere crear un evento o hacer una consulta general:

1. **Flujo de eventos (dos agentes en cadena):**
   - **Agente Calendario**: consulta la fecha actual y genera el enlace prellenado de Google Calendar.
   - **Agente Consejero**: toma los datos del evento, consulta el clima de la ciudad y redacta la respuesta con sugerencias prácticas.
2. **Flujo general (un agente con herramientas):**
   - Responde preguntas de clima, vuelos, actividades en destino, zonas horarias, fechas, cambio de moneda y cálculos matemáticos manteniendo el historial de la conversación.

## Herramientas incluidas

- `crear_evento_google`: arma el enlace de Google Calendar con título, fecha, ubicación y recurrencia.
- `fecha_hora_actual`: devuelve la fecha y hora actuales según la zona horaria configurada.
- `consultar_clima`: trae el clima actual usando Open-Meteo (o OpenWeather si se configura `OPENWEATHER_API_KEY`).
- `buscar_vuelos`: genera el enlace directo a Google Flights con ruta, fechas y moneda (si se configura `SERPAPI_KEY`, también muestra precios reales).
- `consultar_actividades_destino`: busca planes y sitios turísticos usando Wikivoyage en español y Wikipedia.
- `convertir_zona_horaria`: convierte horas entre ciudades o zonas IANA.
- `calcular_fechas`: calcula días restantes, suma/resta días o diferencia entre fechas.
- `convertir_moneda`: convierte divisas usando tasas actualizadas de `open.er-api.com`.
- `calculadora`: evalúa expresiones matemáticas con `ast` (sin usar `eval()` directo).

## Estructura del proyecto

```text
agente/
├── main.py                # Aplicación FastAPI y rutas principales
├── s5_llm_factory.py      # Creación del modelo (Groq u Ollama)
├── api/index.py           # Punto de entrada para Vercel
├── core/agent_core.py     # Herramientas, prompts y lógica de agentes
├── models/schemas.py      # Modelos Pydantic de entrada y salida
├── routes/                # Endpoints (/chat, /agent, /health)
└── static/                # Interfaz web (index.html, styles.css, app.js)
```

## Endpoints

- `GET /`: interfaz web del chat.
- `POST /chat`: envía un mensaje y devuelve la respuesta, el enlace de calendario (si aplica) y qué agentes/herramientas se usaron.
- `DELETE /chat/{session_id}`: limpia el historial de una sesión.
- `POST /agent`: ejecuta una tarea puntual con contexto opcional.
- `GET /health` y `GET /health/detail`: estado del servidor, proveedor y herramientas activas.
- `GET /docs`: documentación interactiva de Swagger.

## Cómo correrlo en local

1. Instalar dependencias:
   ```bash
   pip install -r requirements.txt
   ```
2. Copiar `.env.example` a `.env` y agregar tu `GROQ_API_KEY`.
3. Iniciar el servidor:
   ```bash
   uvicorn main:app --reload --port 8000
   ```
4. Abrir `http://localhost:8000` (o `http://localhost:8000/docs` para probar los endpoints).

## Despliegue en Vercel

1. Subir el repositorio a GitHub (sin incluir `.env`).
2. Importar el proyecto en Vercel y configurar en **Environment Variables**:
   - `GROQ_API_KEY` (obligatoria)
   - `LLM_PROVIDER=groq`
   - `GROQ_MODEL=openai/gpt-oss-120b`
   - `AGENT_NAME=Bitácora` *(opcional)*
   - `CIUDAD_DEFAULT=Medellin` *(opcional)*
   - `TIMEZONE=America/Bogota` *(opcional)*
   - `SERPAPI_KEY` *(opcional, para mostrar precios reales de vuelos)*
3. Verificar en `/health/detail` que `"llm_configurado": true`.
