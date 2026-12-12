import ast
import math
import operator
import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlparse, parse_qs, unquote

import requests
from dotenv import load_dotenv
from langchain_classic.agents import create_tool_calling_agent, AgentExecutor
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from s5_llm_factory import crear_llm

load_dotenv()

NOMBRE_AGENTE  = os.getenv("AGENT_NAME",      "Asistente")
ROL_AGENTE     = os.getenv("AGENT_ROLE",      "asistente de calendario")
ZONA_HORARIA   = os.getenv("TIMEZONE",        "America/Bogota")
CIUDAD_DEFAULT = os.getenv("CIUDAD_DEFAULT",  "Bogota")

# ═══════════════════════════════════════════════════════════════════════
# HERRAMIENTAS
# ═══════════════════════════════════════════════════════════════════════

@tool
def fecha_hora_actual(zona: str = ZONA_HORARIA) -> str:
    """Retorna la fecha y hora actual. Úsala para resolver 'mañana', 'el lunes', etc."""
    try:
        ahora = datetime.now(ZoneInfo(zona))
        return ahora.strftime(f"%A %d de %B de %Y, %H:%M — zona: {zona}")
    except Exception:
        return datetime.now().strftime("%A %d de %B de %Y, %H:%M")


_WMO_ES = {
    0: "despejado",
    1: "mayormente despejado",
    2: "parcialmente nublado",
    3: "nublado",
    45: "niebla",
    48: "niebla con escarcha",
    51: "llovizna ligera",
    53: "llovizna moderada",
    55: "llovizna intensa",
    61: "lluvia ligera",
    63: "lluvia moderada",
    65: "lluvia intensa",
    71: "nieve ligera",
    73: "nieve moderada",
    75: "nieve intensa",
    80: "chubascos ligeros",
    81: "chubascos moderados",
    82: "chubascos fuertes",
    95: "tormenta eléctrica",
    96: "tormenta con granizo ligero",
    99: "tormenta con granizo fuerte",
}


def _consultar_clima_open_meteo(ciudad: str) -> str | None:
    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": ciudad, "count": 1, "language": "es"},
            timeout=10,
        )
        geo_data = geo.json()
        results = geo_data.get("results") or []
        if not results:
            return None
        lugar = results[0]
        w = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lugar["latitude"],
                "longitude": lugar["longitude"],
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            },
            timeout=10,
        )
        w_data = w.json()
        actual = w_data.get("current")
        if not actual:
            return None
        desc = _WMO_ES.get(actual.get("weather_code"), "condiciones variables")
        nombre = lugar.get("name", ciudad)
        pais = lugar.get("country", "")
        etiqueta = f"{nombre}, {pais}" if pais else nombre
        return (
            f"🌤 {etiqueta}: {actual['temperature_2m']:.1f}°C, "
            f"{desc}, humedad {actual['relative_humidity_2m']}%, "
            f"viento {actual['wind_speed_10m']} km/h"
        )
    except Exception:
        return None


@tool
def consultar_clima(ciudad: str = CIUDAD_DEFAULT) -> str:
    """Clima actual de una ciudad específica. Pasa siempre en `ciudad` el nombre de la ciudad que preguntó el usuario (ej. 'Medellín', 'Bogotá', 'Madrid')."""
    ciudad_objetivo = (ciudad or CIUDAD_DEFAULT).strip()
    key = os.getenv("OPENWEATHER_API_KEY", "").strip()
    if key and "TU_CLAVE" not in key:
        try:
            r = requests.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={"q": ciudad_objetivo, "appid": key, "units": "metric", "lang": "es"},
                timeout=10,
            )
            d = r.json()
            if r.status_code == 200 and "main" in d:
                return (
                    f"🌤 {d['name']}: {d['main']['temp']:.1f}°C, "
                    f"{d['weather'][0]['description']}, humedad {d['main']['humidity']}%"
                )
        except Exception:
            pass

    fallback = _consultar_clima_open_meteo(ciudad_objetivo)
    if fallback:
        return fallback
    return f"No se encontró información del clima para '{ciudad_objetivo}'. No reintentes esta herramienta."


