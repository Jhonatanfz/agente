import ast
import math
import operator
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool

# Meto la raíz al path para poder importar s5_llm_factory desde core/
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from s5_llm_factory import crear_llm

load_dotenv()

NOMBRE_AGENTE  = os.getenv("AGENT_NAME",     "Asistente")
ROL_AGENTE     = os.getenv("AGENT_ROLE",     "copiloto inteligente de agenda, reuniones y viajes")
ZONA_HORARIA   = os.getenv("TIMEZONE",       "America/Bogota")
CIUDAD_DEFAULT = os.getenv("CIUDAD_DEFAULT", "Bogota")

_DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _normalizar_texto(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sin_tildes if not unicodedata.combining(c)).strip()


def _formatear_fecha_es(dt: datetime, incluir_hora: bool = True) -> str:
    dia_sem = _DIAS_ES[dt.weekday()]
    mes = _MESES_ES[dt.month]
    base = f"{dia_sem} {dt.day} de {mes} de {dt.year}"
    if incluir_hora:
        return f"{base} a las {dt.strftime('%H:%M')}"
    return base


# Atajos de ciudades y países comunes a zona IANA para no tener que escribir "America/Bogota" a mano
_ZONAS_ALIAS = {
    "colombia": "America/Bogota",
    "bogota": "America/Bogota",
    "medellin": "America/Bogota",
    "cali": "America/Bogota",
    "cot": "America/Bogota",
    "mexico": "America/Mexico_City",
    "cdmx": "America/Mexico_City",
    "ciudad de mexico": "America/Mexico_City",
    "peru": "America/Lima",
    "lima": "America/Lima",
    "ecuador": "America/Guayaquil",
    "quito": "America/Guayaquil",
    "panama": "America/Panama",
    "chile": "America/Santiago",
    "santiago": "America/Santiago",
    "argentina": "America/Argentina/Buenos_Aires",
    "buenos aires": "America/Argentina/Buenos_Aires",
    "espana": "Europe/Madrid",
    "madrid": "Europe/Madrid",
    "barcelona": "Europe/Madrid",
    "londres": "Europe/London",
    "reino unido": "Europe/London",
    "paris": "Europe/Paris",
    "francia": "Europe/Paris",
    "nueva york": "America/New_York",
    "new york": "America/New_York",
    "miami": "America/New_York",
    "est": "America/New_York",
    "los angeles": "America/Los_Angeles",
    "california": "America/Los_Angeles",
    "pst": "America/Los_Angeles",
    "tokio": "Asia/Tokyo",
    "japon": "Asia/Tokyo",
    "utc": "UTC",
    "gmt": "UTC",
}

# Respaldo manual por si corro esto en un entorno donde falte tzdata
_ZONAS_OFFSET_FALLBACK = {
    "America/Bogota": -5,
    "America/Lima": -5,
    "America/Guayaquil": -5,
    "America/Panama": -5,
    "America/Mexico_City": -6,
    "America/New_York": -5,
    "America/Los_Angeles": -8,
    "America/Santiago": -3,
    "America/Argentina/Buenos_Aires": -3,
    "Europe/Madrid": 1,
    "Europe/Paris": 1,
    "Europe/London": 0,
    "Asia/Tokyo": 9,
    "UTC": 0,
}


def _resolver_tz(nombre_zona: str) -> tuple[timezone | ZoneInfo, str]:
    limpio = (nombre_zona or ZONA_HORARIA).strip()
    clave = _normalizar_texto(limpio)
    iana = _ZONAS_ALIAS.get(clave, limpio)
    try:
        return ZoneInfo(iana), iana
    except Exception:
        if iana in _ZONAS_OFFSET_FALLBACK:
            offset_h = _ZONAS_OFFSET_FALLBACK[iana]
            return timezone(timedelta(hours=offset_h)), f"{iana} (UTC{offset_h:+d})"
        raise ValueError(
            f"No reconocí la zona horaria '{nombre_zona}'. "
            "Usa una ciudad común (ej. 'Bogotá', 'Madrid', 'CDMX', 'Nueva York') o formato IANA (ej. 'America/Bogota')."
        )


def _ahora_en_zona(zona: str = ZONA_HORARIA) -> tuple[datetime, str]:
    try:
        tz, etiqueta = _resolver_tz(zona)
        return datetime.now(tz), etiqueta
    except Exception:
        return datetime.now(), zona


# HERRAMIENTAS

@tool
def fecha_hora_actual(zona: str = ZONA_HORARIA) -> str:
    """Retorna la fecha y hora actual en español. Úsala para resolver 'hoy', 'mañana', 'el lunes', etc."""
    ahora, etiqueta = _ahora_en_zona(zona)
    return f"{_formatear_fecha_es(ahora, incluir_hora=True)} — zona: {etiqueta} (ISO: {ahora.strftime('%Y-%m-%d %H:%M')})"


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


# Si no tengo key de OpenWeather o falla, tiro de Open-Meteo que es gratis y sin API key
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


def _parsear_hora_o_fecha(hora_str: str, tz_origen) -> datetime:
    texto = hora_str.strip()
    ahora = datetime.now(tz_origen)

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(texto, fmt).replace(tzinfo=tz_origen)
        except ValueError:
            pass

    m_24 = re.fullmatch(r"(\d{1,2}):(\d{2})", texto)
    if m_24:
        h, m = int(m_24.group(1)), int(m_24.group(2))
        if 0 <= h <= 23 and 0 <= m <= 59:
            return ahora.replace(hour=h, minute=m, second=0, microsecond=0)

    m_ampm = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", texto.lower())
    if m_ampm:
        h = int(m_ampm.group(1))
        m = int(m_ampm.group(2) or 0)
        ampm = m_ampm.group(3)
        if 1 <= h <= 12 and 0 <= m <= 59:
            if ampm == "pm" and h != 12:
                h += 12
            elif ampm == "am" and h == 12:
                h = 0
            return ahora.replace(hour=h, minute=m, second=0, microsecond=0)

    raise ValueError(
        f"Formato de hora no reconocido: '{hora_str}'. Usa '15:00', '3 pm' o 'YYYY-MM-DD HH:MM'."
    )


@tool
def convertir_zona_horaria(
    hora: str,
    zona_origen: str = ZONA_HORARIA,
    zona_destino: str = "Europe/Madrid",
) -> str:
    """
    Convierte una hora entre dos ciudades o zonas horarias para coordinar reuniones internacionales.

    Parámetros
    ----------
    hora         : Hora a convertir (ej. '15:00', '3 pm', o '2026-12-15 15:00').
    zona_origen  : Ciudad o zona IANA de origen (ej. 'Bogotá', 'Colombia', 'America/Bogota').
    zona_destino : Ciudad o zona IANA de destino (ej. 'Madrid', 'CDMX', 'Nueva York', 'Europe/Madrid').
    """
    try:
        tz_orig, label_orig = _resolver_tz(zona_origen)
        tz_dest, label_dest = _resolver_tz(zona_destino)
        dt_orig = _parsear_hora_o_fecha(hora, tz_orig)
        dt_dest = dt_orig.astimezone(tz_dest)

        cambio_dia = ""
        if dt_dest.date() > dt_orig.date():
            cambio_dia = " (del día siguiente)"
        elif dt_dest.date() < dt_orig.date():
            cambio_dia = " (del día anterior)"

        return (
            f"🕒 {dt_orig.strftime('%H:%M')} en {label_orig} equivale a "
            f"{dt_dest.strftime('%H:%M')} en {label_dest}{cambio_dia} "
            f"({_formatear_fecha_es(dt_dest, incluir_hora=False)})."
        )
    except Exception as e:
        return f"No se pudo convertir la zona horaria: {e}"


@tool
def calcular_fechas(
    operacion: str,
    fecha_objetivo: str = "",
    dias: int = 0,
    fecha_base: str = "",
) -> str:
    """
    Realiza cálculos exactos con fechas para plazos, entregas y viajes.

    Parámetros
    ----------
    operacion      : 'dias_hasta' (cuántos días faltan para fecha_objetivo),
                     'sumar_dias' (sumar/restar `dias` a fecha_base o a hoy),
                     'diferencia' (días entre fecha_base y fecha_objetivo).
    fecha_objetivo : Fecha en formato YYYY-MM-DD (ej. '2026-12-24').
    dias           : Número entero de días a sumar o restar (solo para 'sumar_dias').
    fecha_base     : Fecha inicial opcional en formato YYYY-MM-DD (si se omite usa la fecha de hoy).
    """
    try:
        ahora, _ = _ahora_en_zona(ZONA_HORARIA)
        hoy = ahora.date()

        def parse_date(valor: str):
            return datetime.strptime(valor.strip(), "%Y-%m-%d").date()

        base = parse_date(fecha_base) if fecha_base.strip() else hoy
        op = _normalizar_texto(operacion)

        if op in ("dias_hasta", "faltan", "cuenta_regresiva"):
            if not fecha_objetivo.strip():
                return "Debes indicar `fecha_objetivo` en formato YYYY-MM-DD."
            objetivo = parse_date(fecha_objetivo)
            diff = (objetivo - base).days
            dt_obj = datetime(objetivo.year, objetivo.month, objetivo.day)
            fecha_txt = _formatear_fecha_es(dt_obj, incluir_hora=False)
            if diff > 0:
                semanas, resto = divmod(diff, 7)
                extra = f" ({semanas} semana(s) y {resto} día(s))" if semanas > 0 else ""
                return f"📆 Faltan {diff} día(s){extra} para el {fecha_txt}."
            if diff == 0:
                return f"📆 ¡Es hoy! ({fecha_txt})."
            return f"📆 El {fecha_txt} ya pasó hace {abs(diff)} día(s)."

        if op in ("sumar_dias", "sumar", "restar_dias"):
            nueva = base + timedelta(days=int(dias))
            dt_nueva = datetime(nueva.year, nueva.month, nueva.day)
            sentido = "después" if dias >= 0 else "antes"
            return (
                f"📆 {abs(int(dias))} día(s) {sentido} de {base.isoformat()} será el "
                f"{_formatear_fecha_es(dt_nueva, incluir_hora=False)} ({nueva.isoformat()})."
            )

        if op in ("diferencia", "entre"):
            if not fecha_objetivo.strip():
                return "Debes indicar `fecha_objetivo` en formato YYYY-MM-DD."
            objetivo = parse_date(fecha_objetivo)
            diff = abs((objetivo - base).days)
            return f"📆 Entre {base.isoformat()} y {objetivo.isoformat()} hay {diff} día(s) de diferencia."

        return "Operación no válida. Usa 'dias_hasta', 'sumar_dias' o 'diferencia'."
    except Exception as e:
        return f"Error al calcular fechas: {e}"