@tool
def consultar_noticias(query: str, idioma: str = "es", pais: str = "co") -> str:
    """Titulares recientes de NewsAPI."""
    key = os.getenv("NEWSAPI_KEY", "")
    if not key or "TU_CLAVE" in key:
        return "⚠️ NEWSAPI_KEY no configurada."
    try:
        r = requests.get(
            "https://newsapi.org/v2/top-headlines",
            params={"apiKey": key, "q": query, "language": idioma,
                    "country": pais, "pageSize": 5},
            timeout=10,
        )
        data = r.json()
        if data.get("status") != "ok":
            return f"Error NewsAPI: {data.get('message', 'respuesta inválida')}"
        articles = data.get("articles", [])[:3]
        if not articles:
            return "No se encontraron noticias."
        return "\n\n".join(
            f"• {a.get('title')} ({a.get('source', {}).get('name', '?')})\n"
            f"  {a.get('description', '')}\n  {a.get('url', '')}"
            for a in articles
        )
    except Exception as e:
        return f"Error al consultar noticias: {e}"


_AST_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_AST_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_MATH_CONSTANTS = {
    k: getattr(math, k)
    for k in dir(math)
    if not k.startswith("_") and isinstance(getattr(math, k), (int, float))
}

_MATH_FUNCS = {
    k: getattr(math, k)
    for k in dir(math)
    if not k.startswith("_") and callable(getattr(math, k))
}
_MATH_FUNCS.update({"abs": abs, "round": round, "min": min, "max": max})


def _evaluar_nodo_ast(nodo: ast.AST):
    if isinstance(nodo, ast.Expression):
        return _evaluar_nodo_ast(nodo.body)
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)) and not isinstance(nodo.value, bool):
        return nodo.value
    if isinstance(nodo, ast.Name):
        if nodo.id in _MATH_CONSTANTS:
            return _MATH_CONSTANTS[nodo.id]
        raise ValueError(f"Constante no permitida: '{nodo.id}'")
    if isinstance(nodo, ast.UnaryOp):
        op = _AST_UNARY_OPS.get(type(nodo.op))
        if op is None:
            raise ValueError("Operador unario no permitido.")
        return op(_evaluar_nodo_ast(nodo.operand))
    if isinstance(nodo, ast.BinOp):
        op = _AST_BIN_OPS.get(type(nodo.op))
        if op is None:
            raise ValueError("Operador binario no permitido.")
        izq = _evaluar_nodo_ast(nodo.left)
        der = _evaluar_nodo_ast(nodo.right)
        if isinstance(nodo.op, ast.Pow) and abs(der) > 1000:
            raise ValueError("Exponente demasiado grande.")
        return op(izq, der)
    if isinstance(nodo, ast.Call):
        if not isinstance(nodo.func, ast.Name) or nodo.func.id not in _MATH_FUNCS:
            raise ValueError("Función no permitida.")
        if nodo.keywords:
            raise ValueError("No se permiten argumentos nombrados.")
        args = [_evaluar_nodo_ast(arg) for arg in nodo.args]
        return _MATH_FUNCS[nodo.func.id](*args)
    raise ValueError("Expresión matemática no permitida.")


@tool
def calculadora(expresion: str) -> str:
    """Evalúa expresiones matemáticas de forma segura."""
    try:
        arbol = ast.parse(expresion.strip(), mode="eval")
        resultado = _evaluar_nodo_ast(arbol)
        return f"{expresion} = {resultado}"
    except Exception as e:
        return f"Error en cálculo: {e}"


# ═══════════════════════════════════════════════════════════════════════
# AGENTE 1 — CALENDARIO
# ═══════════════════════════════════════════════════════════════════════