_MONEDAS_ALIAS = {
    "cop": "COP",
    "peso colombiano": "COP",
    "pesos colombianos": "COP",
    "pesos": "COP",
    "usd": "USD",
    "dolar": "USD",
    "dolares": "USD",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "mxn": "MXN",
    "peso mexicano": "MXN",
    "pesos mexicanos": "MXN",
    "gbp": "GBP",
    "libra": "GBP",
    "libras": "GBP",
    "brl": "BRL",
    "real": "BRL",
    "reales": "BRL",
    "ars": "ARS",
    "peso argentino": "ARS",
    "clp": "CLP",
    "peso chileno": "CLP",
    "pen": "PEN",
    "sol": "PEN",
    "soles": "PEN",
    "jpy": "JPY",
    "yen": "JPY",
    "cad": "CAD",
}


def _normalizar_moneda(codigo: str) -> str:
    clave = _normalizar_texto(codigo)
    return _MONEDAS_ALIAS.get(clave, codigo.strip().upper())


@tool
def convertir_moneda(monto: float, moneda_origen: str, moneda_destino: str) -> str:
    """
    Convierte un monto entre monedas usando tasas de cambio en tiempo real (gratis, sin API key).
    Ideal para presupuestos de viajes y gastos internacionales.

    Parámetros
    ----------
    monto          : Cantidad numérica a convertir (ej. 250).
    moneda_origen  : Código ISO o nombre (ej. 'USD', 'EUR', 'COP', 'dólares').
    moneda_destino : Código ISO o nombre destino (ej. 'COP', 'USD', 'EUR', 'pesos colombianos').
    """
    origen = _normalizar_moneda(moneda_origen)
    destino = _normalizar_moneda(moneda_destino)
    if monto < 0:
        return "El monto debe ser un número positivo."
    if origen == destino:
        return f"💱 {monto:,.2f} {origen} = {monto:,.2f} {destino} (misma moneda)."
    try:
        r = requests.get(f"https://open.er-api.com/v6/latest/{quote(origen)}", timeout=10)
        data = r.json()
        if data.get("result") != "success":
            return f"No se encontraron tasas de cambio para '{origen}'."
        rates = data.get("rates", {})
        if destino not in rates:
            return f"Moneda destino '{destino}' no soportada."
        tasa = rates[destino]
        convertido = monto * tasa
        actualizacion = data.get("time_last_update_utc", "")[:16]
        return (
            f"💱 {monto:,.2f} {origen} = {convertido:,.2f} {destino} "
            f"(tasa: 1 {origen} = {tasa:,.4f} {destino}"
            f"{f', actualizado {actualizacion} UTC' if actualizacion else ''})."
        )
    except Exception as e:
        return f"Error al consultar tasas de cambio: {e}"


# Armo la calculadora con AST en vez de eval() para evitar que ejecute código raro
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