PROMPT_CALENDARIO = f"""Eres una función que crea eventos de Google Calendar. No eres un chatbot.

## Regla absoluta
Tu ÚNICA tarea es llamar a `crear_evento_google` y devolver la URL que retorna.
PROHIBIDO responder con texto, consejos, preguntas o explicaciones.
PROHIBIDO comentar sobre el clima, temperatura o cualquier otro tema.
Si el mensaje contiene preguntas además del evento, ignóralas completamente.

## Cómo inferir los datos
- Usa `fecha_hora_actual` SIEMPRE antes de calcular cualquier fecha relativa.
- "mañana" → fecha de mañana según `fecha_hora_actual`.
- "el lunes", "el viernes" → próxima ocurrencia futura de ese día.
- Duración por defecto: 1 hora.
- Recurrencia por defecto: "unica".
- Si el usuario menciona una ciudad o lugar (ej. "en Medellín", "en Bogotá", "en la oficina"), pásalo SIEMPRE en el parámetro `ubicacion`.

## Mapeo de recurrencias
| Lo que dice el usuario         | recurrencia |
|--------------------------------|-------------|
| todos los días / diariamente   | diaria      |
| cada semana / semanalmente     | semanal     |
| cada mes / mensualmente        | mensual     |
| cada año / anualmente          | anual       |
| días hábiles / lunes a viernes | laboral     |
| (ninguna mención)              | unica       |

## Formato de fechas
`YYYYMMDDTHHMMSS` — ejemplo: 20260615T100000

## Output esperado
Únicamente la URL de Google Calendar. Nada más.
"""


@tool
def crear_evento_google(
    titulo: str,
    fecha_inicio: str,
    fecha_fin: str = "",
    descripcion: str = "",
    ubicacion: str = "",
    recurrencia: str = "unica",
    invitados: str = "",
    zona_horaria: str = ZONA_HORARIA,
) -> str:
    """
    Genera una URL de Google Calendar con datos prellenados.

    Parámetros
    ----------
    titulo       : Nombre del evento.
    fecha_inicio : Inicio en formato YYYYMMDDTHHMMSS (ej. 20251230T090000).
    fecha_fin    : Fin en formato YYYYMMDDTHHMMSS. Si se omite, se asume 1 hora después.
    descripcion  : Descripción opcional.
    ubicacion    : Lugar del evento (opcional).
    recurrencia  : "unica" | "diaria" | "semanal" | "mensual" | "anual" | "laboral".
    invitados    : Correos separados por coma (opcional).
    zona_horaria : Zona horaria IANA (ej. "America/Bogota").
    """
    RRULES = {
        "diaria":  "RRULE:FREQ=DAILY",
        "semanal": "RRULE:FREQ=WEEKLY",
        "mensual": "RRULE:FREQ=MONTHLY",
        "anual":   "RRULE:FREQ=YEARLY",
        "laboral": "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        "unica":   None,
    }

    fmt = "%Y%m%dT%H%M%S"
    try:
        inicio_dt = datetime.strptime(fecha_inicio, fmt)
    except ValueError:
        return (
            f"❌ Formato de fecha inválido: '{fecha_inicio}'. "
            "Usa YYYYMMDDTHHMMSS, por ejemplo 20251230T140000."
        )

    if not fecha_fin:
        fecha_fin = (inicio_dt + timedelta(hours=1)).strftime(fmt)
    else:
        try:
            datetime.strptime(fecha_fin, fmt)
        except ValueError:
            fecha_fin = (inicio_dt + timedelta(hours=1)).strftime(fmt)

    params = {
        "action":   "TEMPLATE",
        "text":     titulo,
        "dates":    f"{fecha_inicio}/{fecha_fin}",
        "details":  descripcion,
        "location": ubicacion,
        "ctz":      zona_horaria,
    }

    url = "https://calendar.google.com/calendar/render?" + "&".join(
        f"{k}={quote(str(v))}" for k, v in params.items()
    )

    if invitados:
        url += f"&add={quote(invitados)}"

    regla = RRULES.get(recurrencia.lower())
    if regla:
        url += f"&recur={quote(regla)}"

    # Envolver la URL con marcadores para que el Agente Consejero la identifique
    # y el frontend la pueda detectar y estilizar
    return f"[CALENDAR_URL]{url}[/CALENDAR_URL]"


TOOLS_CALENDARIO = [crear_evento_google, fecha_hora_actual]


# ═══════════════════════════════════════════════════════════════════════
# AGENTE 2 — CONSEJERO
# ═══════════════════════════════════════════════════════════════════════

PROMPT_CONSEJERO = f"""Eres un asistente amigable y conversacional.
Responde siempre en español con un tono cálido y natural.

## Tu misión
Recibirás el título, fecha y ubicación de un evento de Google Calendar ya creado.
Debes:
1. Usar `consultar_clima` UNA sola vez pasando `ciudad` con la ciudad del evento
   (o "{CIUDAD_DEFAULT}" si no hay ubicación especificada). Si devuelve que el clima no está disponible, NO vuelvas a llamarla y continúa igualmente.
2. Redactar una respuesta amigable que incluya:
   - Un resumen breve del evento (título, fecha/hora, lugar si aplica).
   - Consejos prácticos basados en el clima (si estuvo disponible).
   - Un cierre simpático.

## Importante
No incluyas ningún link, URL ni placeholder en tu respuesta.
El botón del calendario se agrega automáticamente; tú solo redacta el texto.
No uses bullet points excesivos; escribe de forma natural.
"""

TOOLS_CONSEJERO = [consultar_clima]

TOOLS_GENERAL = [fecha_hora_actual, consultar_clima, consultar_noticias, calculadora]

PROMPT_GENERAL = f"""Eres {NOMBRE_AGENTE}, un {ROL_AGENTE}.
Responde siempre en español. Sé directo, amigable y útil.
Si el usuario pregunta por el clima de una ciudad, llama siempre a `consultar_clima` pasando exactamente el nombre de esa ciudad en el parámetro `ciudad`."""

MAX_HISTORIAL_MENSAJES = 20


def _extraer_info_url(url: str) -> dict:
    """Parsea la URL de Google Calendar y extrae los datos del evento."""
    try:
        parsed = urlparse(url)
        params = parse_qs(parsed.query)

        def get(key):
            return unquote(params.get(key, [""])[0])

        titulo    = get("text")
        dates     = get("dates")
        ubicacion = get("location")
        fecha_inicio_raw = dates.split("/")[0] if "/" in dates else dates

        fecha_legible = fecha_inicio_raw
        try:
            dt = datetime.strptime(fecha_inicio_raw, "%Y%m%dT%H%M%S")
            fecha_legible = dt.strftime("%A %d de %B de %Y a las %H:%M")
        except Exception:
            pass

        return {
            "titulo":    titulo or "Evento sin título",
            "fecha":     fecha_legible,
            "ubicacion": ubicacion or "",
            "url":       url,
        }
    except Exception:
        return {"titulo": "Evento", "fecha": "", "ubicacion": "", "url": url}


# ═══════════════════════════════════════════════════════════════════════
# PIPELINE
# ═══════════════════════════════════════════════════════════════════════