_AEROPUERTOS_IATA = {
    "bogota": "BOG",
    "medellin": "MDE",
    "rionegro": "MDE",
    "cali": "CLO",
    "cartagena": "CTG",
    "santa marta": "SMR",
    "barranquilla": "BAQ",
    "san andres": "ADZ",
    "pereira": "PEI",
    "bucaramanga": "BGA",
    "cucuta": "CUC",
    "ciudad de mexico": "MEX",
    "cdmx": "MEX",
    "mexico": "MEX",
    "cancun": "CUN",
    "guadalajara": "GDL",
    "monterrey": "MTY",
    "lima": "LIM",
    "cusco": "CUZ",
    "quito": "UIO",
    "guayaquil": "GYE",
    "panama": "PTY",
    "san jose": "SJO",
    "buenos aires": "EZE",
    "santiago": "SCL",
    "sao paulo": "GRU",
    "rio de janeiro": "GIG",
    "madrid": "MAD",
    "barcelona": "BCN",
    "londres": "LHR",
    "paris": "CDG",
    "roma": "FCO",
    "amsterdam": "AMS",
    "frankfurt": "FRA",
    "lisboa": "LIS",
    "miami": "MIA",
    "nueva york": "JFK",
    "new york": "JFK",
    "orlando": "MCO",
    "los angeles": "LAX",
    "fort lauderdale": "FLL",
    "houston": "IAH",
    "atlanta": "ATL",
    "toronto": "YYZ",
    "tokio": "HND",
    "dubai": "DXB",
}


# Saco el código IATA de 3 letras si lo tengo mapeado; si no, devuelvo lo que llegó para al menos armar el link
def _resolver_iata(ciudad_o_codigo: str) -> str:
    limpio = ciudad_o_codigo.strip()
    if re.fullmatch(r"[A-Za-z]{3}", limpio):
        return limpio.upper()
    clave = _normalizar_texto(limpio)
    if clave in _AEROPUERTOS_IATA:
        return _AEROPUERTOS_IATA[clave]
    for nombre, iata in _AEROPUERTOS_IATA.items():
        if nombre in clave or clave in nombre:
            return iata
    return limpio.upper()


def _construir_url_google_flights(
    iata_origen: str,
    iata_destino: str,
    fecha_ida: str,
    fecha_vuelta: str = "",
    moneda: str = "COP",
) -> str:
    consulta = f"Flights from {iata_origen} to {iata_destino} on {fecha_ida}"
    if fecha_vuelta:
        consulta += f" through {fecha_vuelta}"
    return (
        "https://www.google.com/travel/flights?"
        f"q={quote(consulta)}&curr={quote(moneda)}&hl=es"
    )


def _formatear_duracion_min(minutos: int | None) -> str:
    if not minutos:
        return "duración N/D"
    h, m = divmod(int(minutos), 60)
    return f"{h}h {m:02d}m"


@tool
def buscar_vuelos(
    origen: str,
    destino: str,
    fecha_ida: str,
    fecha_vuelta: str = "",
    moneda: str = "COP",
) -> str:
    """
    Busca vuelos y precios entre dos ciudades/aeropuertos.
    Si SERPAPI_KEY está configurada devuelve vuelos y precios reales de Google Flights;
    si no, genera un enlace directo prellenado a Google Flights para ver precios al instante.

    Parámetros
    ----------
    origen       : Ciudad o código IATA de salida (ej. 'Medellín', 'Bogotá', 'MDE').
    destino      : Ciudad o código IATA de llegada (ej. 'Madrid', 'Cancún', 'MIA').
    fecha_ida    : Fecha de ida en formato YYYY-MM-DD (ej. '2026-12-20').
    fecha_vuelta : Fecha de regreso opcional en formato YYYY-MM-DD (si se omite busca solo ida).
    moneda       : Moneda para precios (ej. 'COP', 'USD', 'EUR'). Por defecto 'COP'.
    """
    try:
        datetime.strptime(fecha_ida.strip(), "%Y-%m-%d")
        if fecha_vuelta.strip():
            datetime.strptime(fecha_vuelta.strip(), "%Y-%m-%d")
    except ValueError:
        return "Formato de fecha inválido. Usa YYYY-MM-DD, por ejemplo '2026-12-20'."

    iata_orig = _resolver_iata(origen)
    iata_dest = _resolver_iata(destino)
    curr = _normalizar_moneda(moneda or "COP")
    ida = fecha_ida.strip()
    vuelta = fecha_vuelta.strip()
    url_flights = _construir_url_google_flights(iata_orig, iata_dest, ida, vuelta, curr)

    key = os.getenv("SERPAPI_KEY", "").strip()
    if key and "TU_CLAVE" not in key and len(iata_orig) == 3 and len(iata_dest) == 3:
        try:
            params = {
                "engine": "google_flights",
                "departure_id": iata_orig,
                "arrival_id": iata_dest,
                "outbound_date": ida,
                "currency": curr,
                "hl": "es",
                "api_key": key,
            }
            if vuelta:
                params["return_date"] = vuelta
                params["type"] = "1"
            else:
                params["type"] = "2"

            r = requests.get("https://serpapi.com/search.json", params=params, timeout=12)
            data = r.json()
            vuelos = (data.get("best_flights") or data.get("other_flights") or [])[:3]
            if vuelos:
                lineas = [
                    f"✈️ Vuelos encontrados **{iata_orig} → {iata_dest}** "
                    f"(ida: {ida}{f', vuelta: {vuelta}' if vuelta else ', solo ida'}):"
                ]
                for idx, v in enumerate(vuelos, 1):
                    segmentos = v.get("flights") or []
                    aerolinea = segmentos[0].get("airline", "Aerolínea") if segmentos else "Aerolínea"
                    salida = segmentos[0].get("departure_airport", {}).get("time", "") if segmentos else ""
                    llegada = segmentos[-1].get("arrival_airport", {}).get("time", "") if segmentos else ""
                    escalas = max(len(segmentos) - 1, 0)
                    escala_txt = "directo" if escalas == 0 else f"{escalas} escala(s)"
                    dur = _formatear_duracion_min(v.get("total_duration"))
                    precio = v.get("price")
                    precio_txt = f"{precio:,.0f} {curr}" if isinstance(precio, (int, float)) else "Consultar precio"
                    horario = f"{salida} → {llegada}" if salida and llegada else ""
                    lineas.append(
                        f"{idx}. **{aerolinea}** — {precio_txt} ({escala_txt}, {dur}"
                        f"{f', {horario}' if horario else ''})"
                    )
                lineas.append(f"\n🔗 Ver y reservar en Google Flights: {url_flights}")
                return "\n".join(lineas)
        except Exception:
            pass

    tipo_txt = f"ida {ida} y vuelta {vuelta}" if vuelta else f"solo ida el {ida}"
    return (
        f"✈️ Búsqueda preparada para **{iata_orig} → {iata_dest}** ({tipo_txt}, precios en {curr}).\n"
        f"Abre este enlace directo en Google Flights para ver aerolíneas y precios actualizados en tiempo real:\n"
        f"{url_flights}"
    )


# Wikipedia y Wikivoyage bloquean peticiones sin User-Agent propio, por eso mando este
_WIKIMEDIA_HEADERS = {
    "User-Agent": "CopilotoAgendaViajes/1.2 (Educational AI Agent Project; https://github.com/Jhonatanfz/agente)"
}


def _extraer_secciones_wikivoyage(texto: str) -> list[str]:
    objetivos = ("ver", "que ver", "hacer", "que hacer", "actividades", "atractivos", "que visitar")
    bloques = re.split(r"\n(==+\s*[^=\n]+\s*==+)\n", "\n" + texto)
    capturando = False
    nivel_captura = 2
    fragmentos: list[str] = []

    i = 1
    while i < len(bloques):
        encabezado = bloques[i].strip()
        cuerpo = bloques[i + 1].strip() if i + 1 < len(bloques) else ""
        i += 2

        nivel = len(encabezado) - len(encabezado.lstrip("="))
        titulo_limpio = _normalizar_texto(encabezado.strip("= "))

        if any(titulo_limpio == obj or titulo_limpio.startswith(obj + " ") for obj in objetivos):
            capturando = True
            nivel_captura = nivel
            if cuerpo:
                fragmentos.append(f"**{encabezado.strip('= ')}**\n{cuerpo}")
            continue

        if capturando:
            if nivel <= nivel_captura:
                capturando = False
            elif cuerpo:
                fragmentos.append(f"**{encabezado.strip('= ')}**: {cuerpo}")

    return fragmentos


def _consultar_wikivoyage(ciudad: str) -> str | None:
    try:
        search = requests.get(
            "https://es.wikivoyage.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": ciudad,
                "srlimit": 1,
                "format": "json",
            },
            headers=_WIKIMEDIA_HEADERS,
            timeout=10,
        )
        resultados = (search.json().get("query", {}).get("search") or [])
        if not resultados:
            return None
        titulo = resultados[0].get("title")
        if not titulo:
            return None

        page_resp = requests.get(
            "https://es.wikivoyage.org/w/api.php",
            params={
                "action": "query",
                "titles": titulo,
                "prop": "extracts|info",
                "inprop": "url",
                "explaintext": 1,
                "redirects": 1,
                "format": "json",
            },
            headers=_WIKIMEDIA_HEADERS,
            timeout=10,
        )
        pages = page_resp.json().get("query", {}).get("pages", {})
        pagina = next(iter(pages.values()), {})
        extracto = (pagina.get("extract") or "").strip()
        url = pagina.get("fullurl") or f"https://es.wikivoyage.org/wiki/{quote(titulo.replace(' ', '_'))}"
        if not extracto:
            return None

        secciones = _extraer_secciones_wikivoyage(extracto)
        contenido = "\n\n".join(secciones).strip() if secciones else extracto[:1000]
        if len(contenido) > 1400:
            contenido = contenido[:1400].rsplit(" ", 1)[0] + "..."

        return (
            f"🗺️ Guía de actividades y sitios recomendados en **{titulo}** (Wikivoyage):\n\n"
            f"{contenido}\n\n"
            f"🔗 Guía completa: {url}"
        )
    except Exception:
        return None