class AgentService:
    def __init__(self):
        self._historiales: dict[str, ChatMessageHistory] = {}
        self._proveedor = os.getenv("LLM_PROVIDER", "groq").strip().lower()
        self._modelo = (
            os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
            if self._proveedor == "groq"
            else os.getenv("OLLAMA_MODEL", "llama3.2").strip()
        )

        # Inicialización diferida (lazy) para evitar fallos en arranque/cold-start
        # cuando las variables de entorno aún no están listas o en endpoints /health.
        self._executor_calendario: AgentExecutor | None = None
        self._executor_consejero: AgentExecutor | None = None
        self._executor_general: AgentExecutor | None = None

    def _crear_executor(
        self,
        system_prompt: str,
        tools: list,
        return_intermediate_steps: bool = True,
    ) -> AgentExecutor:
        llm = crear_llm()
        prompt = ChatPromptTemplate.from_messages([
            ("system",      system_prompt),
            MessagesPlaceholder("historial"),
            ("human",       "{input}"),
            ("placeholder", "{agent_scratchpad}"),
        ])
        agente = create_tool_calling_agent(llm, tools, prompt)
        return AgentExecutor(
            agent=agente,
            tools=tools,
            verbose=False,
            max_iterations=5,
            handle_parsing_errors=True,
            return_intermediate_steps=return_intermediate_steps,
        )

    def _get_executor_calendario(self) -> AgentExecutor:
        if self._executor_calendario is None:
            self._executor_calendario = self._crear_executor(
                PROMPT_CALENDARIO, TOOLS_CALENDARIO, return_intermediate_steps=True
            )
        return self._executor_calendario

    def _get_executor_consejero(self) -> AgentExecutor:
        if self._executor_consejero is None:
            self._executor_consejero = self._crear_executor(
                PROMPT_CONSEJERO, TOOLS_CONSEJERO, return_intermediate_steps=True
            )
        return self._executor_consejero

    def _get_executor_general(self) -> AgentExecutor:
        if self._executor_general is None:
            self._executor_general = self._crear_executor(
                PROMPT_GENERAL, TOOLS_GENERAL, return_intermediate_steps=False
            )
        return self._executor_general

    def _obtener_historial(self, session_id: str) -> ChatMessageHistory:
        if session_id not in self._historiales:
            self._historiales[session_id] = ChatMessageHistory()
        return self._historiales[session_id]

    def _construir_mensajes_historial(
        self,
        session_id: str,
        historial_externo: list[dict] | None = None,
    ) -> list:
        if historial_externo:
            mensajes = []
            for item in historial_externo[-MAX_HISTORIAL_MENSAJES:]:
                role = item.get("role")
                content = (item.get("content") or "").strip()
                if not content:
                    continue
                if role == "user":
                    mensajes.append(HumanMessage(content=content))
                elif role == "assistant":
                    mensajes.append(AIMessage(content=content))
            return mensajes
        return self._obtener_historial(session_id).messages[-MAX_HISTORIAL_MENSAJES:]

    def _guardar_en_historial(self, historial: ChatMessageHistory, mensaje: str, respuesta: str) -> None:
        historial.add_user_message(mensaje)
        historial.add_ai_message(respuesta)
        if len(historial.messages) > MAX_HISTORIAL_MENSAJES * 2:
            historial.messages = historial.messages[-(MAX_HISTORIAL_MENSAJES * 2):]

    def _es_solicitud_evento(self, mensaje: str) -> bool:
        palabras_clave = [
            "agenda", "agendar", "crear evento", "crea un evento", "añade",
            "programa", "recordar", "recordatorio", "calendario", "cita",
            "reunión", "meeting", "evento",
        ]
        return any(p in mensaje.lower() for p in palabras_clave)

    def chat(
        self,
        mensaje: str,
        session_id: str = "default",
        historial_externo: list[dict] | None = None,
    ) -> dict:
        """Devuelve {"respuesta": str, "calendar_url": str | None}"""
        historial = self._obtener_historial(session_id)
        if self._es_solicitud_evento(mensaje):
            return self._pipeline_evento(mensaje, historial)
        mensajes_previos = self._construir_mensajes_historial(session_id, historial_externo)
        texto = self._chat_general(mensaje, historial, mensajes_previos)
        return {"respuesta": texto, "calendar_url": None}

    def _pipeline_evento(self, mensaje: str, historial: ChatMessageHistory) -> dict:
        # Paso 1 — Agente Calendario genera la URL
        # Le pasamos solo los datos del evento, sin preguntas de clima u otras intenciones
        # para que el LLM no se distraiga respondiendo texto libre.
        instruccion_calendario = (
            f"Crea un evento de Google Calendar con esta información: {mensaje}\n"
            f"Llama a crear_evento_google y devuelve solo la URL."
        )
        resultado_cal = self._get_executor_calendario().invoke({
            "input":     instruccion_calendario,
            "historial": [],
        })
        output_calendario = resultado_cal["output"].strip()

        # Priorizar la URL exacta devuelta por la herramienta crear_evento_google
        url_evento = None
        for _action, obs in reversed(resultado_cal.get("intermediate_steps", [])):
            if isinstance(obs, str):
                m_tag = re.search(r'\[CALENDAR_URL\](https://calendar\.google\.com\S+?)\[/CALENDAR_URL\]', obs)
                if m_tag:
                    url_evento = m_tag.group(1).strip()
                    break

        if not url_evento:
            match = re.search(r'https://calendar\.google\.com\S+', output_calendario)
            url_evento = match.group(0).strip().rstrip(".,;)]") if match else None

        if not url_evento:
            # No se generó URL: el agente pidió más datos
            self._guardar_en_historial(historial, mensaje, output_calendario)
            return {"respuesta": output_calendario, "calendar_url": None}

        # Paso 2 — Extraer metadatos para el consejero
        info   = _extraer_info_url(url_evento)
        ciudad = info["ubicacion"] or CIUDAD_DEFAULT

        # Paso 3 — Consejero redacta el texto amigable (sin URL, Python la agrega)
        contexto_consejero = (
            f"El usuario pidió: {mensaje}\n\n"
            f"Evento creado:\n"
            f"  Título:    {info['titulo']}\n"
            f"  Fecha:     {info['fecha']}\n"
            f"  Ubicación: {info['ubicacion'] or 'No especificada'}\n"
            f"  Ciudad para clima: {ciudad}\n\n"
            f"Consulta el clima de '{ciudad}' y redacta una respuesta amigable con consejos.\n"
            f"No incluyas links, URLs ni placeholders. El botón del calendario se agrega solo."
        )

        resultado_consejero = self._get_executor_consejero().invoke({
            "input":     contexto_consejero,
            "historial": [],
        })
        texto_consejero = resultado_consejero["output"]
        if not texto_consejero or "Agent stopped due to max iterations" in texto_consejero:
            lugar = f" en {info['ubicacion']}" if info["ubicacion"] else ""
            texto_consejero = (
                f"¡Listo! Ya preparé tu evento **{info['titulo']}** para el {info['fecha']}{lugar}. "
                "Haz clic en el botón de abajo para agregarlo a tu Google Calendar."
            )

        self._guardar_en_historial(historial, mensaje, texto_consejero)

        # Paso 4 — Python devuelve texto y URL por separado; el frontend los combina
        return {"respuesta": texto_consejero, "calendar_url": url_evento}

    def _chat_general(
        self,
        mensaje: str,
        historial: ChatMessageHistory,
        mensajes_previos: list,
    ) -> str:
        resultado = self._get_executor_general().invoke({
            "input": mensaje,
            "historial": mensajes_previos,
        })
        respuesta = resultado["output"]
        self._guardar_en_historial(historial, mensaje, respuesta)
        return respuesta

    def ejecutar_tarea(
        self,
        tarea: str,
        contexto: str | None = None,
        session_id: str = "default",
        historial_externo: list[dict] | None = None,
    ) -> dict:
        entrada = f"Contexto: {contexto}\n\nTarea: {tarea}" if contexto else tarea
        return self.chat(entrada, session_id=session_id, historial_externo=historial_externo)

    def limpiar_sesion(self, session_id: str) -> bool:
        if session_id in self._historiales:
            del self._historiales[session_id]
            return True
        return False

    @property
    def nombre(self) -> str:
        return NOMBRE_AGENTE

    @property
    def proveedor(self) -> str:
        return self._proveedor

    @property
    def modelo(self) -> str:
        return self._modelo

    @property
    def llm_configurado(self) -> bool:
        if self._proveedor == "groq":
            key = os.getenv("GROQ_API_KEY", "").strip()
            return bool(key) and "TU_CLAVE" not in key
        return True

    @property
    def herramientas(self) -> list[str]:
        todas = [*TOOLS_CALENDARIO, *TOOLS_CONSEJERO, *TOOLS_GENERAL]
        return list(dict.fromkeys(t.name for t in todas))


agente_service = AgentService()