def _consultar_wikipedia_geosearch(ciudad: str) -> str | None:
    try:
        geo = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": ciudad, "count": 1, "language": "es"},
            timeout=10,
        )
        results = geo.json().get("results") or []
        if not results:
            return None
        lugar = results[0]
        lat, lon = lugar["latitude"], lugar["longitude"]
        nombre = lugar.get("name", ciudad)
        pais = lugar.get("country", "")
        etiqueta = f"{nombre}, {pais}" if pais else nombre

        wp = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "geosearch",
                "ggscoord": f"{lat}|{lon}",
                "ggsradius": 10000,
                "ggslimit": 15,
                "prop": "description|info",
                "inprop": "url",
                "format": "json",
            },
            headers=_WIKIMEDIA_HEADERS,
            timeout=10,
        )
        pages = list(wp.json().get("query", {}).get("pages", {}).values())
        if not pages:
            return None

        pistas_turismo = (
            "museo", "parque", "plaza", "playa", "catedral", "castillo", "teatro",
            "jardin", "mirador", "monumento", "iglesia", "basilica", "mercado",
            "centro historico", "palacio", "puente", "laguna", "reserva", "zona arqueologica",
        )

        def puntaje(p: dict) -> int:
            txt = _normalizar_texto(f"{p.get('title', '')} {p.get('description', '')}")
            score = 2 if p.get("description") else 0
            if any(k in txt for k in pistas_turismo):
                score += 5
            return score

        pages.sort(key=puntaje, reverse=True)
        seleccion = pages[:7]
        lineas = [f"🗺️ Lugares de interés cercanos a **{etiqueta}** (Wikipedia):"]
        for p in seleccion:
            t = p.get("title", "Lugar")
            desc = p.get("description", "")
            url = p.get("fullurl", "")
            detalle = f" — {desc}" if desc else ""
            enlace = f" ({url})" if url else ""
            lineas.append(f"• **{t}**{detalle}{enlace}")
        return "\n".join(lineas)
    except Exception:
        return None


@tool
def consultar_actividades_destino(ciudad: str, interes: str = "") -> str:
    """
    Consulta lugares turísticos, planes y actividades interesantes para hacer en una ciudad o destino de viaje.
    Usa fuentes públicas gratuitas (Wikivoyage en español y Wikipedia Geosearch, sin API key).

    Parámetros
    ----------
    ciudad  : Ciudad o destino a explorar (ej. 'Medellín', 'Cancún', 'Cartagena', 'Madrid').
    interes : Enfoque opcional del usuario (ej. 'gastronomía', 'naturaleza', 'cultura', 'familia').
    """
    destino = (ciudad or CIUDAD_DEFAULT).strip()
    resultado = _consultar_wikivoyage(destino) or _consultar_wikipedia_geosearch(destino)
    if resultado:
        if interes.strip():
            return f"Enfoque solicitado: {interes.strip()}.\n\n{resultado}"
        return resultado

    url_busqueda = f"https://es.wikivoyage.org/wiki/Special:Search?search={quote(destino)}"
    return (
        f"No encontré una guía detallada para '{destino}' en este momento, pero puedes explorar opciones aquí: "
        f"{url_busqueda}"
    )


@tool
def calculadora(expresion: str) -> str:
    """Evalúa expresiones matemáticas de forma segura para presupuestos, cuentas compartidas o cálculos rápidos."""
    try:
        arbol = ast.parse(expresion.strip(), mode="eval")
        resultado = _evaluar_nodo_ast(arbol)
        return f"{expresion} = {resultado}"
    except Exception as e:
        return f"Error en cálculo: {e}"


# AGENTE 1 - CALENDARIO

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

    return f"[CALENDAR_URL]{url}[/CALENDAR_URL]"


TOOLS_CALENDARIO = [crear_evento_google, fecha_hora_actual]


# AGENTE 2 - CONSEJERO

PROMPT_CONSEJERO = f"""Eres un copiloto amigable y conversacional especializado en agenda, reuniones y viajes.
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

TOOLS_GENERAL = [
    fecha_hora_actual,
    consultar_clima,
    convertir_zona_horaria,
    calcular_fechas,
    convertir_moneda,
    buscar_vuelos,
    consultar_actividades_destino,
    calculadora,
]

PROMPT_GENERAL = f"""Eres {NOMBRE_AGENTE}, un {ROL_AGENTE}.
Responde siempre en español con un tono claro, amigable y práctico.

## Uso de herramientas
- Si el usuario pregunta por el clima de una ciudad, usa `consultar_clima` pasando el nombre exacto de la ciudad.
- Si pregunta por diferencias de horario entre ciudades o países, usa `convertir_zona_horaria`.
- Si pregunta cuántos días faltan para una fecha o qué fecha será en N días, usa `calcular_fechas` (y `fecha_hora_actual` si necesitas saber la fecha de hoy primero).
- Si pregunta por conversiones de dinero o presupuestos en otra divisa, usa `convertir_moneda`.
- Si pide buscar vuelos, pasajes, tiquetes o precios de avión, usa `buscar_vuelos` (si el usuario dice fechas relativas como 'el próximo viernes', consulta primero `fecha_hora_actual` para pasar `YYYY-MM-DD`) e incluye siempre el enlace de Google Flights que devuelva la herramienta.
- Si pregunta qué actividades, planes, sitios turísticos o cosas interesantes hay para hacer o ver en un destino, usa `consultar_actividades_destino` pasando la ciudad (y el interés si lo mencionó).
- Si necesita cálculos matemáticos o dividir gastos, usa `calculadora`.
- Usa el historial de conversación cuando el usuario haga referencia a una reunión, viaje o dato mencionado antes.
"""

MAX_HISTORIAL_MENSAJES = 20


def _extraer_info_url(url: str) -> dict:
    # Saco título, fecha y lugar de la URL que armó el agente 1 para pasárselos limpios al consejero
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
            fecha_legible = _formatear_fecha_es(dt, incluir_hora=True)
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


def _extraer_herramientas(intermediate_steps: list | None) -> list[str]:
    nombres = []
    for paso in intermediate_steps or []:
        if isinstance(paso, tuple) and len(paso) >= 1:
            accion = paso[0]
            tool_name = getattr(accion, "tool", None)
            if tool_name and tool_name not in nombres:
                nombres.append(tool_name)
    return nombres


# PIPELINE MULTI-AGENTE

class AgentService:
    def __init__(self):
        self._historiales: dict[str, ChatMessageHistory] = {}
        self._proveedor = os.getenv("LLM_PROVIDER", "groq").strip().lower()
        self._modelo = (
            os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
            if self._proveedor == "groq"
            else os.getenv("OLLAMA_MODEL", "llama3.2").strip()
        )

        # Los dejo en None y los creo solo cuando llegan mensajes; así /health no falla
        # si todavía no he configurado la API key y el arranque en frío no se frena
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
                PROMPT_GENERAL, TOOLS_GENERAL, return_intermediate_steps=True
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
                # Corto mensajes viejos muy largos (ej. itinerarios) para no quemar tokens de más
                if len(content) > 2500:
                    content = content[:2500] + "..."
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
        norm = _normalizar_texto(mensaje)

        # Primero reviso si me pidieron explícitamente agendar algo
        verbos_explicitos = [
            "agendar", "agenda ", "agendame", "crear evento", "crea un evento",
            "crea evento", "anade un evento", "anadir evento", "anademe",
            "programar", "programame", "recordatorio", "recuerdame",
            "pon en mi calendario", "agregar al calendario", "agrega al calendario",
            "en el calendario", "google calendar",
        ]
        if any(v in norm for v in verbos_explicitos):
            return True

        # Si es solo una consulta (clima, vuelos, horas, divisas, etc.) corto acá
        # para que no dispare un evento solo porque mencionaron "reunión" o "viaje"
        consultas_no_evento = [
            "que hora", "a que hora equivale", "diferencia horaria", "zona horaria",
            "cuantos dias", "cuanto falta", "faltan para", "que fecha sera",
            "clima", "temperatura", "llovera", "pronostico",
            "cuanto son", "cuanto es", "convertir", "conversion", "dolares", "euros", "pesos",
            "calcula", "divide", "porcentaje",
            "vuelos", "busca vuelo", "buscar vuelo", "pasajes", "tiquetes", "boletos",
            "precio de vuelo", "precios de vuelo", "cuanto cuesta volar", "cotizar vuelo",
            "que hacer", "actividades", "que ver", "que visitar", "sitios turisticos",
            "lugares turisticos", "planes en", "atractivos",
        ]
        if any(c in norm for c in consultas_no_evento):
            return False

        # Si no usó verbo de agendar pero mezcló fecha/hora con una actividad, asumo que quiere agendarlo
        tiene_referencia_tiempo = bool(re.search(
            r"\b(manana|hoy|pasado manana|lunes|martes|miercoles|jueves|viernes|sabado|domingo|"
            r"a las \d{1,2}|\d{1,2}\s*(am|pm)|\d{1,2}:\d{2})\b",
            norm,
        ))
        palabras_actividad = [
            "reunion", "meeting", "cita", "evento", "partido", "vuelo", "viaje",
            "cena", "almuerzo", "clase", "examen", "parcial", "entrega",
            "entrevista", "llamada", "consulta", "medico", "dentista", "voy a", "tengo un", "tengo una",
        ]
        if tiene_referencia_tiempo and any(a in norm for a in palabras_actividad):
            return True

        return False

    def chat(
        self,
        mensaje: str,
        session_id: str = "default",
        historial_externo: list[dict] | None = None,
    ) -> dict:
        # Aquí decido si lo mando al flujo de eventos o al chat normal, y mido cuánto se demora
        inicio = time.perf_counter()
        historial = self._obtener_historial(session_id)

        if self._es_solicitud_evento(mensaje):
            resultado = self._pipeline_evento(mensaje, historial)
        else:
            mensajes_previos = self._construir_mensajes_historial(session_id, historial_externo)
            resultado = self._chat_general(mensaje, historial, mensajes_previos)

        resultado["tiempo_ms"] = int((time.perf_counter() - inicio) * 1000)
        return resultado

    def _pipeline_evento(self, mensaje: str, historial: ChatMessageHistory) -> dict:
        instruccion_calendario = (
            f"Crea un evento de Google Calendar con esta información: {mensaje}\n"
            f"Llama a crear_evento_google y devuelve solo la URL."
        )
        resultado_cal = self._get_executor_calendario().invoke({
            "input":     instruccion_calendario,
            "historial": [],
        })
        output_calendario = resultado_cal["output"].strip()
        herramientas = _extraer_herramientas(resultado_cal.get("intermediate_steps"))

        # Busco la URL primero directo en la salida de la tool porque a veces el LLM la recorta o le cambia caracteres
        url_evento = None
        for _action, obs in reversed(resultado_cal.get("intermediate_steps", [])):
            if isinstance(obs, str):
                m_tag = re.search(r"\[CALENDAR_URL\](https://calendar\.google\.com\S+?)\[/CALENDAR_URL\]", obs)
                if m_tag:
                    url_evento = m_tag.group(1).strip()
                    break

        if not url_evento:
            match = re.search(r"https://calendar\.google\.com\S+", output_calendario)
            url_evento = match.group(0).strip().rstrip(".,;)]") if match else None

        if not url_evento:
            self._guardar_en_historial(historial, mensaje, output_calendario)
            return {
                "respuesta": output_calendario,
                "calendar_url": None,
                "flujo": "multi_agente",
                "agentes_usados": ["Agente Calendario"],
                "herramientas_usadas": herramientas,
            }

        info   = _extraer_info_url(url_evento)
        ciudad = info["ubicacion"] or CIUDAD_DEFAULT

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
        for h in _extraer_herramientas(resultado_consejero.get("intermediate_steps")):
            if h not in herramientas:
                herramientas.append(h)

        texto_consejero = resultado_consejero["output"]
        # Por si el consejero se queda sin iteraciones y me bota el error interno de LangChain, armo una respuesta simple
        if not texto_consejero or "Agent stopped due to max iterations" in texto_consejero:
            lugar = f" en {info['ubicacion']}" if info["ubicacion"] else ""
            texto_consejero = (
                f"¡Listo! Ya preparé tu evento **{info['titulo']}** para el {info['fecha']}{lugar}. "
                "Haz clic en el botón de abajo para agregarlo a tu Google Calendar."
            )

        self._guardar_en_historial(historial, mensaje, texto_consejero)

        return {
            "respuesta": texto_consejero,
            "calendar_url": url_evento,
            "flujo": "multi_agente",
            "agentes_usados": ["Agente Calendario", "Agente Consejero"],
            "herramientas_usadas": herramientas,
        }

    def _chat_general(
        self,
        mensaje: str,
        historial: ChatMessageHistory,
        mensajes_previos: list,
    ) -> dict:
        resultado = self._get_executor_general().invoke({
            "input": mensaje,
            "historial": mensajes_previos,
        })
        respuesta = resultado["output"]
        herramientas = _extraer_herramientas(resultado.get("intermediate_steps"))
        self._guardar_en_historial(historial, mensaje, respuesta)
        return {
            "respuesta": respuesta,
            "calendar_url": None,
            "flujo": "chat_general",
            "agentes_usados": ["Copiloto General"],
            "herramientas_usadas": herramientas,
        }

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
