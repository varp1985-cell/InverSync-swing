import hmac
import html
import importlib
import inspect
import math
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import requests
import streamlit as st
from engine.alpaca_broker import AlpacaPaperBroker
from engine.journal import (
    calcular_metricas_bitacora,
    construir_bitacora_trades,
    procesar_curva_equity,
)
import engine.risk_budget as _risk_mod
import engine.signals_1d as _signals_mod
from engine.swingfolio import (
    calcular_liquidez_20d,
    descargar_velas_1d,
    obtener_mapa_sectores,
    obtener_tickers_base,
)
from engine.timemachine import ejecutar_time_machine_1d
from ui.theme import (
    aplicar_layout_plotly_oscuro,
    aplicar_tema_institucional,
    badge_html,
    render_cabecera_ejecutiva,
)

# Recarga en caliente si Streamlit Cloud mantenía en memoria una versión previa de signals_1d
if not hasattr(_signals_mod, "evaluar_regimen_mercado"):
    _signals_mod = importlib.reload(_signals_mod)

calcular_indicadores_1d = _signals_mod.calcular_indicadores_1d
escanear_swingfolio = _signals_mod.escanear_swingfolio
evaluar_activo_1d = _signals_mod.evaluar_activo_1d
evaluar_regimen_mercado = _signals_mod.evaluar_regimen_mercado

# Recarga en caliente si Streamlit Cloud mantenía en memoria una versión previa de risk_budget
if (
    not hasattr(_risk_mod, "contar_sesiones_nyse")
    or "earnings_info" not in inspect.signature(_risk_mod.evaluar_orden_swing).parameters
):
    _risk_mod = importlib.reload(_risk_mod)

evaluar_orden_swing = _risk_mod.evaluar_orden_swing
_RISK_SOPORTA_EARNINGS = (
    hasattr(_risk_mod, "contar_sesiones_nyse")
    and hasattr(_risk_mod, "hoy_mercado_ny")
    and "earnings_info" in inspect.signature(evaluar_orden_swing).parameters
)

# Estaciones principales del menú de navegación
ESTACIONES_NAV: List[Tuple[str, str]] = [
    ("radar", "01 · Radar y Buscador"),
    ("analisis", "02 · Análisis y Ejecución"),
    ("seguimiento", "03 · Seguimiento en Vivo"),
    ("bitacora", "04 · Bitácora y Replay"),
    ("metodologia", "05 · Metodología"),
]

# Directorio corporativo del Swingfolio 30 y acciones frecuentes en EE. UU.
NOMBRES_EMPRESAS_BASE: Dict[str, str] = {
    "NVDA": "NVIDIA Corp.",
    "AAPL": "Apple Inc.",
    "INTC": "Intel Corp.",
    "MSFT": "Microsoft Corp.",
    "ORCL": "Oracle Corp.",
    "CRM": "Salesforce Inc.",
    "GOOGL": "Alphabet Inc.",
    "META": "Meta Platforms",
    "NFLX": "Netflix Inc.",
    "AMZN": "Amazon.com Inc.",
    "TSLA": "Tesla Inc.",
    "MCD": "McDonald's Corp.",
    "WMT": "Walmart Inc.",
    "PG": "Procter & Gamble",
    "KO": "Coca-Cola Co.",
    "JPM": "JPMorgan Chase",
    "BAC": "Bank of America",
    "V": "Visa Inc.",
    "UNH": "UnitedHealth Group",
    "LLY": "Eli Lilly & Co.",
    "JNJ": "Johnson & Johnson",
    "XOM": "Exxon Mobil Corp.",
    "CVX": "Chevron Corp.",
    "COP": "ConocoPhillips",
    "CAT": "Caterpillar Inc.",
    "GE": "GE Aerospace",
    "HON": "Honeywell Intl.",
    "FCX": "Freeport-McMoRan",
    "NEE": "NextEra Energy",
    "AMT": "American Tower",
    "TTWO": "Take-Two Interactive",
    "AMD": "Advanced Micro Devices",
    "AVGO": "Broadcom Inc.",
    "DIS": "Walt Disney Co.",
    "UBER": "Uber Technologies",
    "PLTR": "Palantir Technologies",
    "COST": "Costco Wholesale",
    "HD": "Home Depot Inc.",
    "PEP": "PepsiCo Inc.",
    "SPY": "SPDR S&P 500 ETF",
}

st.set_page_config(
    page_title="InverSync | Swing Engine",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)
aplicar_tema_institucional()


def compactar_html(raw_html: str) -> str:
    """Quita sangrías >=4 espacios y líneas vacías para evitar bloques de código en Markdown."""
    return "\n".join(ln.strip() for ln in str(raw_html).splitlines() if ln.strip())


def md_html(raw_html: str) -> None:
    """Renderiza HTML en Streamlit en formato compacto."""
    st.markdown(compactar_html(raw_html), unsafe_allow_html=True)


def inyectar_estilos_navegacion_pro() -> None:
    """
    Jerarquía cromática institucional:
    - Navegación principal (5 botones sólidos): Azul Cobalto (#2563EB) activo / Pizarra (#161D2E) inactivo.
    - Botones de acción operativa: Verde institucional (#1D8A7E -> #14695F).
    """
    md_html(
        """
        <style>
        /* 1. Botones primarios de acción operativa (Escáner, Viabilidad, Envío a Alpaca) */
        button[kind="primary"],
        button[data-testid="stBaseButton-primary"] {
            background: linear-gradient(135deg, #1D8A7E 0%, #14695F 100%) !important;
            border: 1px solid #26A69A !important;
            color: #FFFFFF !important;
            font-weight: 700 !important;
        }
        button[kind="primary"]:hover,
        button[data-testid="stBaseButton-primary"]:hover {
            background: linear-gradient(135deg, #24A193 0%, #197D72 100%) !important;
            border-color: #34D399 !important;
        }

        /* 2. Marco contenedor de la Barra de 5 Botones Sólidos */
        .st-key-inv_nav_shell,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div,
        div.element-container:has(#inv-nav-marker) + div {
            background: #0F1522 !important;
            border: 1px solid #26334D !important;
            border-radius: 12px !important;
            padding: 9px 11px !important;
            margin: 4px 0 16px 0 !important;
            box-shadow: 0 6px 18px rgba(0, 0, 0, 0.36) !important;
        }

        /* 3. Geometría y tipografía de los 5 botones de navegación */
        .st-key-nav_btn_radar button,
        .st-key-nav_btn_analisis button,
        .st-key-nav_btn_seguimiento button,
        .st-key-nav_btn_bitacora button,
        .st-key-nav_btn_metodologia button,
        .st-key-inv_nav_shell button,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button,
        div.element-container:has(#inv-nav-marker) + div button {
            min-height: 46px !important;
            border-radius: 9px !important;
            padding: 8px 10px !important;
            transition: all 0.16s ease-in-out !important;
        }
        .st-key-nav_btn_radar button p,
        .st-key-nav_btn_analisis button p,
        .st-key-nav_btn_seguimiento button p,
        .st-key-nav_btn_bitacora button p,
        .st-key-nav_btn_metodologia button p,
        .st-key-inv_nav_shell button p,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button p,
        div.element-container:has(#inv-nav-marker) + div button p {
            font-size: 14px !important;
            font-weight: 700 !important;
            letter-spacing: 0.01em !important;
            line-height: 1.25 !important;
        }

        /* 4. Estaciones inactivas: bloque pizarra oscuro con realce azul al pasar el cursor */
        .st-key-nav_btn_radar button[kind="secondary"],
        .st-key-nav_btn_analisis button[kind="secondary"],
        .st-key-nav_btn_seguimiento button[kind="secondary"],
        .st-key-nav_btn_bitacora button[kind="secondary"],
        .st-key-nav_btn_metodologia button[kind="secondary"],
        .st-key-nav_btn_radar button[data-testid="stBaseButton-secondary"],
        .st-key-nav_btn_analisis button[data-testid="stBaseButton-secondary"],
        .st-key-nav_btn_seguimiento button[data-testid="stBaseButton-secondary"],
        .st-key-nav_btn_bitacora button[data-testid="stBaseButton-secondary"],
        .st-key-nav_btn_metodologia button[data-testid="stBaseButton-secondary"],
        .st-key-inv_nav_shell button[kind="secondary"],
        .st-key-inv_nav_shell button[data-testid="stBaseButton-secondary"],
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[kind="secondary"],
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[data-testid="stBaseButton-secondary"],
        div.element-container:has(#inv-nav-marker) + div button[kind="secondary"] {
            background: #161D2E !important;
            border: 1px solid #2B3852 !important;
            color: #B8C4D9 !important;
        }
        .st-key-nav_btn_radar button[kind="secondary"]:hover,
        .st-key-nav_btn_analisis button[kind="secondary"]:hover,
        .st-key-nav_btn_seguimiento button[kind="secondary"]:hover,
        .st-key-nav_btn_bitacora button[kind="secondary"]:hover,
        .st-key-nav_btn_metodologia button[kind="secondary"]:hover,
        .st-key-nav_btn_radar button[data-testid="stBaseButton-secondary"]:hover,
        .st-key-nav_btn_analisis button[data-testid="stBaseButton-secondary"]:hover,
        .st-key-nav_btn_seguimiento button[data-testid="stBaseButton-secondary"]:hover,
        .st-key-nav_btn_bitacora button[data-testid="stBaseButton-secondary"]:hover,
        .st-key-nav_btn_metodologia button[data-testid="stBaseButton-secondary"]:hover,
        .st-key-inv_nav_shell button[kind="secondary"]:hover,
        .st-key-inv_nav_shell button[data-testid="stBaseButton-secondary"]:hover,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[kind="secondary"]:hover,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[data-testid="stBaseButton-secondary"]:hover,
        div.element-container:has(#inv-nav-marker) + div button[kind="secondary"]:hover {
            background: #1F2A42 !important;
            border-color: #3B82F6 !important;
            color: #FFFFFF !important;
        }

        /* 5. Estación activa: Azul Cobalto Institucional (#2563EB) */
        .st-key-nav_btn_radar button[kind="primary"],
        .st-key-nav_btn_analisis button[kind="primary"],
        .st-key-nav_btn_seguimiento button[kind="primary"],
        .st-key-nav_btn_bitacora button[kind="primary"],
        .st-key-nav_btn_metodologia button[kind="primary"],
        .st-key-nav_btn_radar button[data-testid="stBaseButton-primary"],
        .st-key-nav_btn_analisis button[data-testid="stBaseButton-primary"],
        .st-key-nav_btn_seguimiento button[data-testid="stBaseButton-primary"],
        .st-key-nav_btn_bitacora button[data-testid="stBaseButton-primary"],
        .st-key-nav_btn_metodologia button[data-testid="stBaseButton-primary"],
        .st-key-inv_nav_shell button[kind="primary"],
        .st-key-inv_nav_shell button[data-testid="stBaseButton-primary"],
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[kind="primary"],
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[data-testid="stBaseButton-primary"],
        div.element-container:has(#inv-nav-marker) + div button[kind="primary"] {
            background: linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%) !important;
            border: 1.5px solid #60A5FA !important;
            color: #FFFFFF !important;
            box-shadow: 0 4px 15px rgba(37, 99, 235, 0.40) !important;
        }
        .st-key-nav_btn_radar button[kind="primary"]:hover,
        .st-key-nav_btn_analisis button[kind="primary"]:hover,
        .st-key-nav_btn_seguimiento button[kind="primary"]:hover,
        .st-key-nav_btn_bitacora button[kind="primary"]:hover,
        .st-key-nav_btn_metodologia button[kind="primary"]:hover,
        .st-key-nav_btn_radar button[data-testid="stBaseButton-primary"]:hover,
        .st-key-nav_btn_analisis button[data-testid="stBaseButton-primary"]:hover,
        .st-key-nav_btn_seguimiento button[data-testid="stBaseButton-primary"]:hover,
        .st-key-nav_btn_bitacora button[data-testid="stBaseButton-primary"]:hover,
        .st-key-nav_btn_metodologia button[data-testid="stBaseButton-primary"]:hover,
        .st-key-inv_nav_shell button[kind="primary"]:hover,
        .st-key-inv_nav_shell button[data-testid="stBaseButton-primary"]:hover,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[kind="primary"]:hover,
        div[data-testid="stElementContainer"]:has(#inv-nav-marker) + div button[data-testid="stBaseButton-primary"]:hover,
        div.element-container:has(#inv-nav-marker) + div button[kind="primary"]:hover {
            background: linear-gradient(135deg, #3B82F6 0%, #2563EB 100%) !important;
            border-color: #93C5FD !important;
        }
        </style>
        """
    )


inyectar_estilos_navegacion_pro()


def cambiar_estacion(clave_estacion: str, ticker_destino: Optional[str] = None) -> None:
    """Cambia la estación activa de inmediato en un único ciclo de renderizado."""
    st.session_state["estacion_activa"] = clave_estacion
    if ticker_destino:
        st.session_state["ticker_activo"] = ticker_destino


def render_barra_navegacion_botones() -> str:
    """Dibuja el menú principal como 5 botones sólidos a ancho completo y devuelve la clave activa."""
    claves_validas = {k for k, _ in ESTACIONES_NAV}
    actual = str(st.session_state.get("estacion_activa", "radar"))
    if actual not in claves_validas:
        actual = "radar"
        st.session_state["estacion_activa"] = actual

    soporta_key_container = "key" in inspect.signature(st.container).parameters

    def _dibujar_fila_botones() -> None:
        cols_nav = st.columns(len(ESTACIONES_NAV), gap="small")
        for idx, (clave, etiqueta) in enumerate(ESTACIONES_NAV):
            es_activa = clave == actual
            with cols_nav[idx]:
                st.button(
                    etiqueta,
                    key=f"nav_btn_{clave}",
                    type="primary" if es_activa else "secondary",
                    use_container_width=True,
                    on_click=cambiar_estacion,
                    args=(clave,),
                )

    if soporta_key_container:
        with st.container(key="inv_nav_shell"):
            _dibujar_fila_botones()
    else:
        md_html('<div id="inv-nav-marker" style="display:none;"></div>')
        _dibujar_fila_botones()

    return str(st.session_state.get("estacion_activa", actual))


def limpiar_texto_institucional(texto: Any) -> str:
    """Elimina emojis decorativos para mantener etiquetas tipográficas limpias."""
    raw = str(texto or "").strip()
    limpio = re.sub(
        r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u20E3]+",
        "",
        raw,
    )
    return re.sub(r"\s+", " ", limpio).strip()


def obtener_nombre_empresa(ticker: str, activos_manuales: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    """Resuelve el nombre limpio de la empresa desde búsquedas manuales o catálogo base."""
    tk = str(ticker or "").strip().upper()
    if activos_manuales and tk in activos_manuales:
        nom_m = str(activos_manuales[tk].get("nombre") or "").strip()
        if nom_m and nom_m.upper() != tk:
            return nom_m[:28]
    return NOMBRES_EMPRESAS_BASE.get(tk, tk)


def formatear_estado_corto(estado_raw: str, prioridad: int) -> str:
    """Devuelve únicamente la etiqueta corta del estado para evitar cortes en la tabla."""
    txt = str(estado_raw or "").upper()
    if prioridad <= 3 or "GATILLO" in txt or "SEÑAL ACTIVA" in txt:
        return "SEÑAL ACTIVA"
    if prioridad == 4 or "PREPARAC" in txt or "VIGILANCIA" in txt:
        return "EN VIGILANCIA"
    if prioridad == 5 or "VERDE" in txt or "EXTENDIDA" in txt:
        return "ZONA EXTENDIDA"
    if prioridad == 6 or "TENDENCIA" in txt:
        return "EN TENDENCIA"
    return "NEUTRO"


def construir_diagnostico_claro(
    estado_raw: str,
    prioridad: int,
    z_score: float,
    rsi: float,
    dist_stop_pct: float,
    riesgo_accion: float,
    riesgo_presupuesto_1r: float,
) -> str:
    """Traduce la condición técnica a español claro: [Qué hizo el precio hoy] · [Qué hacer]."""
    txt = str(estado_raw or "").upper()
    supera_cupo_1r = (riesgo_presupuesto_1r > 0) and (riesgo_accion > riesgo_presupuesto_1r)
    stop_amplio = dist_stop_pct >= 8.0

    if prioridad <= 3 or "GATILLO" in txt or "SEÑAL ACTIVA" in txt:
        if prioridad == 1 or "DOBLE" in txt:
            if supera_cupo_1r:
                return "Doble confirmación, pero 1 acción supera tu cupo 1R · Verificar en Estación 02"
            if stop_amplio:
                return "Doble confirmación con Stop amplio · Verificar cupo 1R en Estación 02"
            return "Doble confirmación (rebote + tendencia) · Prioridad de análisis"

        if prioridad == 2 or "EMA" in txt:
            if supera_cupo_1r:
                return "Retomó fuerza, pero 1 acción supera tu cupo 1R · Verificar en Estación 02"
            if stop_amplio:
                return "Retomó fuerza, pero exige Stop amplio · Verificar cupo 1R"
            return "Retomó fuerza alcista hoy · Auditar compra en Estación 02"

        # Prioridad 3: Rebote desde zona de descuento estadístico
        if supera_cupo_1r:
            return "Rebotando en piso, pero 1 acción supera tu cupo 1R · Verificar en Estación 02"
        if stop_amplio:
            return "Rebotando desde precio barato con Stop amplio · Verificar cupo 1R"
        return "Rebotando desde precio barato · Auditar rebote en Estación 02"

    if prioridad == 4 or "PREPARAC" in txt or "VIGILANCIA" in txt:
        if z_score <= -1.5:
            return "En zona barata pero aún cayendo · Esperar un día en verde"
        return "A punto de recuperar tendencia · Esperar próximo cierre"

    if prioridad == 5 or "VERDE" in txt or "EXTENDIDA" in txt:
        return "Precio muy estirado a corto plazo · Evitar comprar caro"

    if prioridad == 6 or "TENDENCIA" in txt:
        if rsi >= 70.0:
            return "Subiendo fuerte pero acelerada · Esperar descanso para entrar"
        return "Subiendo con fuerza (ya arrancó) · Esperar descanso para entrar"

    return "Tendencia débil por ahora · Dejar pasar"


def construir_diagnostico_fila(fila: Any, riesgo_presupuesto_1r: float) -> str:
    """Extrae los indicadores de una fila del Radar y devuelve su diagnóstico claro."""
    cierre_v = float(fila.get("Cierre ($)", 0.0) or 0.0)
    stop_v = float(fila.get("Stop Sugerido ($)", 0.0) or 0.0)
    riesgo_acc = max(0.0, round(cierre_v - stop_v, 2))
    return construir_diagnostico_claro(
        estado_raw=str(fila.get("Estado", "")),
        prioridad=int(fila.get("Prioridad", 7)),
        z_score=float(fila.get("Z-Score", 0.0) or 0.0),
        rsi=float(fila.get("RSI 14", 50.0) or 50.0),
        dist_stop_pct=abs(float(fila.get("Dist. Stop (%)", 0.0) or 0.0)),
        riesgo_accion=riesgo_acc,
        riesgo_presupuesto_1r=riesgo_presupuesto_1r,
    )


def variante_badge_prioridad(prioridad: int) -> str:
    """Mapea la prioridad numérica (1-7) a la variante de píldora visual."""
    if prioridad <= 3:
        return "pass"
    if prioridad == 4:
        return "warn"
    if prioridad in (5, 6):
        return "info"
    return "neutral"


def clasificar_estado_check(estado_raw: str) -> Tuple[str, str]:
    """Convierte el estado de una regla de auditoría en (etiqueta, variante CSS)."""
    txt = str(estado_raw or "").upper()
    if "BLOCK" in txt or "RECHAZ" in txt or "FAIL" in txt:
        return "BLOCK", "block"
    if "WARN" in txt or "ALERT" in txt or "PRECAU" in txt:
        return "WARN", "warn"
    return "PASS", "pass"


def clasificar_veredicto_html(veredicto_raw: str) -> str:
    """Devuelve una píldora tipográfica acorde al veredicto del motor."""
    limpio = limpiar_texto_institucional(veredicto_raw)
    up = limpio.upper()
    if "BLOCK" in up or "DESFAVOR" in up or "NEGATIV" in up or "RECHAZ" in up:
        variante = "block"
    elif "ALERT" in up or "WARN" in up or "NEUTR" in up or "MODER" in up:
        variante = "warn"
    else:
        variante = "pass"
    return badge_html(html.escape(limpio), variante)


def render_cuadro_explicativo_senales_html(df_radar: pd.DataFrame, mercado_abierto: bool) -> None:
    """Renderiza debajo de la tabla del Radar la guía visual de los 5 estados del Semáforo 1D y columnas clave."""
    n_activa = int((df_radar["Prioridad"] <= 3).sum()) if not df_radar.empty else 0
    n_vig = int((df_radar["Prioridad"] == 4).sum()) if not df_radar.empty else 0
    n_tend = int((df_radar["Prioridad"] == 6).sum()) if not df_radar.empty else 0
    n_ext = int((df_radar["Prioridad"] == 5).sum()) if not df_radar.empty else 0
    n_neu = int((df_radar["Prioridad"] >= 7).sum()) if not df_radar.empty else 0

    estados_guia = [
        {
            "titulo": "SEÑAL ACTIVA",
            "sub": "Oportunidad lista para auditar",
            "conteo": n_activa,
            "color": "#34D399",
            "bg_pill": "rgba(16, 185, 129, 0.15)",
            "borde": "rgba(52, 211, 153, 0.36)",
            "condicion": "Hoy retomó fuerza alcista superando sus 3 medias móviles o empezó a rebotar desde una zona de precio estadísticamente barato.",
            "accion": "Pasar a 02 · Análisis y Ejecución y auditar su viabilidad estadística.",
        },
        {
            "titulo": "EN VIGILANCIA",
            "sub": "Preparando posible entrada",
            "conteo": n_vig,
            "color": "#FBBF24",
            "bg_pill": "rgba(245, 158, 11, 0.14)",
            "borde": "rgba(251, 191, 36, 0.34)",
            "condicion": "Está muy cerca de recuperar tendencia (a menos de 2%) o ya cayó a zona barata pero todavía no muestra un día de freno comprador.",
            "accion": "No adelantarse; esperar confirmación al próximo cierre diario.",
        },
        {
            "titulo": "EN TENDENCIA",
            "sub": "Subiendo desde días previos",
            "conteo": n_tend,
            "color": "#38BDF8",
            "bg_pill": "rgba(56, 189, 248, 0.14)",
            "borde": "rgba(56, 189, 248, 0.32)",
            "condicion": "Mantiene trayectoria alcista sana sobre sus medias móviles, pero el punto inicial de entrada ya pasó en sesiones anteriores.",
            "accion": "No perseguir arriba; esperar un descanso del precio para entrar.",
        },
        {
            "titulo": "ZONA EXTENDIDA",
            "sub": "Precio muy estirado (+1.5σ)",
            "conteo": n_ext,
            "color": "#C084FC",
            "bg_pill": "rgba(192, 132, 252, 0.14)",
            "borde": "rgba(192, 132, 252, 0.32)",
            "condicion": "Subió demasiado rápido hasta el techo de su canal de 5 meses, quedando expuesta a una pausa o toma de ganancias.",
            "accion": "Evitar compras nuevas para no pagar sobreprecio (filtro Anti-FOMO).",
        },
        {
            "titulo": "NEUTRO",
            "sub": "Tendencia débil sin señal",
            "conteo": n_neu,
            "color": "#8B949E",
            "bg_pill": "rgba(139, 148, 158, 0.13)",
            "borde": "#263042",
            "condicion": "Cotiza debajo de sus medias de referencia y tampoco está lo bastante barata para justificar una búsqueda de rebote.",
            "accion": "Dejar pasar por ahora y reservar capital para mejores candidatas.",
        },
    ]

    tarjetas_html: List[str] = []
    for item in estados_guia:
        lbl_act = "activo" if item["conteo"] == 1 else "activos"
        tarjetas_html.append(
            f'<div style="background:#131926;border:1px solid {item["borde"]};border-top:3px solid {item["color"]};border-radius:10px;padding:13px 14px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">'
            f'<div>'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:6px;">'
            f'<span style="display:inline-block;padding:3px 9px;border-radius:6px;background:{item["bg_pill"]};color:{item["color"]};font-size:11px;font-weight:800;letter-spacing:0.04em;">● {html.escape(item["titulo"])}</span>'
            f'<span class="mono" style="font-size:11px;color:#94A3B8;font-weight:600;">{item["conteo"]} {lbl_act}</span>'
            f'</div>'
            f'<div style="font-size:12.5px;font-weight:700;color:#E6EDF3;margin-bottom:5px;">{html.escape(item["sub"])}</div>'
            f'<div style="font-size:12px;color:#94A3B8;line-height:1.48;">{html.escape(item["condicion"])}</div>'
            f'</div>'
            f'<div style="background:#0E131D;border:1px solid #1E2738;border-radius:7px;padding:8px 10px;font-size:11.5px;color:#CBD5E1;line-height:1.4;">'
            f'<b style="color:{item["color"]};">Acción:</b> {html.escape(item["accion"])}'
            f'</div>'
            f'</div>'
        )

    nota_precios = (
        "Con Nueva York abierto, Precio Actual se actualiza cada 60s vía Alpaca IEX mientras Entrada 1D mantiene fijo el nivel técnico del cierre diario."
        if mercado_abierto
        else "Con Nueva York cerrado, Precio Actual y Entrada 1D coinciden en el último cierre oficial; al abrir la sesión el lunes, Precio Actual fluctuará en vivo para mostrar si el activo sigue en zona de entrada."
    )

    panel = (
        '<div style="margin-top:16px;background:#0F141F;border:1px solid #222C3F;border-radius:12px;padding:16px 18px;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:12px;">'
        '<div style="font-size:14.5px;font-weight:700;color:#F0F6FC;">Guía Rápida · Estados del Semáforo Técnico 1D</div>'
        '<div style="font-size:12px;color:#8B949E;">Para profundizar en cada columna (Riesgo %, RSI, Z-Score), consulta 05 · Metodología</div>'
        '</div>'
        f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;">{"".join(tarjetas_html)}</div>'
        '<div style="margin-top:12px;padding-top:11px;border-top:1px solid #1D2636;display:flex;flex-wrap:wrap;gap:16px;font-size:12px;color:#94A3B8;line-height:1.45;">'
        f'<span><b style="color:#93C5FD;">Precio Actual vs. Entrada 1D:</b> {html.escape(nota_precios)}</span>'
        '<span><b style="color:#6EE7B7;">TP1 (2R):</b> Objetivo automático enviado en tu orden Bracket a Alpaca Paper · <b style="color:#38BDF8;">TP2 (3R):</b> Meta extendida de referencia · <b style="color:#FCA5A5;">Stop Loss (-1R):</b> Salida protegida bajo tu presupuesto por operación.</span>'
        '</div>'
        '</div>'
    )
    md_html(panel)


def render_estacion_metodologia_pro(equity: float, riesgo_pct: float, riesgo_usd: float) -> None:
    """Renderiza la Estación 05 · Metodología con el diccionario completo de la tabla, TP1 (2R) y Monte Carlo."""
    meta_tp1_usd = round(riesgo_usd * 2.0, 2)
    meta_tp2_usd = round(riesgo_usd * 3.0, 2)
    ej_acc_corto = max(1, math.floor(riesgo_usd / 5.0))
    ej_loss_corto = round(ej_acc_corto * 5.0, 2)
    ej_gain_corto = round(ej_acc_corto * 10.0, 2)

    # Cabecera general de la estación educativa
    md_html(
        f"""
        <div style="background:linear-gradient(135deg,#121928 0%,#0E1420 100%);border:1px solid #26334D;border-left:4px solid #2563EB;border-radius:12px;padding:18px 22px;margin-bottom:18px;">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
                <div>
                    <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.07em;color:#60A5FA;margin-bottom:4px;">Manual Operativo y Diccionario Técnico</div>
                    <div style="font-size:20px;font-weight:800;color:#F8FAFC;">Metodología Cuantitativa · InverSync Swing Engine (1D)</div>
                </div>
                {badge_html("VELAS DIARIAS 1D · ORDEN BRACKET GTC", "info")}
            </div>
            <div style="font-size:13.5px;color:#B6C0CE;margin-top:8px;line-height:1.55;">
                Esta terminal combina análisis técnico al cierre diario (<b style="color:#E6EDF3;">1D</b>), validación probabilística mediante <b style="color:#E6EDF3;">Monte Carlo + Backtest de 2 años</b> y control estricto de riesgo por operación (<b style="color:#26A69A;">{riesgo_pct:.2f}% ≈ ${riesgo_usd:,.2f}</b> sobre tu capital actual de <b style="color:#E6EDF3;">${equity:,.2f}</b>) hacia un objetivo automático <b style="color:#6EE7B7;">TP1 (+2.0R)</b> en Alpaca Paper.
            </div>
        </div>
        """
    )

    # ---------------- BLOQUE 01: DICCIONARIO DE LAS 3 MÉTRICAS TÉCNICAS DE LA TABLA ----------------
    md_html(
        """
        <div style="font-size:16px;font-weight:700;color:#F0F6FC;margin:6px 0 10px 0;">
            01 · Cómo Interpretar los Indicadores de la Tabla (Riesgo %, RSI y Z-Score)
        </div>
        """
    )

    md_html(
        f"""
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:14px;margin-bottom:16px;">
            <div style="background:#131926;border:1px solid #2A354B;border-top:3px solid #F87171;border-radius:11px;padding:16px 18px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                <div>
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <span style="font-size:15px;font-weight:800;color:#F8FAFC;">Riesgo % (Distancia al Stop)</span>
                        <span class="mono" style="font-size:11.5px;padding:3px 8px;border-radius:6px;background:rgba(239,68,68,0.14);color:#FCA5A5;font-weight:700;">Ej: -3.14%</span>
                    </div>
                    <div style="font-size:13px;color:#B6C0CE;line-height:1.55;margin-bottom:10px;">
                        Mide qué porcentaje debe caer la acción desde la <b style="color:#93C5FD;">Entrada 1D</b> para tocar el <b style="color:#FCA5A5;">Stop Loss</b> técnico.<br><br>
                        <b style="color:#FDE68A;">Punto clave:</b> ese porcentaje <b>no es lo que pierdes de tu cuenta total</b>. Tu pérdida planeada sigue acotada a tu presupuesto <b style="color:#26A69A;">1R (${riesgo_usd:,.2f})</b> (antes de eventuales deslizamientos o huecos de apertura). El motor usa esta distancia para decidir <b>cuántas acciones enteras</b> comprar.
                    </div>
                </div>
                <div style="background:#0E131D;border:1px solid #1F293D;border-radius:8px;padding:10px 12px;font-size:12px;color:#CBD5E1;line-height:1.5;">
                    <div><b style="color:#34D399;">● -1.5% a -5.0% (Óptimo):</b> Volatilidad controlada; permite comprar más acciones sin exceder 1R.</div>
                    <div style="margin-top:4px;"><b style="color:#FBBF24;">● -5.1% a -8.0% (Moderado):</b> Reduce la cantidad de acciones para mantener fijo el riesgo en USD.</div>
                    <div style="margin-top:4px;"><b style="color:#F87171;">● Más de -8.0% (Amplio):</b> Exige cautela; en acciones caras 1 sola unidad puede superar ${riesgo_usd:,.2f} y bloquear la orden.</div>
                </div>
            </div>

            <div style="background:#131926;border:1px solid #2A354B;border-top:3px solid #38BDF8;border-radius:11px;padding:16px 18px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                <div>
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <span style="font-size:15px;font-weight:800;color:#F8FAFC;">RSI (Termómetro de Fuerza)</span>
                        <span class="mono" style="font-size:11.5px;padding:3px 8px;border-radius:6px;background:rgba(56,189,248,0.14);color:#7DD3FC;font-weight:700;">Escala 0 a 100</span>
                    </div>
                    <div style="font-size:13px;color:#B6C0CE;line-height:1.55;margin-bottom:10px;">
                        El <b>Índice de Fuerza Relativa</b> (14 sesiones) mide la velocidad y magnitud de las subidas frente a las caídas recientes. Actúa como un tacómetro para saber si la acción tiene gasolina para subir o si ya subió demasiado rápido.
                    </div>
                </div>
                <div style="background:#0E131D;border:1px solid #1F293D;border-radius:8px;padding:10px 12px;font-size:12px;color:#CBD5E1;line-height:1.5;">
                    <div><b style="color:#34D399;">● 35.0 o menos (Verde · Sobrevendida):</b> Caída intensa reciente; suele indicar agotamiento vendedor y potencial de rebote.</div>
                    <div style="margin-top:4px;"><b style="color:#E6EDF3;">● 35.1 a 69.9 (Blanco · Zona Sana):</b> Impulso equilibrado; ideal para entradas de continuación sobre medias.</div>
                    <div style="margin-top:4px;"><b style="color:#F87171;">● 70.0 o más (Coral · Sobrecomprada):</b> Euforia de corto plazo; riesgo elevado de pausa o corrección.</div>
                </div>
            </div>

            <div style="background:#131926;border:1px solid #2A354B;border-top:3px solid #C084FC;border-radius:11px;padding:16px 18px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                <div>
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <span style="font-size:15px;font-weight:800;color:#F8FAFC;">Z-Score (Elástico Estadístico)</span>
                        <span class="mono" style="font-size:11.5px;padding:3px 8px;border-radius:6px;background:rgba(192,132,252,0.14);color:#D8B4FE;font-weight:700;">Canal 100 días</span>
                    </div>
                    <div style="font-size:13px;color:#B6C0CE;line-height:1.55;margin-bottom:10px;">
                        Traza la ruta central de los últimos ~5 meses hábiles (<span class="mono">0.00</span>) y mide en desviaciones estándar (<span class="mono">σ</span>) qué tan estirado está el precio hoy hacia abajo (barato) o hacia arriba (caro) respecto a su comportamiento normal.
                    </div>
                </div>
                <div style="background:#0E131D;border:1px solid #1F293D;border-radius:8px;padding:10px 12px;font-size:12px;color:#CBD5E1;line-height:1.5;">
                    <div><b style="color:#34D399;">● -1.50 o menor (Verde · Descuento):</b> Piso estadístico del canal; zona donde buscamos giros al alza para operar rebotes.</div>
                    <div style="margin-top:4px;"><b style="color:#E6EDF3;">● -1.49 a +1.49 (Blanco · Normal):</b> Fluctuación habitual dentro del canal de regresión.</div>
                    <div style="margin-top:4px;"><b style="color:#C084FC;">● +1.50 o mayor (Violeta · Extendida):</b> Techo estadístico; activa bloqueo preventivo contra compras por FOMO.</div>
                </div>
            </div>
        </div>
        """
    )

    # ---------------- TABLA DICCIONARIO DE LAS DEMÁS COLUMNAS DEL RADAR ----------------
    filas_dicc = [
        (
            "Estado",
            "#34D399",
            "Semáforo resumen de 5 niveles (SEÑAL ACTIVA, EN VIGILANCIA, EN TENDENCIA, ZONA EXTENDIDA o NEUTRO).",
            "Filtra 'Solo Señales Activas' para concentrarte únicamente en las candidatas con gatillo confirmado.",
        ),
        (
            "Precio Actual vs. Entrada 1D",
            "#93C5FD",
            "Precio Actual muestra la cotización vigente (refresco 60s con NY abierto); Entrada 1D guarda el cierre diario donde nació la señal.",
            "Con mercado cerrado coinciden. Con mercado abierto, evita perseguir si Precio Actual se alejó mucho por encima de Entrada 1D.",
        ),
        (
            "Var 1D (%)",
            "#E6EDF3",
            "Cambio porcentual frente al cierre de la sesión previa.",
            "Permite detectar días de impulso comprador (verde) o caídas bruscas / huecos de apertura que exigen revisar noticias.",
        ),
        (
            "Stop Loss ($)",
            "#FCA5A5",
            "Nivel automático de defensa calculado debajo del mínimo de las últimas 10 sesiones con un resguardo adicional de volatilidad (ATR 14).",
            "Define tu pérdida unitaria (-1R) y viaja anidado dentro de la orden Bracket GTC para proteger tu cuenta en los servidores de Alpaca.",
        ),
        (
            "TP1 (2R) · Alpaca",
            "#6EE7B7",
            "Objetivo principal de toma de ganancias ubicado exactamente al doble de distancia que tu Stop Loss (+2.0R).",
            "Es el precio que se envía automáticamente como orden Take Profit Limit en Alpaca Paper (requiere menor recorrido que un 3R).",
        ),
        (
            "TP2 (3R) · Ref.",
            "#38BDF8",
            "Proyección extendida al triple del riesgo (+3.0R).",
            "Sirve como referencia visual en el gráfico 1D y puede seleccionarse manualmente en la Estación 02 en tendencias muy despejadas.",
        ),
        (
            "Sector y Diagnóstico",
            "#CBD5E1",
            "Sector controla que no concentres demasiadas operaciones en la misma industria; Diagnóstico resume qué hizo hoy el precio y qué hacer.",
            "Lee siempre Diagnóstico antes de pasar a la Estación 02: te advierte de inmediato si un Stop amplio supera tu presupuesto 1R.",
        ),
    ]

    tr_dicc_html = []
    for idx_d, (col_nom, col_hex, desc_d, uso_d) in enumerate(filas_dicc):
        borde_d = "" if idx_d == len(filas_dicc) - 1 else "border-bottom:1px solid #222B3E;"
        tr_dicc_html.append(
            f'<tr style="{borde_d}">'
            f'<td style="padding:11px 14px;font-weight:700;color:{col_hex};width:20%;vertical-align:top;">{html.escape(col_nom)}</td>'
            f'<td style="padding:11px 14px;color:#CBD5E1;font-size:13px;width:42%;line-height:1.48;vertical-align:top;">{html.escape(desc_d)}</td>'
            f'<td style="padding:11px 14px;color:#94A3B8;font-size:12.5px;width:38%;line-height:1.48;vertical-align:top;">{html.escape(uso_d)}</td>'
            f'</tr>'
        )

    md_html(
        f"""
        <div style="background:#131823;border:1px solid #2A354B;border-radius:11px;overflow:hidden;margin-bottom:22px;">
            <table style="width:100%;border-collapse:collapse;">
                <thead>
                    <tr style="background:#192132;border-bottom:1px solid #2A354B;text-align:left;">
                        <th style="padding:10px 14px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Columna en Tabla</th>
                        <th style="padding:10px 14px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Qué Significa</th>
                        <th style="padding:10px 14px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Cómo Usarla al Operar</th>
                    </tr>
                </thead>
                <tbody>{"".join(tr_dicc_html)}</tbody>
            </table>
        </div>
        """
    )

    # ---------------- BLOQUE 02: MOTORES DE SEÑAL Y CLIMA SPY ----------------
    md_html(
        """
        <div style="font-size:16px;font-weight:700;color:#F0F6FC;margin:4px 0 10px 0;">
            02 · Cómo Nacen las Señales Diarias y Cómo Influye el Clima del S&amp;P 500 (SPY)
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin-bottom:22px;">
            <div style="background:#131926;border:1px solid #263248;border-radius:11px;padding:15px 17px;">
                <div style="font-size:13.5px;font-weight:700;color:#34D399;margin-bottom:6px;">Motor A · Continuación de Tendencia (EMAs)</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.52;">
                    Vigila las medias móviles exponenciales de <b>8, 21 y 50 días</b>. Cuando una acción venía consolidando y cierra el día superando las tres medias a la vez, confirma que los compradores retomaron el control de corto y mediano plazo.
                </div>
            </div>
            <div style="background:#131926;border:1px solid #263248;border-radius:11px;padding:15px 17px;">
                <div style="font-size:13.5px;font-weight:700;color:#38BDF8;margin-bottom:6px;">Motor B · Rebote desde Precio Barato (-1.5σ)</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.52;">
                    Detecta empresas sólidas que cayeron a la banda inferior de su canal de 100 días (<span class="mono">Z-Score ≤ -1.50</span>) y dibujan freno comprador (vela diaria en verde o giro al alza en el RSI). Si ambos motores coinciden el mismo día, se marca <b>Doble Confirmación</b>.
                </div>
            </div>
            <div style="background:#131926;border:1px solid #263248;border-radius:11px;padding:15px 17px;">
                <div style="font-size:13.5px;font-weight:700;color:#FBBF24;margin-bottom:6px;">Clima del Mercado General (SPY 1D)</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.52;">
                    La mayoría de las acciones tiende a moverse en la dirección del índice S&amp;P 500. Con <b>Viento a Favor</b> (SPY sobre EMA 21 y 50) las rupturas suelen fluir mejor; en <b>Régimen Mixto</b> o <b>Presión Bajista</b> conviene ser mucho más selectivo y evitar anuncios de la Fed o reportes de ganancias.
                </div>
            </div>
        </div>
        """
    )

    # ---------------- BLOQUE 03: DOBLE FILTRO ESTADÍSTICO ----------------
    md_html(
        """
        <div style="font-size:16px;font-weight:700;color:#F0F6FC;margin:4px 0 10px 0;">
            03 · Doble Filtro Estadístico en Estación 02 (Monte Carlo + Backtest de 2 Años)
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;margin-bottom:22px;">
            <div style="background:#131926;border:1px solid #263248;border-left:3px solid #38BDF8;border-radius:11px;padding:16px 18px;">
                <div style="font-size:14px;font-weight:700;color:#F8FAFC;margin-bottom:6px;">1. Proyección Probabilística de Monte Carlo (10,000 rutas)</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.55;">
                    Al pulsar <b>Auditar Viabilidad Estadística</b>, el sistema toma las variaciones diarias reales de los últimos 2 años de esa acción y simula <b>10,000 trayectorias posibles</b> para las próximas 20 sesiones hábiles. Calcula qué porcentaje de rutas alcanza primero tu <b style="color:#6EE7B7;">TP1 (+2R)</b> frente a tu <b style="color:#FCA5A5;">Stop Loss (-1R)</b>. Si la <b>Esperanza Matemática</b> resultante es cero o negativa (<span class="mono">≤ 0.000R</span>), el portero bloquea la orden.
                </div>
            </div>
            <div style="background:#131926;border:1px solid #263248;border-left:3px solid #26A69A;border-radius:11px;padding:16px 18px;">
                <div style="font-size:14px;font-weight:700;color:#F8FAFC;margin-bottom:6px;">2. Evidencia Histórica Real (Backtest 2 Años)</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.55;">
                    Además de simular el futuro, el motor revisa el pasado real: busca todas las veces que se encendió esa misma señal en los últimos 2 años sobre esa empresa y mide cuántas tocaron objetivo frente a Stop. Si hubo al menos 5 señales históricas y el patrón perdió dinero en esa acción, la regla <b>Backtest Histórico (2A)</b> frena el envío en <b style="color:#FCA5A5;">BLOCK</b>. <span style="color:#8B949E;">(Nota: las métricas históricas orientan probabilidades, pero no anticipan sorpresas de noticias o resultados trimestrales).</span>
                </div>
            </div>
        </div>
        """
    )

    # ---------------- BLOQUE 04: REGLA DEL 0.30% Y RUTINA EN 4 PASOS ----------------
    md_html(
        f"""
        <div style="font-size:16px;font-weight:700;color:#F0F6FC;margin:4px 0 10px 0;">
            04 · Gestión de Riesgo ({riesgo_pct:.2f}% = 1R) y Rutina Operativa en 4 Estaciones
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;margin-bottom:12px;">
            <div style="background:#131926;border:1px solid #2A354B;border-radius:11px;padding:16px 18px;">
                <div style="font-size:14px;font-weight:700;color:#26A69A;margin-bottom:8px;">Por qué el sistema protege tu cuenta antes de buscar ganancias</div>
                <div style="font-size:13px;color:#B6C0CE;line-height:1.55;margin-bottom:10px;">
                    Con tu capital actual (<span class="mono" style="color:#E6EDF3;">${equity:,.2f}</span>) y un riesgo seleccionado de <span class="mono" style="color:#26A69A;">{riesgo_pct:.2f}%</span>, tu unidad máxima de riesgo planeado (<span class="mono">1R</span>) es de <b class="mono" style="color:#F8FAFC;">${riesgo_usd:,.2f}</b>:
                </div>
                <div style="background:#0E131D;border:1px solid #1F293D;border-radius:8px;padding:11px 13px;font-size:12.5px;color:#CBD5E1;line-height:1.55;">
                    <div>• <b>Ejemplo práctico:</b> Si una acción tiene Entrada a <span class="mono">$100</span> y Stop Loss a <span class="mono">$95</span> (riesgo de <span class="mono">$5/acc.</span>), el sistema compra <b class="mono">{ej_acc_corto} acc.</b> (riesgo planeado <span class="mono" style="color:#FCA5A5;">-${ej_loss_corto:,.2f}</span> · meta TP1 en <span class="mono">$110</span> = <span class="mono" style="color:#6EE7B7;">+${ej_gain_corto:,.2f}</span>).</div>
                    <div style="margin-top:6px;">• <b>Ventaja 1:2 hacia TP1 (+2.0R ≈ +${meta_tp1_usd:,.2f}):</b> Un solo acierto limpio en TP1 suele compensar alrededor de <b>2 operaciones cerradas por Stop Loss</b> (y hasta ~3 si optas por TP2 +3.0R ≈ +${meta_tp2_usd:,.2f}), manteniendo el equilibrio estadístico cerca de 1 acierto por cada 3 operaciones resueltas.</div>
                </div>
            </div>

            <div style="background:#131926;border:1px solid #2A354B;border-radius:11px;padding:16px 18px;">
                <div style="font-size:14px;font-weight:700;color:#60A5FA;margin-bottom:8px;">Flujo de Trabajo Recomendado (10 minutos al cierre diario)</div>
                <div style="font-size:12.8px;color:#CBD5E1;line-height:1.58;">
                    <div style="margin-bottom:6px;"><b style="color:#93C5FD;">Paso 1 (01 · Radar y Buscador):</b> Revisa el clima del <span class="mono">SPY</span> arriba, filtra <i>Solo Señales Activas</i> (o busca un ticker manual) y lee la columna <b>Diagnóstico</b> al final de la fila.</div>
                    <div style="margin-bottom:6px;"><b style="color:#93C5FD;">Paso 2 (02 · Análisis y Ejecución):</b> Inspecciona las velas 1D, pulsa <b>Auditar Viabilidad Estadística</b> y verifica que las 11 reglas del portero estén libres de <span class="mono" style="color:#FCA5A5;">BLOCK</span>. Prefiere órdenes <b>Buy Limit</b> hacia <b>TP1 (+2.0R)</b>.</div>
                    <div style="margin-bottom:6px;"><b style="color:#93C5FD;">Paso 3 (03 · Seguimiento en Vivo):</b> Monitorea el termómetro de avance hacia TP1 y cancela órdenes <i>Limit</i> envejecidas (+3 días en cola) si la estructura técnica perdió vigencia.</div>
                    <div><b style="color:#93C5FD;">Paso 4 (04 · Bitácora y Replay):</b> Revisa periódicamente tu <i>Profit Factor</i>, curva de capital y el gráfico <i>Post-Mortem</i> de cada operación cerrada.</div>
                </div>
            </div>
        </div>
        """
    )


# ==============================================================================
# SELLO DE SALUD DEL NEGOCIO (4 CHECKS FUNDAMENTALES DE JOHN · 6D / DECA-PRO)
# ==============================================================================
def _formatear_usd_compacto(valor: Optional[float]) -> str:
    """Formatea cifras contables grandes en USD ($24.5B, $850M, -$1.2B)."""
    if valor is None or (isinstance(valor, float) and (math.isnan(valor) or math.isinf(valor))):
        return "N/D"
    v = float(valor)
    signo = "-" if v < 0 else ""
    abs_v = abs(v)
    if abs_v >= 1e12:
        return f"{signo}${abs_v / 1e12:.2f}T"
    if abs_v >= 1e9:
        return f"{signo}${abs_v / 1e9:.1f}B"
    if abs_v >= 1e6:
        return f"{signo}${abs_v / 1e6:.0f}M"
    return f"{signo}${abs_v:,.0f}"


@st.cache_data(ttl=86400, show_spinner=False)
def evaluar_salud_negocio_4d(ticker: str, precio_ref: float = 0.0) -> Dict[str, Any]:
    """
    Evalúa en segundo plano (caché 24h) los 4 pilares fundamentales de John:
    1. Ventas (¿Cuánto vende y crece?)
    2. Rentabilidad y Caja (¿Cuánto le queda limpio tras sus gastos?)
    3. Solvencia (¿Qué deuda tiene frente a su caja/EBITDA?)
    4. Retorno al Accionista (¿Paga dividendo sostenible o reinvierte con alta rentabilidad?)
    """
    tk = str(ticker or "").strip().upper()
    vacio: Dict[str, Any] = {
        "disponible": False,
        "es_etf": False,
        "ticker": tk,
        "score": 0,
        "max_score": 4,
        "etiqueta": "SIN DATOS FUNDAMENTALES",
        "variante": "warn",
        "pilares": [],
        "resumen_portero": "No fue posible confirmar estados financieros en Yahoo Finance; verifica fundamentales manualmente.",
    }
    if not tk:
        return vacio

    try:
        import yfinance as yf
        t_obj = yf.Ticker(tk)
        info = t_obj.info or {}
    except Exception:
        return vacio

    if not isinstance(info, dict) or not info:
        return vacio

    quote_type = str(info.get("quoteType") or "").upper()
    if quote_type == "ETF" or tk in {"SPY", "QQQ", "VOO", "XLK", "XLF", "XLV", "XLE", "XLI", "XLP", "XLY", "XLC", "XLB"}:
        return {
            "disponible": True,
            "es_etf": True,
            "ticker": tk,
            "score": 4,
            "max_score": 4,
            "etiqueta": "ETF DIVERSIFICADO",
            "variante": "info",
            "pilares": [],
            "resumen_portero": "Instrumento ETF diversificado: exento de auditoría contable individual.",
        }

    def _num(val: Any) -> Optional[float]:
        if val is None:
            return None
        try:
            f = float(val)
            return None if (math.isnan(f) or math.isinf(f)) else f
        except Exception:
            return None

    sector_yf = str(info.get("sector") or "").strip()
    es_financiero = "financial" in sector_yf.lower()
    es_infra_regulada = any(k in sector_yf.lower() for k in ("utilities", "real estate"))

    rev = _num(info.get("totalRevenue"))
    rev_g = _num(info.get("revenueGrowth"))
    ni = _num(info.get("netIncomeToCommon"))
    pm = _num(info.get("profitMargins"))
    om = _num(info.get("operatingMargins"))
    fcf = _num(info.get("freeCashflow"))
    ocf = _num(info.get("operatingCashflow"))
    cash = _num(info.get("totalCash"))
    debt = _num(info.get("totalDebt"))
    dte = _num(info.get("debtToEquity"))
    ebitda = _num(info.get("ebitda"))
    roe = _num(info.get("returnOnEquity"))
    roa = _num(info.get("returnOnAssets"))
    div_rate = _num(info.get("dividendRate"))
    trail_dy = _num(info.get("trailingAnnualDividendYield"))
    payout_raw = _num(info.get("payoutRatio"))
    eps_trail = _num(info.get("trailingEps"))
    px = (
        _num(info.get("currentPrice"))
        or _num(info.get("regularMarketPrice"))
        or _num(info.get("previousClose"))
        or (_num(precio_ref) if precio_ref > 0 else None)
    )

    # Plan B contable si Yahoo omite ingresos, utilidad o crecimiento YoY en info
    if any(x is None for x in (rev, rev_g, ni)):
        try:
            fin = t_obj.financials
            if isinstance(fin, pd.DataFrame) and not fin.empty:
                c0 = fin.columns[0]
                for nom_r in ("Total Revenue", "Operating Revenue"):
                    if nom_r in fin.index and pd.notna(fin.loc[nom_r, c0]):
                        if rev is None:
                            rev = _num(fin.loc[nom_r, c0])
                        if rev_g is None and len(fin.columns) >= 2:
                            c1 = fin.columns[1]
                            r1 = _num(fin.loc[nom_r, c1])
                            if r1 and r1 > 0 and rev is not None:
                                rev_g = (rev - r1) / r1
                        break
                if ni is None:
                    for nom_ni in ("Net Income", "Net Income Common Stockholders"):
                        if nom_ni in fin.index and pd.notna(fin.loc[nom_ni, c0]):
                            ni = _num(fin.loc[nom_ni, c0])
                            break
        except Exception:
            pass

    if pm is None and ni is not None and rev and rev > 0:
        pm = ni / rev

    if all(x is None for x in (rev, pm, debt, cash, roe)):
        return vacio

    pilares: List[Dict[str, Any]] = []
    puntos = 0
    alertas_cortas: List[str] = []

    # ---- 1. VENTAS (¿Cuánto vende?) ----
    rev_txt = _formatear_usd_compacto(rev)
    if rev is not None and rev > 0:
        if rev_g is not None:
            rg_pct = rev_g * 100.0
            ok_ventas = rg_pct >= -2.0
            est_v = "CRECIENDO" if rg_pct >= 2.0 else ("ESTABLES" if ok_ventas else "CAYENDO")
            metrica_v = f"{rev_txt} ({rg_pct:+.1f}% YoY)"
            det_v = "Demanda comercial activa y estable." if ok_ventas else "Facturación contrayéndose año contra año."
        else:
            ok_ventas = True
            est_v = "POSITIVAS"
            metrica_v = f"{rev_txt} (YoY N/D)"
            det_v = "Facturación positiva confirmada."
    else:
        ok_ventas = False
        est_v = "DÉBIL / N/D"
        metrica_v = rev_txt
        det_v = "Sin ingresos operativos verificables."

    if ok_ventas:
        puntos += 1
    else:
        alertas_cortas.append("ventas en caída")
    pilares.append(
        {
            "num": "01 · VENTAS",
            "cumple": ok_ventas,
            "estado": est_v,
            "metrica": metrica_v,
            "detalle": det_v,
        }
    )

    # ---- 2. RENTABILIDAD Y CAJA (¿Cuánto le queda?) ----
    pm_pct = (pm * 100.0) if pm is not None else None
    om_pct = (om * 100.0) if om is not None else None
    flujo_ref = fcf if fcf is not None else ocf
    flujo_lbl = "FCF" if fcf is not None else ("OCF" if ocf is not None else "Caja")

    if es_financiero:
        roe_pct_f = (roe * 100.0) if roe is not None else 0.0
        ok_margen = bool((pm_pct is not None and pm_pct >= 10.0) or roe_pct_f >= 8.0)
        metrica_m = f"Margen {pm_pct:.1f}% · ROE {roe_pct_f:.1f}%" if pm_pct is not None else f"ROE {roe_pct_f:.1f}%"
    else:
        tiene_caja_pos = (flujo_ref is None) or (flujo_ref > 0)
        ok_margen = bool(pm_pct is not None and pm_pct >= 5.0 and tiene_caja_pos)
        flujo_txt = _formatear_usd_compacto(flujo_ref) if flujo_ref is not None else "N/D"
        if pm_pct is not None:
            metrica_m = f"Neto {pm_pct:.1f}% · {flujo_lbl} {flujo_txt}"
        elif om_pct is not None:
            metrica_m = f"Oper. {om_pct:.1f}% · {flujo_lbl} {flujo_txt}"
        else:
            metrica_m = f"{flujo_lbl} {flujo_txt}"

    if ok_margen:
        puntos += 1
        est_m = "RENTABLE (>15%)" if (pm_pct is not None and pm_pct >= 15.0) else "POSITIVO"
        det_m = "Convierte ventas en beneficio real y flujo positivo."
    else:
        alertas_cortas.append("margen/caja débil")
        est_m = "COMPRIMIDO"
        det_m = "Margen estrecho o flujo de caja negativo tras gastos."

    pilares.append(
        {
            "num": "02 · RENTABILIDAD",
            "cumple": ok_margen,
            "estado": est_m,
            "metrica": metrica_m,
            "detalle": det_m,
        }
    )

    # ---- 3. DEUDA Y SOLVENCIA (¿Qué deuda tiene?) ----
    if es_financiero:
        roa_pct = (roa * 100.0) if roa is not None else None
        ok_deuda = bool((roa_pct is not None and roa_pct >= 0.5) or (pm_pct is not None and pm_pct >= 12.0))
        est_d = "BANCA SÓLIDA" if ok_deuda else "REVISAR BALANCE"
        metrica_d = f"ROA {roa_pct:.2f}% · Liquidez {_formatear_usd_compacto(cash)}" if roa_pct is not None else f"Liquidez {_formatear_usd_compacto(cash)}"
        det_d = "Estructura bancaria evaluada por retorno sobre activos."
    else:
        tope_nd_ebitda = 6.0 if es_infra_regulada else 4.0
        tope_dte = 260.0 if es_infra_regulada else 180.0
        base_flujo_d = (
            ebitda
            if (ebitda is not None and ebitda > 0)
            else (ocf if (ocf is not None and ocf > 0) else None)
        )
        lbl_base_d = "EBITDA" if (ebitda is not None and ebitda > 0) else "OCF"

        if debt is not None and cash is not None:
            deuda_neta = debt - cash
            if deuda_neta <= 0:
                ok_deuda = True
                est_d = "CAJA NETA"
                metrica_d = f"Caja > Deuda ({_formatear_usd_compacto(abs(deuda_neta))})"
                det_d = "Tiene más efectivo disponible que deuda financiera total."
            elif base_flujo_d is not None:
                ratio_nd = deuda_neta / base_flujo_d
                ok_deuda = ratio_nd <= tope_nd_ebitda
                est_d = "CONTROLADA" if ok_deuda else "ELEVADA"
                metrica_d = f"Deuda Neta {ratio_nd:.1f}x {lbl_base_d}"
                det_d = (
                    f"Deuda neta {_formatear_usd_compacto(deuda_neta)} manejable con su flujo."
                    if ok_deuda
                    else f"Supera el umbral prudente ({tope_nd_ebitda:.1f}x {lbl_base_d})."
                )
            elif dte is not None:
                ok_deuda = dte <= tope_dte
                est_d = "MANEJABLE" if ok_deuda else "APALANCADA"
                metrica_d = f"Deuda/Patrim. {dte:.0f}%"
                det_d = "Apalancamiento dentro de rango operativo." if ok_deuda else "Apalancamiento contable exigente."
            else:
                ok_deuda = debt <= (rev * 0.8 if rev else debt)
                est_d = "MODERADA" if ok_deuda else "ALTA"
                metrica_d = f"Deuda {_formatear_usd_compacto(debt)}"
                det_d = f"Efectivo en caja: {_formatear_usd_compacto(cash)}."
        elif dte is not None:
            ok_deuda = dte <= tope_dte
            est_d = "MANEJABLE" if ok_deuda else "APALANCADA"
            metrica_d = f"Deuda/Patrim. {dte:.0f}%"
            det_d = "Evaluado sobre relación deuda/patrimonio."
        else:
            ok_deuda = True
            est_d = "SIN DEUDA / N/D"
            metrica_d = "Sin pasivo crítico"
            det_d = "No registra deuda financiera significativa."

    if ok_deuda:
        puntos += 1
    else:
        alertas_cortas.append("deuda exigente")
    pilares.append(
        {
            "num": "03 · SOLVENCIA",
            "cumple": ok_deuda,
            "estado": est_d,
            "metrica": metrica_d,
            "detalle": det_d,
        }
    )

    # ---- 4. RETORNO AL ACCIONISTA (¿Devuelve dinero o capitaliza valor?) ----
    dy_pct = 0.0
    if div_rate and div_rate > 0 and px and px > 0:
        dy_pct = (div_rate / px) * 100.0
    elif trail_dy and trail_dy > 0:
        dy_pct = trail_dy * 100.0 if trail_dy <= 1.0 else trail_dy

    payout_pct: Optional[float] = None
    if div_rate and div_rate > 0 and eps_trail is not None:
        payout_pct = 999.0 if eps_trail <= 0 else (div_rate / eps_trail) * 100.0
    elif payout_raw is not None and payout_raw > 0:
        payout_pct = payout_raw * 100.0 if payout_raw <= 3.0 else payout_raw

    roe_pct = (roe * 100.0) if roe is not None else None
    roa_pct_r = (roa * 100.0) if roa is not None else None
    tope_payout = 110.0 if es_infra_regulada else 85.0

    if dy_pct >= 0.15:
        if payout_pct is None:
            ok_ret = bool(ok_margen)
            est_r = "DIVIDENDO ACTIVO" if ok_ret else "REVISAR PAYOUT"
            metrica_r = f"Yield {dy_pct:.2f}%"
            det_r = "Distribuye efectivo periódico al accionista."
        elif 0.0 < payout_pct <= tope_payout:
            ok_ret = True
            est_r = "DIVIDENDO SANO"
            metrica_r = f"Yield {dy_pct:.2f}% · Payout {payout_pct:.0f}%"
            det_r = "Pago respaldado por ganancias sin ahogar el negocio."
        else:
            ok_ret = bool(flujo_ref is not None and flujo_ref > 0 and payout_pct <= 100.0)
            est_r = "CUBIERTO POR CAJA" if ok_ret else "PAYOUT EXIGIDO"
            p_lbl = ">100% (EPS≤0)" if payout_pct >= 500 else f"{payout_pct:.0f}%"
            metrica_r = f"Yield {dy_pct:.2f}% · Payout {p_lbl}"
            det_r = "Paga un porcentaje muy alto de sus beneficios actuales."
    else:
        alta_rent_cap = bool(
            (roe_pct is not None and roe_pct >= 12.0)
            or (roa_pct_r is not None and roa_pct_r >= 6.0)
            or (pm_pct is not None and pm_pct >= 12.0)
        )
        ok_ret = bool(alta_rent_cap and (flujo_ref is None or flujo_ref > 0))
        if ok_ret:
            est_r = "REINVERSIÓN ALTA"
            if roe_pct is not None and roe_pct > 0:
                metrica_r = f"Sin div. · ROE {roe_pct:.1f}%"
            elif pm_pct is not None:
                metrica_r = f"Sin div. · Margen {pm_pct:.1f}%"
            else:
                metrica_r = "Sin div. · Flujo positivo"
            det_r = "No reparte dividendo, pero compone capital con alta rentabilidad."
        else:
            est_r = "SIN RETORNO CLARO"
            metrica_r = f"Yield 0% · ROE {roe_pct:.1f}%" if roe_pct is not None else "Yield 0%"
            det_r = "No paga dividendo ni muestra alta rentabilidad sobre capital."

    if ok_ret:
        puntos += 1
    else:
        alertas_cortas.append("retorno/payout débil")
    pilares.append(
        {
            "num": "04 · ACCIONISTA",
            "cumple": ok_ret,
            "estado": est_r,
            "metrica": metrica_r,
            "detalle": det_r,
        }
    )

    if puntos >= 3:
        etiqueta = f"NEGOCIO SÓLIDO ({puntos}/4)"
        variante = "pass"
        resumen_p = (
            f"Calidad fundamental aprobada ({puntos}/4 pilares: {metrica_v} | {metrica_m} | {metrica_d} | {metrica_r})."
        )
    elif puntos == 2:
        etiqueta = "SALUD MIXTA (2/4)"
        variante = "warn"
        resumen_p = (
            f"Fundamentales mixtos (2/4 pilares; vigilar {', '.join(alertas_cortas)}). Verifica si el descuento compensa."
        )
    else:
        etiqueta = f"DETERIORO ({puntos}/4)"
        variante = "block"
        resumen_p = (
            f"Posible trampa de valor ({puntos}/4 pilares; debilidad en {', '.join(alertas_cortas)}). Extrema cautela."
        )

    return {
        "disponible": True,
        "es_etf": False,
        "ticker": tk,
        "score": puntos,
        "max_score": 4,
        "etiqueta": etiqueta,
        "variante": variante,
        "pilares": pilares,
        "resumen_portero": resumen_p,
    }


def render_sello_salud_negocio_html(salud: Dict[str, Any], z_score: float, prioridad: int) -> None:
    """
    Renderiza en 02 · Análisis y Ejecución la cinta de 4 tarjetas fundamentales
    respondiendo a la pregunta de John según la zona de precio actual (Z-Score).
    """
    if not salud.get("disponible"):
        md_html(
            '<div style="background:#111723;border:1px solid #2A354B;border-radius:10px;padding:10px 14px;margin-bottom:12px;font-size:12.5px;color:#94A3B8;">'
            '<b style="color:#FBBF24;">Salud del Negocio (4D):</b> Datos fundamentales temporalmente no disponibles en Yahoo Finance para este símbolo.'
            '</div>'
        )
        return

    if salud.get("es_etf"):
        md_html(
            f'<div style="background:#111723;border:1px solid #26334D;border-left:3px solid #38BDF8;border-radius:10px;padding:10px 14px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;font-size:12.5px;color:#CBD5E1;">'
            f'<span><b>Filtro Fundamental (John):</b> Instrumento ETF diversificado (riesgo específico de balance diluido entre la canasta).</span>'
            f'{badge_html(html.escape(str(salud["etiqueta"])), "info")}'
            f'</div>'
        )
        return

    pts = int(salud.get("score", 0))
    en_descuento = (z_score <= -1.2) or (prioridad == 3)
    extendida = z_score >= 1.5

    if pts >= 3 and en_descuento:
        lectura_john = "Negocio sano en zona de descuento: el mercado pide menos por una empresa sólida (escenario ideal de rotación)."
        borde_izq = "#34D399"
    elif pts >= 3 and extendida:
        lectura_john = "Gran negocio, pero precio extendido (+1.5σ): espera un descanso antes de perseguir arriba."
        borde_izq = "#38BDF8"
    elif pts >= 3:
        lectura_john = "Negocio sólido acompañando la estructura técnica (sin señales de deterioro en sus cuentas)."
        borde_izq = "#26A69A"
    elif pts == 2:
        lectura_john = "Negocio con señales mixtas: revisa los pilares en ámbar para confirmar que la caída no venga por deterioro operativo."
        borde_izq = "#FBBF24"
    else:
        lectura_john = "Alerta de posible trampa de valor: la debilidad del precio coincide con deterioro real en ventas, caja o deuda."
        borde_izq = "#F87171"

    cards: List[str] = []
    for p in salud.get("pilares", []):
        ok = bool(p["cumple"])
        c_top = "#34D399" if ok else "#F59E0B"
        pill_p = badge_html(html.escape(str(p["estado"])), "pass" if ok else "warn")
        cards.append(
            f'<div style="background:#141B28;border:1px solid #263146;border-top:2px solid {c_top};border-radius:9px;padding:10px 12px;">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:5px;">'
            f'<span style="font-size:10.5px;font-weight:700;letter-spacing:0.05em;color:#94A3B8;">{html.escape(str(p["num"]))}</span>'
            f'{pill_p}'
            f'</div>'
            f'<div class="mono" style="font-size:13px;font-weight:700;color:#F0F6FC;margin-bottom:3px;">{html.escape(str(p["metrica"]))}</div>'
            f'<div style="font-size:11.5px;color:#8B949E;line-height:1.38;">{html.escape(str(p["detalle"]))}</div>'
            f'</div>'
        )

    panel_html = (
        f'<div style="background:#101622;border:1px solid #243044;border-left:4px solid {borde_izq};border-radius:11px;padding:12px 14px;margin:2px 0 12px 0;">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">'
        f'<div>'
        f'<span style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#60A5FA;font-weight:700;">Sello Fundamental · ¿Rebaja de precio o deterioro del negocio?</span>'
        f'<div style="font-size:13px;color:#E6EDF3;margin-top:2px;">{html.escape(lectura_john)}</div>'
        f'</div>'
        f'{badge_html(html.escape(str(salud["etiqueta"])), str(salud["variante"]))}'
        f'</div>'
        f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:9px;">{"".join(cards)}</div>'
        f'</div>'
    )
    md_html(panel_html)


def ajustar_auditoria_orden(
    eval_riesgo: Dict[str, Any],
    es_orden_limit: bool,
    mercado_abierto: bool,
    salud_negocio: Optional[Dict[str, Any]] = None,
    contexto_gatillo: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Unifica nomenclatura institucional, horario Limit, Confirmación Gatillo 1D y Salud del Negocio (4D)."""
    checks_nuevos: List[Dict[str, Any]] = []
    for chk in eval_riesgo.get("checks", []):
        copia = dict(chk)
        regla_txt = str(copia.get("Regla", ""))
        detalle_txt = str(copia.get("Detalle", ""))

        if "Filtro Time Machine" in regla_txt:
            copia["Regla"] = "Viabilidad Monte Carlo"
            copia["Detalle"] = detalle_txt.replace(
                "Ejecuta primero la Time Machine (10,000 simulaciones)",
                "Pulsa primero 'Auditar Viabilidad Estadística'",
            )
        elif "Ratio Riesgo/Beneficio" in regla_txt:
            copia["Detalle"] = detalle_txt.replace("(meta estándar 1:3)", "(meta estándar TP1 2.0R / TP2 3.0R)")
        elif "Horario de Mercado" in regla_txt and (not mercado_abierto) and es_orden_limit:
            copia["Estado"] = "🟢 PASS"
            copia["Detalle"] = "Mercado NY cerrado · Orden Limit GTC lista para apertura."

        checks_nuevos.append(copia)

    if (not mercado_abierto) and es_orden_limit:
        eval_riesgo["alertas"] = [
            alerta
            for alerta in eval_riesgo.get("alertas", [])
            if "Mercado NY cerrado" not in str(alerta)
        ]

    # Regla preventiva HeatMap: Confirmación Gatillo 1D vs. Posible Entrada Anticipada
    if contexto_gatillo is not None:
        pri_g = int(contexto_gatillo.get("prioridad", 7))
        est_g = str(contexto_gatillo.get("estado_corto", "NEUTRO"))
        cierre_g = float(contexto_gatillo.get("cierre_1d", 0.0) or 0.0)
        entry_g = float(contexto_gatillo.get("entry_in", 0.0) or 0.0)
        pos_g = float(contexto_gatillo.get("pos_entrada", cierre_g) or cierre_g)

        if pri_g <= 3:
            estado_g = "🟢 PASS"
            msg_g = "Señal activa confirmada al cierre diario (1D)."
        elif cierre_g > 0 and entry_g <= cierre_g * 0.993:
            dist_g = ((entry_g - cierre_g) / cierre_g) * 100.0
            estado_g = "🟡 WARN"
            msg_g = (
                f"Entrada Limit anticipada en zona proyectada (${entry_g:,.2f}, {dist_g:+.1f}% vs. cierre) "
                "sin vela 1D de giro aún. Vigila reacción al llegar a la zona."
            )
            eval_riesgo.setdefault("alertas", []).append(msg_g)
        else:
            estado_g = "🟡 WARN"
            msg_g = (
                f"Activo en {est_g} (sin gatillo 1D hoy). Espera confirmación al cierre o simula la "
                f"Posible Entrada HeatMap (${pos_g:,.2f})."
            )
            eval_riesgo.setdefault("alertas", []).append(msg_g)

        checks_nuevos.append(
            {
                "Regla": "Confirmación Gatillo 1D",
                "Estado": estado_g,
                "Detalle": msg_g,
            }
        )

    # Regla preventiva fundamental: Salud del Negocio (4D)
    if salud_negocio is not None:
        if not salud_negocio.get("disponible"):
            msg_s = str(salud_negocio.get("resumen_portero") or "Fundamentales sin confirmar en Yahoo Finance.")
            estado_s = "🟡 WARN"
            eval_riesgo.setdefault("alertas", []).append(msg_s)
        elif salud_negocio.get("es_etf") or int(salud_negocio.get("score", 0)) >= 3:
            msg_s = str(salud_negocio.get("resumen_portero") or "Negocio fundamentalmente sólido.")
            estado_s = "🟢 PASS"
        else:
            msg_s = str(salud_negocio.get("resumen_portero") or "Debilidad fundamental detectada.")
            estado_s = "🟡 WARN"
            eval_riesgo.setdefault("alertas", []).append(msg_s)

        checks_nuevos.append(
            {
                "Regla": "Salud del Negocio (4D)",
                "Estado": estado_s,
                "Detalle": msg_s,
            }
        )

    eval_riesgo["checks"] = checks_nuevos

    if eval_riesgo.get("bloqueos"):
        eval_riesgo["veredicto"] = "🔴 BLOCK"
        eval_riesgo["aprobada"] = False
    elif eval_riesgo.get("alertas"):
        eval_riesgo["veredicto"] = "🟡 PASS CON ALERTAS"
        eval_riesgo["aprobada"] = True
    else:
        eval_riesgo["veredicto"] = "🟢 PASS"
        eval_riesgo["aprobada"] = True

    return eval_riesgo


def _aplicar_estilo_celda(styler: Any, func: Any, subset: List[str]) -> Any:
    """Compatibilidad entre Pandas Styler.map (>=2.1) y Styler.applymap (<2.1)."""
    if hasattr(styler, "map"):
        return styler.map(func, subset=subset)
    return styler.applymap(func, subset=subset)


def estilizar_tabla_radar(df_vis: pd.DataFrame) -> Any:
    """Aplica colores dinámicos por estado corto, clima sectorial, cercanía HeatMap y niveles."""
    def _color_estado(val: Any) -> str:
        txt = str(val or "").strip().upper()
        if txt == "SEÑAL ACTIVA":
            return "color: #34D399; font-weight: 700; background-color: rgba(16, 185, 129, 0.14);"
        if txt == "EN VIGILANCIA":
            return "color: #FBBF24; font-weight: 700; background-color: rgba(245, 158, 11, 0.10);"
        if txt == "EN TENDENCIA":
            return "color: #38BDF8; font-weight: 700;"
        if txt == "ZONA EXTENDIDA":
            return "color: #C084FC; font-weight: 700;"
        return "color: #6E7681;"

    def _color_clima_sec(val: Any) -> str:
        txt = str(val or "").strip().upper()
        if "FAVOR" in txt:
            return "color: #34D399; font-weight: 700;"
        if "GIRO" in txt:
            return "color: #38BDF8; font-weight: 700;"
        if "MIXTO" in txt:
            return "color: #FBBF24; font-weight: 600;"
        if "BAJISTA" in txt:
            return "color: #F87171; font-weight: 600;"
        return "color: #8B949E;"

    def _color_dist_zona(val: Any) -> str:
        try:
            v = float(val)
        except Exception:
            return ""
        if abs(v) <= 0.25:
            return "color: #34D399; font-weight: 700; background-color: rgba(16, 185, 129, 0.10);"
        if -3.5 <= v < -0.25:
            return "color: #FDE68A; font-weight: 700; background-color: rgba(245, 158, 11, 0.10);"
        return "color: #94A3B8;"

    def _color_var(val: Any) -> str:
        try:
            v = float(val)
        except Exception:
            return ""
        if v > 0:
            return "color: #34D399; font-weight: 600;"
        if v < 0:
            return "color: #F87171; font-weight: 600;"
        return "color: #8B949E;"

    def _color_rsi(val: Any) -> str:
        try:
            v = float(val)
        except Exception:
            return ""
        if v <= 35.0:
            return "color: #34D399; font-weight: 600;"
        if v >= 70.0:
            return "color: #F87171; font-weight: 600;"
        return "color: #E6EDF3;"

    def _color_z(val: Any) -> str:
        try:
            v = float(val)
        except Exception:
            return ""
        if v <= -1.5:
            return "color: #34D399; font-weight: 600;"
        if v >= 1.5:
            return "color: #C084FC; font-weight: 600;"
        return "color: #E6EDF3;"

    def _color_diag(val: Any) -> str:
        txt = str(val or "")
        if "supera tu cupo 1R" in txt or "Stop amplio" in txt:
            return "color: #FDE68A;"
        if "Auditar " in txt or "Prioridad de análisis" in txt:
            return "color: #D1FAE5;"
        return "color: #B6C0CE;"

    styler = df_vis.style
    if "Estado" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_estado, ["Estado"])
    if "Clima Sector" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_clima_sec, ["Clima Sector"])
    if "Ticker" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "font-weight: 700; color: #F0F6FC;", ["Ticker"])
    if "Empresa" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #CBD5E1;", ["Empresa"])
    if "Precio Actual ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "font-weight: 700; color: #F8FAFC;", ["Precio Actual ($)"])
    if "Pos. Entrada ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #FDE68A; font-weight: 600;", ["Pos. Entrada ($)"])
    if "Dist. Zona (%)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_dist_zona, ["Dist. Zona (%)"])
    if "Entrada ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #93C5FD; font-weight: 600;", ["Entrada ($)"])
    if "Diagnóstico" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_diag, ["Diagnóstico"])
    if "Var 1D (%)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_var, ["Var 1D (%)"])
    if "RSI 14" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_rsi, ["RSI 14"])
    if "Z-Score" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, _color_z, ["Z-Score"])
    if "Stop Loss ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #FCA5A5;", ["Stop Loss ($)"])
    if "TP1 2R ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #6EE7B7; font-weight: 700;", ["TP1 2R ($)"])
    if "TP2 3R ($)" in df_vis.columns:
        styler = _aplicar_estilo_celda(styler, lambda _: "color: #38BDF8;", ["TP2 3R ($)"])
    return styler


def render_tabla_auditoria_html(checks: List[Dict[str, Any]]) -> None:
    """Renderiza la auditoría de riesgo en formato institucional sin líneas vacías ni sangrías Markdown."""
    filas_html: List[str] = []
    for chk in checks:
        regla = html.escape(limpiar_texto_institucional(chk.get("Regla", "")))
        detalle = html.escape(limpiar_texto_institucional(chk.get("Detalle", "")))
        etiqueta, variante = clasificar_estado_check(str(chk.get("Estado", "")))
        bg_row = (
            "background:rgba(239,68,68,0.06);"
            if variante == "block"
            else "background:rgba(245,158,11,0.05);"
            if variante == "warn"
            else ""
        )
        filas_html.append(
            f'<tr style="{bg_row}border-bottom:1px solid #232836;">'
            f'<td style="padding:10px 12px;font-weight:600;color:#E6EDF3;width:27%;">{regla}</td>'
            f'<td style="padding:10px 10px;width:13%;">{badge_html(etiqueta, variante)}</td>'
            f'<td style="padding:10px 12px;color:#B6C0CE;font-size:13px;">{detalle}</td>'
            f'</tr>'
        )

    tabla = (
        '<div style="background:#131823;border:1px solid #2A2E39;border-radius:10px;overflow:hidden;">'
        '<table style="width:100%;border-collapse:collapse;font-size:13px;">'
        '<thead>'
        '<tr style="background:#1A202E;border-bottom:1px solid #2A2E39;text-align:left;">'
        '<th style="padding:10px 12px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Regla de Control</th>'
        '<th style="padding:10px 10px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Estado</th>'
        '<th style="padding:10px 12px;color:#8B949E;font-size:11px;text-transform:uppercase;letter-spacing:0.06em;">Diagnóstico</th>'
        '</tr>'
        '</thead>'
        f'<tbody>{"".join(filas_html)}</tbody>'
        '</table>'
        '</div>'
    )
    md_html(tabla)


def render_boleta_bracket_html(
    bol: Dict[str, Any],
    nombre_empresa: str,
    precio_actual_mkt: float,
    es_tp1: bool,
    es_orden_limit: bool,
    tp2_calc: float,
    tp2_bol_usd: float,
) -> None:
    """Renderiza la tarjeta completa del Order Ticket en un único contenedor HTML unificado."""
    ratio_r = max(0.0, float(bol["ratio_r"]))
    pct_riesgo_bar = round((1.0 / (1.0 + max(0.2, ratio_r))) * 100.0, 1)
    pct_benef_bar = round(100.0 - pct_riesgo_bar, 1)
    etiqueta_meta = "TP1 2R" if es_tp1 else "TP2 3R"
    tipo_badge = badge_html("BUY " + ("LIMIT" if es_orden_limit else "MARKET"), "info")

    desv_ent_pct = (
        ((precio_actual_mkt - float(bol["entry_price"])) / float(bol["entry_price"])) * 100.0
        if float(bol["entry_price"]) > 0
        else 0.0
    )
    color_px_mkt = "#FDE68A" if abs(desv_ent_pct) >= 0.5 else "#E6EDF3"

    tarjeta = f"""
    <div class="inv-ticket">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <div>
                <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#8B949E;">Order Ticket · Bracket GTC ({etiqueta_meta})</div>
                <div style="font-family:'JetBrains Mono',monospace;font-size:20px;font-weight:700;color:#E6EDF3;">{html.escape(str(bol['ticker']))} · {bol['qty_entera']} acc.</div>
                <div style="font-size:12px;color:#94A3B8;">{html.escape(nombre_empresa)}</div>
            </div>
            {tipo_badge}
        </div>
        <div style="margin:10px 0 12px 0;">
            <div style="display:flex;height:8px;border-radius:999px;overflow:hidden;background:#1E2433;">
                <div style="width:{pct_riesgo_bar}%;background:linear-gradient(90deg,#EF4444,#F87171);"></div>
                <div style="width:{pct_benef_bar}%;background:linear-gradient(90deg,#10B981,#34D399);"></div>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:flex-start;column-gap:10px;font-size:10.5px;line-height:1.35;margin-top:6px;font-family:'JetBrains Mono',monospace;">
                <span style="flex:1 1 0;min-width:0;text-align:left;color:#FCA5A5;"><span style="white-space:nowrap;">SL ${bol['stop_price']:,.2f}</span> <span style="opacity:0.85;white-space:nowrap;">(-${bol['perdida_planeada_usd']:,.2f})</span></span>
                <span style="flex:0 0 auto;white-space:nowrap;text-align:center;padding:0 4px;color:#94A3B8;font-weight:600;">{bol['ratio_r']:.2f}R</span>
                <span style="flex:1 1 0;min-width:0;text-align:right;color:#6EE7B7;"><span style="white-space:nowrap;">TP ${bol['tp_price']:,.2f}</span> <span style="opacity:0.85;white-space:nowrap;">(+${bol['ganancia_objetivo_usd']:,.2f})</span></span>
            </div>
        </div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Sector</span><span class="inv-ticket-val">{html.escape(str(bol['sector']))}</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Precio Actual Mercado</span><span class="inv-ticket-val" style="color:{color_px_mkt};">${precio_actual_mkt:,.2f} ({desv_ent_pct:+.2f}%)</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Precio de Entrada ({'Limit' if es_orden_limit else 'Ref.'})</span><span class="inv-ticket-val" style="color:#93C5FD;">${bol['entry_price']:,.2f}</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Stop Loss (-1R)</span><span class="inv-ticket-val" style="color:#FCA5A5;">${bol['stop_price']:,.2f} (-{bol['dist_stop_pct']:.2f}%)</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Take Profit (Alpaca)</span><span class="inv-ticket-val" style="color:#6EE7B7;font-weight:700;">${bol['tp_price']:,.2f} ({bol['ratio_r']:.2f}R)</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Ref. TP2 Extendido (+3R)</span><span class="inv-ticket-val" style="color:#38BDF8;">${tp2_calc:,.2f} (+${tp2_bol_usd:,.2f})</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Inversión estimada</span><span class="inv-ticket-val">${bol['inversion_usd']:,.2f} ({bol['peso_cuenta_pct']:.1f}%)</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Riesgo planeado (1R)</span><span class="inv-ticket-val" style="color:#FCA5A5;">-${bol['perdida_planeada_usd']:,.2f} ({bol['riesgo_real_pct']:.2f}%)</span></div>
        <div class="inv-ticket-row"><span class="inv-ticket-key">Ganancia en Take Profit</span><span class="inv-ticket-val" style="color:#6EE7B7;font-weight:700;">+${bol['ganancia_objetivo_usd']:,.2f}</span></div>
    </div>
    """
    md_html(tarjeta)


def render_guia_montecarlo_html(n_sims: int, horizonte: int) -> None:
    """Cápsula educativa sobria que explica la proyección probabilística de Monte Carlo en la interfaz."""
    md_html(
        f"""
        <div style="background:#101622;border:1px solid #243044;border-left:3px solid #38BDF8;border-radius:9px;padding:12px 15px;margin:8px 0 14px 0;font-size:12.5px;color:#B6C0CE;line-height:1.55;">
            <div style="color:#E6EDF3;font-weight:700;margin-bottom:4px;">¿Cómo interpretar la Proyección Probabilística de Monte Carlo?</div>
            El motor toma el comportamiento diario real de esta acción en los últimos 2 años y genera <b style="color:#E6EDF3;">{n_sims:,} trayectorias posibles</b> para las próximas <b style="color:#E6EDF3;">{horizonte} sesiones hábiles</b>. En lugar de adivinar un único precio futuro, mide en cuántos caminos el precio alcanza primero tu <b style="color:#6EE7B7;">Take Profit</b> frente a tu <b style="color:#FCA5A5;">Stop Loss</b>:
            <div style="display:flex;flex-wrap:wrap;gap:14px;margin-top:7px;font-size:12px;">
                <span><b style="color:#34D399;">● Percentil 90:</b> Escenario alcista favorable</span>
                <span><b style="color:#38BDF8;">● Mediana (P50):</b> Ruta central típica</span>
                <span><b style="color:#F87171;">● Percentil 10:</b> Escenario adverso de estrés</span>
                <span><b style="color:#26A69A;">● Esperanza (R):</b> Resultado medio estimado por cada 1R arriesgado (requiere ser positivo)</span>
            </div>
        </div>
        """
    )


def render_termometro_progreso_html(
    precio_actual: float,
    entrada: float,
    stop_loss: Optional[float],
    take_profit: Optional[float],
    modo_cola: bool = False,
) -> None:
    """Renderiza una barra visual de recorrido entre Stop Loss (-1R), Entrada (0R) y Take Profit."""
    if not stop_loss or not take_profit or take_profit <= stop_loss:
        return

    rango_total = max(0.01, take_profit - stop_loss)
    pos_entrada_pct = min(95.0, max(5.0, ((entrada - stop_loss) / rango_total) * 100.0))
    pos_actual_pct = min(100.0, max(0.0, ((precio_actual - stop_loss) / rango_total) * 100.0))

    riesgo_unit = max(0.01, entrada - stop_loss)
    mult_r = (precio_actual - entrada) / riesgo_unit

    if modo_cola:
        dist_gatillo_pct = ((precio_actual - entrada) / entrada) * 100.0 if entrada > 0 else 0.0
        color_dot = "#38BDF8"
        sub_estado = f"En cola · Precio actual a {dist_gatillo_pct:+.2f}% de tu entrada límite (${entrada:,.2f})"
    else:
        color_dot = "#34D399" if precio_actual >= entrada else "#F87171"
        avance_tp_pct = (
            ((precio_actual - entrada) / max(0.01, take_profit - entrada)) * 100.0
            if precio_actual >= entrada
            else -((entrada - precio_actual) / riesgo_unit) * 100.0
        )
        sub_estado = f"Recorrido actual: {mult_r:+.2f}R ({avance_tp_pct:+.1f}% hacia el objetivo)"

    bloque = f"""
    <div style="background:#101520;border:1px solid #252B3B;border-radius:10px;padding:12px 14px;margin:10px 0 12px 0;">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:#8B949E;margin-bottom:6px;">
            <span style="color:#FCA5A5;font-weight:600;">SL ${stop_loss:,.2f} (-1R)</span>
            <span style="color:#CBD5E1;">Entrada ${entrada:,.2f}</span>
            <span style="color:#6EE7B7;font-weight:700;">TP1 ${take_profit:,.2f}</span>
        </div>
        <div style="position:relative;height:10px;border-radius:999px;background:linear-gradient(90deg,rgba(239,68,68,0.35) 0%,rgba(148,163,184,0.22) {pos_entrada_pct:.1f}%,rgba(16,185,129,0.35) 100%);">
            <div style="position:absolute;left:{pos_entrada_pct:.1f}%;top:-2px;bottom:-2px;width:2px;background:#94A3B8;"></div>
            <div style="position:absolute;left:calc({pos_actual_pct:.1f}% - 7px);top:-3px;width:16px;height:16px;border-radius:50%;background:{color_dot};border:2px solid #FFFFFF;box-shadow:0 0 8px {color_dot};"></div>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px;font-size:12px;">
            <span style="color:#B6C0CE;">{html.escape(sub_estado)}</span>
            <span class="mono" style="color:{color_dot};font-weight:700;">Actual ${precio_actual:,.2f}</span>
        </div>
    </div>
    """
    md_html(bloque)
    
def render_banda_seguimiento_compacta_html(
    ticker: str,
    nombre_empresa: str,
    sector: str,
    es_posicion: bool,
    dias_cola: int,
    qty: float,
    entrada: float,
    precio_actual: float,
    stop_loss: Optional[float],
    take_profit: Optional[float],
    colchon_sl_pct: float,
    pnl_usd: float,
    mult_r_vivo: float,
    falta_tp_usd: float,
) -> None:
    """
    Fusiona la tarjeta lateral y el termómetro de recorrido en una sola banda horizontal
    compacta para liberar el 100% del ancho de pantalla al gráfico diario 1D.
    """
    qty_txt = f"{int(qty)}" if qty % 1 == 0 else f"{qty}"
    pill_estado = badge_html(
        "EN MERCADO" if es_posicion else f"EN COLA · {dias_cola}D",
        "pass" if es_posicion else "warn",
    )
    sl_txt = f"${stop_loss:,.2f}" if stop_loss else "No detectado"
    tp_txt = f"${take_profit:,.2f}" if take_profit else "No detectado"
    lbl_ent = "Entrada Ejec." if es_posicion else "Entrada Límite"
    lbl_res = "PnL Abierto" if es_posicion else "Meta TP1"
    color_res = ("#34D399" if pnl_usd >= 0 else "#F87171") if es_posicion else "#6EE7B7"
    val_res = f"${pnl_usd:+,.2f} ({mult_r_vivo:+.2f}R)" if es_posicion else f"+${falta_tp_usd:,.2f}"

    def _chip(k: str, v: str, c_val: str = "#E6EDF3") -> str:
        return (
            '<div style="background:#0E131D;border:1px solid #222C3F;border-radius:7px;padding:5px 10px;min-width:96px;">'
            f'<div style="font-size:10px;text-transform:uppercase;letter-spacing:0.05em;color:#8B949E;">{html.escape(k)}</div>'
            f'<div class="mono" style="font-size:12.5px;font-weight:700;color:{c_val};margin-top:1px;">{html.escape(v)}</div>'
            '</div>'
        )

    chips_html = "".join(
        [
            _chip("Cantidad", f"{qty_txt} acc."),
            _chip(lbl_ent, f"${entrada:,.2f}", "#93C5FD"),
            _chip("Precio Actual", f"${precio_actual:,.2f}", "#FDE68A"),
            _chip("Stop Loss", sl_txt, "#FCA5A5"),
            _chip("Take Profit", tp_txt, "#6EE7B7"),
            _chip("Colchón SL", f"{colchon_sl_pct:+.2f}%"),
            _chip(lbl_res, val_res, color_res),
        ]
    )

    termo_html = ""
    if stop_loss and take_profit and take_profit > stop_loss:
        rango_total = max(0.01, take_profit - stop_loss)
        pos_entrada_pct = min(95.0, max(5.0, ((entrada - stop_loss) / rango_total) * 100.0))
        pos_actual_pct = min(100.0, max(0.0, ((precio_actual - stop_loss) / rango_total) * 100.0))
        riesgo_unit = max(0.01, entrada - stop_loss)
        mult_r_bar = (precio_actual - entrada) / riesgo_unit

        if not es_posicion:
            dist_gatillo_pct = ((precio_actual - entrada) / entrada) * 100.0 if entrada > 0 else 0.0
            color_dot = "#38BDF8"
            sub_estado = f"En cola · Precio actual a {dist_gatillo_pct:+.2f}% de tu entrada límite (${entrada:,.2f})"
        else:
            color_dot = "#34D399" if precio_actual >= entrada else "#F87171"
            avance_tp_pct = (
                ((precio_actual - entrada) / max(0.01, take_profit - entrada)) * 100.0
                if precio_actual >= entrada
                else -((entrada - precio_actual) / riesgo_unit) * 100.0
            )
            sub_estado = f"Recorrido actual: {mult_r_bar:+.2f}R ({avance_tp_pct:+.1f}% hacia el objetivo)"

        termo_html = (
            '<div style="margin-top:9px;padding-top:8px;border-top:1px solid #1F283A;">'
            '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;font-size:11px;margin-bottom:5px;">'
            f'<span class="mono" style="color:#FCA5A5;font-weight:600;">SL ${stop_loss:,.2f} (-1R)</span>'
            f'<span style="color:#B6C0CE;">{html.escape(sub_estado)}</span>'
            f'<span class="mono" style="color:#6EE7B7;font-weight:700;">TP1 ${take_profit:,.2f}</span>'
            '</div>'
            f'<div style="position:relative;height:9px;border-radius:999px;background:linear-gradient(90deg,rgba(239,68,68,0.35) 0%,rgba(148,163,184,0.22) {pos_entrada_pct:.1f}%,rgba(16,185,129,0.35) 100%);">'
            f'<div style="position:absolute;left:{pos_entrada_pct:.1f}%;top:-2px;bottom:-2px;width:2px;background:#94A3B8;" title="Entrada ${entrada:,.2f}"></div>'
            f'<div style="position:absolute;left:calc({pos_actual_pct:.1f}% - 6px);top:-2.5px;width:14px;height:14px;border-radius:50%;background:{color_dot};border:2px solid #FFFFFF;box-shadow:0 0 7px {color_dot};"></div>'
            '</div>'
            '</div>'
        )

    panel = (
        '<div style="background:#121824;border:1px solid #263146;border-radius:11px;padding:11px 14px;margin:6px 0 10px 0;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">'
        '<div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">'
        f'<span style="font-family:\'JetBrains Mono\',monospace;font-size:19px;font-weight:800;color:#F0F6FC;">{html.escape(ticker)}</span>'
        f'<span style="font-size:12.5px;color:#94A3B8;">{html.escape(nombre_empresa)} · {html.escape(sector)}</span>'
        f'{pill_estado}'
        '</div>'
        f'<div style="display:flex;flex-wrap:wrap;gap:7px;align-items:center;">{chips_html}</div>'
        '</div>'
        f'{termo_html}'
        '</div>'
    )
    md_html(panel)

def verificar_acceso() -> bool:
    """Bloquea el panel con la contraseña configurada en st.secrets['auth']['password']."""
    if st.session_state.get("autenticado", False):
        return True

    clave_esperada = ""
    try:
        if "auth" in st.secrets:
            clave_esperada = str(st.secrets["auth"].get("password", "")).strip()
    except Exception:
        clave_esperada = ""

    _, col_centro, _ = st.columns([1.1, 1.4, 1.1])
    with col_centro:
        md_html(
            """
            <div class="inv-card" style="margin-top: 3rem; text-align: center; padding: 28px 24px 18px 24px;">
                <div class="inv-logo-mark" style="margin: 0 auto 12px auto;">⚡</div>
                <div class="inv-title" style="font-size: 24px;">Inver<span>Sync</span> · Swing Engine</div>
                <div class="inv-subtitle" style="margin-top: 6px;">Acceso Privado · Entorno Alpaca Paper Trading</div>
            </div>
            """
        )

        if not clave_esperada:
            st.error(
                "Acceso bloqueado por seguridad: falta configurar `[auth] password` "
                "en los Secrets de Streamlit Cloud."
            )
            return False

        with st.form("form_login_swing"):
            clave_ingresada = st.text_input("Contraseña de acceso", type="password")
            entrar = st.form_submit_button("Ingresar al Terminal", type="primary", use_container_width=True)

        if entrar:
            if hmac.compare_digest(clave_ingresada.strip(), clave_esperada):
                st.session_state["autenticado"] = True
                st.rerun()
            else:
                st.error("Credencial incorrecta. Verifica tu contraseña.")
    return False


@st.cache_data(ttl=900, show_spinner=False)
def cargar_datos_swingfolio(tickers: Tuple[str, ...]) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """Descarga y almacena en caché por 15 minutos las velas 1D del Swingfolio + SPY."""
    return descargar_velas_1d(list(tickers), periodo="2y")


@st.cache_data(ttl=900, show_spinner=False)
def cargar_ticker_individual_1d(ticker: str) -> Optional[pd.DataFrame]:
    """Descarga bajo demanda 2 años de velas diarias para búsquedas manuales o seguimiento."""
    datos_tk, _ = descargar_velas_1d([ticker], periodo="2y")
    return datos_tk.get(ticker.strip().upper())


@st.cache_data(ttl=60, show_spinner=False)
def obtener_cotizaciones_alpaca_iex(
    tickers: Tuple[str, ...],
    api_key: str,
    secret_key: str,
    mercado_abierto: bool,
) -> Dict[str, Dict[str, Optional[float]]]:
    """
    Consulta en lote los precios actuales vía Alpaca Market Data v2 (feed gratuito IEX),
    refrescando cada 60 segundos. Si un símbolo no figura, la app usa su último cierre 1D.
    """
    limpios = sorted({str(t).strip().upper() for t in tickers if t and str(t).strip()})
    if not limpios or not api_key or not secret_key:
        return {}

    headers = {
        "APCA-API-KEY-ID": api_key,
        "APCA-API-SECRET-KEY": secret_key,
        "Accept": "application/json",
    }
    resultado: Dict[str, Dict[str, Optional[float]]] = {}

    for idx in range(0, len(limpios), 50):
        lote = limpios[idx : idx + 50]
        try:
            resp = requests.get(
                "https://data.alpaca.markets/v2/stocks/snapshots",
                headers=headers,
                params={"symbols": ",".join(lote), "feed": "iex"},
                timeout=6,
            )
            if not resp.ok:
                continue
            payload = resp.json()
        except Exception:
            continue

        for sym, snap in (payload or {}).items():
            if not isinstance(snap, dict):
                continue
            trade_px = float((snap.get("latestTrade") or {}).get("p") or 0.0)
            daily_c = float((snap.get("dailyBar") or {}).get("c") or 0.0)
            prev_c = float((snap.get("prevDailyBar") or {}).get("c") or 0.0)

            px = trade_px if (mercado_abierto and trade_px > 0) else (daily_c if daily_c > 0 else trade_px)
            if px > 0:
                var_vivo = ((px - prev_c) / prev_c * 100.0) if prev_c > 0 else None
                resultado[sym.upper()] = {
                    "precio": round(px, 2),
                    "var_pct": round(var_vivo, 2) if var_vivo is not None else None,
                }
    return resultado


VENTANAS_GRAFICO_1D: Dict[str, int] = {
    "3M": 63,
    "6M": 126,
    "1A": 252,
    "2A": 504,
}


def _sync_estado_sesion(widget_key: str, state_key: str, es_bool: bool = True) -> None:
    """Sincroniza controles del gráfico hacia claves persistentes de st.session_state."""
    val = st.session_state.get(widget_key)
    if val is not None:
        st.session_state[state_key] = bool(val) if es_bool else str(val)


def render_controles_grafico_1d(
    prefijo: str,
    ventana_default: str = "6M",
    compacto: bool = False,
) -> Dict[str, Any]:
    """
    Barra modular en 2 filas sin recortes de texto ni íconos pegados al borde:
    - Fila 1: Selector temporal (3M · 6M · 1A · 2A)
    - Fila 2: 6 interruptores persistentes (EMAs, Canal ±1.5σ, Zonas SL/TP, Niveles S/R, Señales, Earnings E)
    """
    opciones_v = list(VENTANAS_GRAFICO_1D.keys())
    key_win_state = f"ventana_1d_{prefijo}"
    win_actual = str(st.session_state.get(key_win_state, ventana_default))
    if win_actual not in VENTANAS_GRAFICO_1D:
        win_actual = ventana_default if ventana_default in VENTANAS_GRAFICO_1D else "6M"
        st.session_state[key_win_state] = win_actual

    emas_val = bool(st.session_state.get("capa_emas_activa", True))
    canal_val = bool(st.session_state.get("capa_canal_activa", True))
    somb_val = bool(st.session_state.get("capa_sombreado_activa", True))
    sr_val = bool(st.session_state.get("sr_horizontales_activo", True))
    sig_val = bool(st.session_state.get("capa_senales_activa", True))
    earn_val = bool(st.session_state.get("capa_earnings_activa", True))

    win_sel = str(
        st.radio(
            "Ventana temporal",
            options=opciones_v,
            index=opciones_v.index(win_actual),
            horizontal=True,
            label_visibility="collapsed",
            key=f"rad_win_{prefijo}",
            on_change=_sync_estado_sesion,
            args=(f"rad_win_{prefijo}", key_win_state, False),
        )
    )

    def _tog_emas() -> bool:
        return bool(
            st.toggle(
                "EMAs",
                value=emas_val,
                key=f"tog_emas_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_emas_{prefijo}", "capa_emas_activa", True),
                help="Muestra u oculta las medias móviles exponenciales de 8, 21 y 50 sesiones.",
            )
        )

    def _tog_canal() -> bool:
        return bool(
            st.toggle(
                "Canal ±1.5σ",
                value=canal_val,
                key=f"tog_canal_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_canal_{prefijo}", "capa_canal_activa", True),
                help="Muestra u oculta las bandas diagonales de regresión (±1.5σ). Sugerencia: apágalo al activar S/R o en 1A/2A.",
            )
        )

    def _tog_somb() -> bool:
        return bool(
            st.toggle(
                "Zonas SL/TP",
                value=somb_val,
                key=f"tog_somb_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_somb_{prefijo}", "capa_sombreado_activa", True),
                help="Muestra u oculta el sombreado verde/rojo entre Entrada, TP1 y Stop Loss.",
            )
        )

    def _tog_sr() -> bool:
        return bool(
            st.toggle(
                "Zonas HeatMap",
                value=sr_val,
                key=f"tog_sr_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_sr_{prefijo}", "sr_horizontales_activo", True),
                help="Pinta franjas verdes de objetivo (R1-R3), franjas rojas de soporte (S1-S3) y la caja proyectada de Posible Entrada (POS) cuando el activo aún no dio gatillo hoy.",
            )
        )

    def _tog_sig() -> bool:
        return bool(
            st.toggle(
                "Señales",
                value=sig_val,
                key=f"tog_sig_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_sig_{prefijo}", "capa_senales_activa", True),
                help="Marca con triángulos/diamantes las velas pasadas donde se activó la estrategia (cruce 3 EMAs, rebote -1.5σ o doble confirmación).",
            )
        )

    def _tog_earn() -> bool:
        return bool(
            st.toggle(
                "Earnings E",
                value=earn_val,
                key=f"tog_earn_{prefijo}",
                on_change=_sync_estado_sesion,
                args=(f"tog_earn_{prefijo}", "capa_earnings_activa", True),
                help="Consulta la próxima fecha estimada de reporte trimestral y traza una línea vertical ámbar (E) si cae en la ventana visible.",
            )
        )

    if compacto:
        c1, c2, c3 = st.columns(3)
        with c1:
            mostrar_emas = _tog_emas()
        with c2:
            mostrar_canal = _tog_canal()
        with c3:
            sombrear_zonas = _tog_somb()
        c4, c5, c6 = st.columns(3)
        with c4:
            mostrar_sr = _tog_sr()
        with c5:
            mostrar_senales = _tog_sig()
        with c6:
            mostrar_earnings = _tog_earn()
    else:
        c1, c2, c3, c4, c5, c6 = st.columns([0.82, 1.08, 1.06, 1.22, 0.88, 1.05])
        with c1:
            mostrar_emas = _tog_emas()
        with c2:
            mostrar_canal = _tog_canal()
        with c3:
            sombrear_zonas = _tog_somb()
        with c4:
            mostrar_sr = _tog_sr()
        with c5:
            mostrar_senales = _tog_sig()
        with c6:
            mostrar_earnings = _tog_earn()

    return {
        "ventana": win_sel,
        "n_velas": int(VENTANAS_GRAFICO_1D[win_sel]),
        "mostrar_emas": mostrar_emas,
        "mostrar_canal": mostrar_canal,
        "sombrear_zonas": sombrear_zonas,
        "mostrar_sr": mostrar_sr,
        "mostrar_senales": mostrar_senales,
        "mostrar_earnings": mostrar_earnings,
    }


def _calcular_margen_derecho_bdays(n_barras_vis: int) -> int:
    """
    Mantiene aire suficiente para las píldoras del lado derecho en cualquier zoom,
    evitando que 2A genere ~6 meses de espacio vacío excesivo.
    """
    if n_barras_vis <= 80:
        return max(18, int(round(n_barras_vis * 0.24)))
    if n_barras_vis <= 150:
        return max(22, int(round(n_barras_vis * 0.18)))
    if n_barras_vis <= 280:
        return max(34, int(round(n_barras_vis * 0.15)))
    return min(72, max(48, int(round(n_barras_vis * 0.14))))


def _al_mismo_tz(ts_val: pd.Timestamp, ref_idx: pd.DatetimeIndex) -> pd.Timestamp:
    """Alinea la zona horaria de una fecha externa con el índice del DataFrame de velas."""
    ts = pd.Timestamp(ts_val)
    if ref_idx.tz is not None:
        if ts.tzinfo is None:
            return ts.tz_localize(ref_idx.tz)
        return ts.tz_convert(ref_idx.tz)
    if ts.tzinfo is not None:
        return ts.tz_localize(None)
    return ts


@st.cache_data(ttl=21600, show_spinner=False)
def _obtener_fecha_earnings_iso(ticker: str) -> Optional[str]:
    """
    Consulta y cachea (6h) únicamente la fecha ISO ('YYYY-MM-DD') del próximo Earnings
    vía Yahoo Finance. El conteo de días y sesiones NYSE se calcula en vivo fuera de caché
    para que nunca quede desfasado al cambiar el día en Nueva York.
    """
    tk = str(ticker or "").strip().upper()
    if not tk:
        return None

    try:
        import yfinance as yf
    except Exception:
        return None

    hoy_ny_ts = (
        pd.Timestamp(_risk_mod.hoy_mercado_ny())
        if hasattr(_risk_mod, "hoy_mercado_ny")
        else pd.Timestamp.today().normalize()
    )
    candidatas: List[pd.Timestamp] = []

    def _normalizar_fecha(raw: Any) -> Optional[pd.Timestamp]:
        if raw is None:
            return None
        try:
            ts = pd.to_datetime(raw)
            if pd.isna(ts):
                return None
            if getattr(ts, "tzinfo", None) is not None:
                try:
                    ts = ts.tz_convert("America/New_York").tz_localize(None)
                except Exception:
                    ts = ts.tz_localize(None)
            return ts.normalize()
        except Exception:
            return None

    try:
        t_obj = yf.Ticker(tk)
    except Exception:
        return None

    # Fuente 1: calendar (dict o DataFrame según versión de yfinance)
    try:
        cal = t_obj.calendar
        valores_raw: List[Any] = []
        if isinstance(cal, dict):
            ev = cal.get("Earnings Date")
            if isinstance(ev, (list, tuple, pd.Series, np.ndarray)):
                valores_raw.extend(list(ev))
            elif ev is not None:
                valores_raw.append(ev)
        elif isinstance(cal, pd.DataFrame) and not cal.empty:
            if "Earnings Date" in cal.index:
                valores_raw.extend(list(cal.loc["Earnings Date"].values.ravel()))
            elif "Earnings Date" in cal.columns:
                valores_raw.extend(list(cal["Earnings Date"].values.ravel()))
        for v in valores_raw:
            ts_ok = _normalizar_fecha(v)
            if ts_ok is not None and ts_ok >= hoy_ny_ts:
                candidatas.append(ts_ok)
    except Exception:
        pass

    # Fuente 2 (respaldo): get_earnings_dates(limit=6)
    if not candidatas:
        try:
            ed = t_obj.get_earnings_dates(limit=6)
            if isinstance(ed, pd.DataFrame) and not ed.empty:
                for idx_d in ed.index:
                    ts_ok = _normalizar_fecha(idx_d)
                    if ts_ok is not None and ts_ok >= hoy_ny_ts:
                        candidatas.append(ts_ok)
        except Exception:
            pass

    if not candidatas:
        return None

    return min(candidatas).strftime("%Y-%m-%d")


def obtener_proximo_earnings(ticker: str, horizonte_dias: int = 20) -> Dict[str, Any]:
    """
    Calcula en vivo los días calendario y sesiones hábiles REALES de NYSE (sin feriados)
    tomando como referencia la fecha actual en horario de Nueva York.
    """
    vacio: Dict[str, Any] = {"disponible": False}
    fecha_iso = _obtener_fecha_earnings_iso(ticker)
    if not fecha_iso:
        return vacio

    try:
        fecha_ts = pd.Timestamp(fecha_iso).normalize()
        fecha_d = fecha_ts.date()
    except Exception:
        return vacio

    if hasattr(_risk_mod, "contar_sesiones_nyse"):
        conteo = _risk_mod.contar_sesiones_nyse(fecha_d)
        dias_cal = int(conteo["dias_calendario"])
        ses_hab = int(conteo["sesiones_habiles"])
    else:
        hoy_fb = pd.Timestamp.today().normalize()
        dias_cal = int((fecha_ts - hoy_fb).days)
        ses_hab = int(len(pd.bdate_range(start=hoy_fb + pd.Timedelta(days=1), end=fecha_ts))) if fecha_ts > hoy_fb else 0

    if dias_cal < 0:
        return vacio

    hor = max(1, int(horizonte_dias))
    return {
        "disponible": True,
        "fecha": fecha_iso,
        "fecha_corta": fecha_ts.strftime("%d %b %Y"),
        "fecha_ts": fecha_ts,
        "dias_calendario": dias_cal,
        "sesiones_habiles": ses_hab,
        "alerta_inminente": ses_hab <= 5,
        "alerta_horizonte": ses_hab <= hor,
        "alerta_20d": ses_hab <= 20,
    }


def _contar_senales_ventana(df_1d: pd.DataFrame, n_velas: int) -> Dict[str, int]:
    """Cuenta las huellas de señales en la ventana visible para el resumen superior."""
    if df_1d is None or df_1d.empty:
        return {"ema": 0, "roja": 0, "doble": 0}
    df_ind = calcular_indicadores_1d(df_1d).tail(max(10, int(n_velas)))
    sig_ema = (
        df_ind["SIG_EMA_CRUCE"].fillna(False).astype(bool)
        if "SIG_EMA_CRUCE" in df_ind.columns
        else pd.Series(False, index=df_ind.index)
    )
    sig_roja = (
        df_ind["SIG_ZONA_ROJA_GIRO"].fillna(False).astype(bool)
        if "SIG_ZONA_ROJA_GIRO" in df_ind.columns
        else pd.Series(False, index=df_ind.index)
    )
    doble = sig_ema & sig_roja
    return {
        "ema": int((sig_ema & ~doble).sum()),
        "roja": int((sig_roja & ~doble).sum()),
        "doble": int(doble.sum()),
    }


def _formatear_resumen_capas_html(
    niveles_sr: Dict[str, List[Dict[str, Any]]],
    mostrar_sr: bool,
    mostrar_senales: bool,
    conteo_sig: Dict[str, int],
    mostrar_earnings: bool,
    info_earnings: Optional[Dict[str, Any]],
    horizonte_dias: int = 20,
) -> str:
    """Resumen compacto con Earnings (E) exacto NYSE, conteo de señales previas y S/R activos."""
    partes: List[str] = []

    if mostrar_earnings:
        if info_earnings and info_earnings.get("disponible"):
            f_txt = html.escape(str(info_earnings.get("fecha_corta", "")))
            dias_c = int(info_earnings.get("dias_calendario", 0))
            ses_h = int(info_earnings.get("sesiones_habiles", 0))
            if ses_h <= 5:
                partes.append(
                    f'<span style="color:#FECACA;background:rgba(239,68,68,0.18);border:1px solid rgba(248,113,113,0.50);border-radius:6px;padding:1px 7px;">'
                    f'<b>⛔ Earnings (E) INMINENTE:</b> <span class="mono">{f_txt}</span> · {dias_c}d ({ses_h} ses. NYSE)</span>'
                )
            elif ses_h <= max(1, int(horizonte_dias)):
                partes.append(
                    f'<span style="color:#FDE68A;background:rgba(245,158,11,0.16);border:1px solid rgba(251,191,36,0.45);border-radius:6px;padding:1px 7px;">'
                    f'<b>⚠ Earnings (E):</b> <span class="mono">{f_txt}</span> · {dias_c}d ({ses_h} ses. NYSE — dentro de {int(horizonte_dias)} ses.)</span>'
                )
            else:
                partes.append(
                    f'<span><b style="color:#FBBF24;">Earnings (E):</b> <span class="mono">{f_txt}</span> '
                    f'<span style="color:#6E7681;">(en {dias_c}d / {ses_h} ses. NYSE)</span></span>'
                )
        else:
            partes.append('<span style="color:#6E7681;"><b>Earnings (E):</b> Sin fecha confirmada</span>')

    if mostrar_senales:
        c_e = int(conteo_sig.get("ema", 0))
        c_r = int(conteo_sig.get("roja", 0))
        c_d = int(conteo_sig.get("doble", 0))
        partes.append(
            '<span><b style="color:#CBD5E1;">Señales en ventana:</b> '
            f'<span class="mono" style="color:#10B981;">▲ {c_e} EMA</span> · '
            f'<span class="mono" style="color:#38BDF8;">▲ {c_r} -1.5σ</span> · '
            f'<span class="mono" style="color:#FBBF24;">◆ {c_d} Doble</span></span>'
        )

    if mostrar_sr:
        res = niveles_sr.get("resistencias", [])
        sup = niveles_sr.get("soportes", [])
        txt_r = (
            " · ".join(f'${n["precio"]:,.2f} <span style="color:#6E7681;">({n["fecha"].strftime("%d %b")})</span>' for n in res)
            if res
            else "Sin techos"
        )
        txt_s = (
            " · ".join(f'${n["precio"]:,.2f} <span style="color:#6E7681;">({n["fecha"].strftime("%d %b")})</span>' for n in sup)
            if sup
            else "Sin pisos"
        )
        partes.append(f'<span><b style="color:#34D399;">Techos:</b> <span class="mono">{txt_r}</span></span>')
        partes.append(f'<span><b style="color:#F87171;">Pisos:</b> <span class="mono">{txt_s}</span></span>')

    if not partes:
        return ""

    return (
        '<div style="padding:2px 0 6px 0;font-size:12px;color:#CBD5E1;display:flex;flex-wrap:wrap;align-items:center;gap:12px;">'
        + "".join(partes)
        + "</div>"
    )


def _agrupar_niveles_pivote(
    pivotes: List[Tuple[pd.Timestamp, float]],
    es_resistencia: bool,
    tol_pct: float,
    max_niveles: int,
) -> List[Dict[str, Any]]:
    """Fusiona pivotes cercanos (<= tol_pct) y conserva los más próximos al precio actual."""
    if not pivotes:
        return []
    ordenados = sorted(pivotes, key=lambda x: x[1], reverse=(not es_resistencia))
    grupos: List[Dict[str, Any]] = []
    for fecha, precio in ordenados:
        asignado = False
        for g in grupos:
            if abs(precio - g["precio"]) / max(0.01, g["precio"]) <= tol_pct:
                g["precio"] = max(g["precio"], precio) if es_resistencia else min(g["precio"], precio)
                if fecha < g["fecha"]:
                    g["fecha"] = fecha
                g["toques"] += 1
                asignado = True
                break
        if not asignado:
            grupos.append({"fecha": fecha, "precio": float(precio), "toques": 1})
    grupos.sort(key=lambda g: g["precio"], reverse=(not es_resistencia))
    return grupos[:max_niveles]


def calcular_niveles_horizontales_pendientes(
    df_1d: pd.DataFrame,
    precio_ref: Optional[float] = None,
    ventana: int = 5,
    max_por_lado: int = 3,
    tol_pct: float = 0.01,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Detecta niveles horizontales activos/pendientes estilo HeatMap sobre el historial completo:
    - Techos verdes (resistencias): máximos pivote (ventana velas por lado) aún no superados.
    - Pisos rojos (soportes): mínimos pivote (ventana velas por lado) aún no perforados.
    """
    vacio: Dict[str, List[Dict[str, Any]]] = {"resistencias": [], "soportes": []}
    if df_1d is None or df_1d.empty or len(df_1d) < (2 * ventana + 5):
        return vacio
    if "High" not in df_1d.columns or "Low" not in df_1d.columns or "Close" not in df_1d.columns:
        return vacio

    highs = pd.to_numeric(df_1d["High"], errors="coerce").to_numpy(dtype=float)
    lows = pd.to_numeric(df_1d["Low"], errors="coerce").to_numpy(dtype=float)
    closes = pd.to_numeric(df_1d["Close"], errors="coerce").to_numpy(dtype=float)
    fechas = df_1d.index

    valid_c = closes[np.isfinite(closes)]
    if len(valid_c) == 0:
        return vacio
    ref = float(precio_ref) if (precio_ref and precio_ref > 0) else float(valid_c[-1])

    n = len(df_1d)
    res_raw: List[Tuple[pd.Timestamp, float]] = []
    sup_raw: List[Tuple[pd.Timestamp, float]] = []

    for i in range(ventana, n - ventana):
        hi = highs[i]
        lo = lows[i]
        if not (np.isfinite(hi) and np.isfinite(lo)):
            continue

        left_h = highs[i - ventana : i]
        right_h = highs[i + 1 : i + ventana + 1]
        if np.isfinite(left_h).all() and np.isfinite(right_h).all():
            if hi >= np.max(left_h) and hi > np.max(right_h):
                fut_h = highs[i + 1 :]
                if hi > ref and np.isfinite(fut_h).any() and np.nanmax(fut_h) <= hi:
                    res_raw.append((fechas[i], float(hi)))

        left_l = lows[i - ventana : i]
        right_l = lows[i + 1 : i + ventana + 1]
        if np.isfinite(left_l).all() and np.isfinite(right_l).all():
            if lo <= np.min(left_l) and lo < np.min(right_l):
                fut_l = lows[i + 1 :]
                if lo < ref and np.isfinite(fut_l).any() and np.nanmin(fut_l) >= lo:
                    sup_raw.append((fechas[i], float(lo)))

    resistencias = _agrupar_niveles_pivote(res_raw, es_resistencia=True, tol_pct=tol_pct, max_niveles=max_por_lado)
    soportes = _agrupar_niveles_pivote(sup_raw, es_resistencia=False, tol_pct=tol_pct, max_niveles=max_por_lado)
    return {"resistencias": resistencias, "soportes": soportes}


def _formatear_resumen_sr_html(
    niveles_sr: Dict[str, List[Dict[str, Any]]],
    mostrar_sr: bool,
) -> str:
    """Resumen compacto de 1 línea junto al interruptor ON/OFF de niveles horizontales."""
    if not mostrar_sr:
        return (
            '<div style="padding-top:4px;font-size:12px;color:#8B949E;">'
            'Capa apagada · Actívala para proyectar hasta 3 techos (verdes) y 3 pisos (rojos) activos no perforados.'
            '</div>'
        )
    res = niveles_sr.get("resistencias", [])
    sup = niveles_sr.get("soportes", [])
    txt_r = (
        " · ".join(f'${n["precio"]:,.2f} <span style="color:#6E7681;">({n["fecha"].strftime("%d %b")})</span>' for n in res)
        if res
        else "Sin techos pendientes"
    )
    txt_s = (
        " · ".join(f'${n["precio"]:,.2f} <span style="color:#6E7681;">({n["fecha"].strftime("%d %b")})</span>' for n in sup)
        if sup
        else "Sin pisos pendientes"
    )
    return (
        '<div style="padding-top:3px;font-size:12px;color:#CBD5E1;display:flex;flex-wrap:wrap;gap:14px;">'
        f'<span><b style="color:#34D399;">Techos:</b> <span class="mono">{txt_r}</span></span>'
        f'<span><b style="color:#F87171;">Pisos:</b> <span class="mono">{txt_s}</span></span>'
        '</div>'
    )


def _calcular_posiciones_pildoras(
    items: List[Dict[str, Any]],
    y_min: float,
    y_max: float,
    altura_panel_px: float = 340.0,
    min_gap_px: float = 22.0,
) -> List[Dict[str, Any]]:
    """
    Separa verticalmente las etiquetas píldora del margen derecho para evitar colisiones.
    Mantiene el orden real de menor a mayor precio dentro de [y_min, y_max].
    """
    if not items:
        return []
    span = max(0.01, float(y_max) - float(y_min))
    min_gap_y = (min_gap_px / max(120.0, altura_panel_px)) * span
    pad_borde = min_gap_y * 0.55

    ordenados = [dict(it) for it in sorted(items, key=lambda d: float(d["y_real"]))]
    n = len(ordenados)
    max_gap_posible = max(0.0, (span - 2.0 * pad_borde) / max(1, n - 1))
    gap = min(min_gap_y, max_gap_posible) if n > 1 else min_gap_y

    ys = [
        min(y_max - pad_borde, max(y_min + pad_borde, float(it["y_real"])))
        for it in ordenados
    ]

    for _ in range(15):
        for i in range(1, n):
            if ys[i] - ys[i - 1] < gap:
                medio = 0.5 * (ys[i] + ys[i - 1])
                ys[i - 1] = medio - 0.5 * gap
                ys[i] = medio + 0.5 * gap
        if ys[0] < y_min + pad_borde:
            ys[0] = y_min + pad_borde
            for i in range(1, n):
                if ys[i] < ys[i - 1] + gap:
                    ys[i] = ys[i - 1] + gap
        if ys[-1] > y_max - pad_borde:
            ys[-1] = y_max - pad_borde
            for i in range(n - 2, -1, -1):
                if ys[i] > ys[i + 1] - gap:
                    ys[i] = ys[i + 1] - gap

    for it, y_adj in zip(ordenados, ys):
        it["y_label"] = float(y_adj)
        it["desplazada"] = abs(float(y_adj) - float(it["y_real"])) > (span * 0.004)
    return ordenados

# ==============================================================================
# SEMÁFORO DE ROTACIÓN SECTORIAL CON ETFs (ENFOQUE TOP-DOWN)
# ==============================================================================
MAPA_SECTOR_ETF: Dict[str, str] = {
    "Semiconductores y Hardware": "XLK",
    "Software y Nube": "XLK",
    "Comunicación Digital": "XLC",
    "Consumo Discrecional": "XLY",
    "Consumo Básico": "XLP",
    "Financiero": "XLF",
    "Salud": "XLV",
    "Energía": "XLE",
    "Industriales": "XLI",
    "Materiales e Infraestructura": "XLB",
}

CATALOGO_ETFS_SECTORIALES: Dict[str, str] = {
    "XLP": "Consumo Básico",
    "XLV": "Salud",
    "XLI": "Industriales",
    "XLK": "Tecnología",
    "XLF": "Financiero",
    "XLE": "Energía",
    "XLY": "Consumo Discrec.",
    "XLC": "Comunicación",
    "XLB": "Materiales*",
}


@st.cache_data(ttl=1800, show_spinner=False)
def cargar_datos_etfs_sectoriales(tickers_etfs: Tuple[str, ...]) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """
    Descarga y cachea (30 min) las velas 1D de los 9 ETFs sectoriales + SPY
    usando el motor híbrido (Alpaca + Yahoo) del Swingfolio.
    """
    lista = sorted({str(t).strip().upper() for t in tickers_etfs if t and str(t).strip()} | {"SPY"})
    return descargar_velas_1d(lista, periodo="1y")


def evaluar_rotacion_sectorial(
    datos_etfs: Dict[str, pd.DataFrame],
    df_radar: Optional[pd.DataFrame] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Evalúa cada ETF sectorial por tendencia (EMA 21/50), fuerza relativa vs SPY (20 ses.),
    RSI (14) y Z-Score (100 ses.). Devuelve (df_sectores_ordenado, resumen_spy).
    """
    def _ret_n(closes: pd.Series, n: int) -> float:
        if len(closes) <= n:
            return 0.0
        base = float(closes.iloc[-(n + 1)])
        ult = float(closes.iloc[-1])
        return ((ult - base) / base) * 100.0 if base > 0 else 0.0

    # 1. Benchmark SPY (Clima del Mercado General)
    spy_info: Dict[str, Any] = {
        "disponible": False,
        "cierre": 0.0,
        "var_1d": 0.0,
        "ret_5d": 0.0,
        "ret_20d": 0.0,
        "tendencia": "MIXTA",
        "estado": "RÉGIMEN MIXTO",
        "variante": "warn",
        "fecha": "",
    }
    df_spy_raw = datos_etfs.get("SPY")
    if df_spy_raw is not None and len(df_spy_raw) >= 55:
        df_spy = calcular_indicadores_1d(df_spy_raw)
        c_spy = df_spy["Close"]
        ult_spy = float(c_spy.iloc[-1])
        e21_s = float(df_spy["EMA_21"].iloc[-1])
        e50_s = float(df_spy["EMA_50"].iloc[-1])
        if ult_spy > e21_s and ult_spy > e50_s:
            t_spy, est_spy, var_spy = "ALCISTA", "VIENTO A FAVOR", "pass"
        elif ult_spy < e21_s and ult_spy < e50_s:
            t_spy, est_spy, var_spy = "BAJISTA", "PRESIÓN BAJISTA", "block"
        else:
            t_spy, est_spy, var_spy = "MIXTA", "RÉGIMEN MIXTO", "warn"

        spy_info = {
            "disponible": True,
            "cierre": round(ult_spy, 2),
            "var_1d": round(_ret_n(c_spy, 1), 2),
            "ret_5d": round(_ret_n(c_spy, 5), 2),
            "ret_20d": round(_ret_n(c_spy, 20), 2),
            "tendencia": t_spy,
            "estado": est_spy,
            "variante": var_spy,
            "fecha": df_spy.index[-1].strftime("%Y-%m-%d"),
        }

    spy_ret_20d = float(spy_info["ret_20d"])

    # 2. Cruzar conteo de señales activas y en vigilancia desde df_radar
    conteo_senales: Dict[str, int] = {k: 0 for k in CATALOGO_ETFS_SECTORIALES}
    conteo_vig: Dict[str, int] = {k: 0 for k in CATALOGO_ETFS_SECTORIALES}
    if df_radar is not None and not df_radar.empty and "Sector" in df_radar.columns and "Prioridad" in df_radar.columns:
        for _, r in df_radar.iterrows():
            etf_r = MAPA_SECTOR_ETF.get(str(r.get("Sector", "")), "")
            if etf_r not in conteo_senales:
                continue
            pri_r = int(r.get("Prioridad", 99))
            if pri_r <= 3:
                conteo_senales[etf_r] += 1
            elif pri_r == 4:
                conteo_vig[etf_r] += 1

    # 3. Clasificar cada ETF sectorial
    filas: List[Dict[str, Any]] = []
    for etf, nombre_sec in CATALOGO_ETFS_SECTORIALES.items():
        df_raw = datos_etfs.get(etf)
        if df_raw is None or len(df_raw) < 55:
            continue

        df_i = calcular_indicadores_1d(df_raw)
        closes = df_i["Close"]
        cierre = float(closes.iloc[-1])
        var_1d = _ret_n(closes, 1)
        ret_5d = _ret_n(closes, 5)
        ret_20d = _ret_n(closes, 20)
        rs_20d = ret_20d - spy_ret_20d if spy_info["disponible"] else ret_20d

        ema21 = float(df_i["EMA_21"].iloc[-1])
        ema50 = float(df_i["EMA_50"].iloc[-1])
        rsi_val = float(df_i["RSI_14"].iloc[-1]) if pd.notna(df_i["RSI_14"].iloc[-1]) else 50.0
        z_val = float(df_i["Z_SCORE"].iloc[-1]) if pd.notna(df_i["Z_SCORE"].iloc[-1]) else 0.0

        if cierre > ema21 and cierre > ema50:
            tendencia = "ALCISTA"
        elif cierre < ema21 and cierre < ema50:
            tendencia = "BAJISTA"
        else:
            tendencia = "MIXTA"

        if tendencia == "ALCISTA" and rs_20d >= 0.0:
            semaforo, variante, prioridad = "VIENTO A FAVOR", "pass", 1
        elif (z_val <= -1.2) or (tendencia != "ALCISTA" and rsi_val <= 38.0):
            semaforo, variante, prioridad = "ZONA DE GIRO", "info", 2
        elif tendencia == "BAJISTA" and rs_20d < 0.0:
            semaforo, variante, prioridad = "PRESIÓN BAJISTA", "block", 4
        else:
            semaforo, variante, prioridad = "NEUTRO / MIXTO", "warn", 3

        filas.append(
            {
                "ETF": etf,
                "Sector": nombre_sec,
                "Semáforo": semaforo,
                "Variante": variante,
                "Prioridad_Sec": prioridad,
                "Extendido": bool(z_val >= 1.5),
                "Tendencia": tendencia,
                "Cierre ($)": round(cierre, 2),
                "Var 1D (%)": round(var_1d, 2),
                "Ret 5d (%)": round(ret_5d, 2),
                "Ret 20d (%)": round(ret_20d, 2),
                "RS 20d (pp)": round(rs_20d, 2),
                "RSI 14": round(rsi_val, 1),
                "Z-Score": round(z_val, 2),
                "Señales": int(conteo_senales.get(etf, 0)),
                "Vigilancia": int(conteo_vig.get(etf, 0)),
                "Fecha": df_i.index[-1].strftime("%Y-%m-%d"),
            }
        )

    if not filas:
        return pd.DataFrame(), spy_info

    df_sec = pd.DataFrame(filas)
    df_sec["_sort_sec"] = np.where(df_sec["Prioridad_Sec"] == 2, df_sec["Z-Score"], -df_sec["RS 20d (pp)"])
    df_sec = df_sec.sort_values(by=["Prioridad_Sec", "_sort_sec", "ETF"], ascending=[True, True, True])
    return df_sec.drop(columns=["_sort_sec"]).reset_index(drop=True), spy_info


def construir_mapa_rotacion_plotly(df_sec: pd.DataFrame) -> go.Figure:
    """
    Mapa de 4 cuadrantes estilo RRG adaptado a InverSync:
    - Eje X: Z-Score 100d (descuento a la izquierda ↔ extendido a la derecha)
    - Eje Y: Fuerza Relativa vs SPY en 20 sesiones (puntos porcentuales)
    """
    fig = go.Figure()
    color_map = {"pass": "#34D399", "info": "#38BDF8", "warn": "#FBBF24", "block": "#F87171"}

    z_abs_max = max(2.2, float(df_sec["Z-Score"].abs().max()) + 0.55)
    rs_abs_max = max(4.0, float(df_sec["RS 20d (pp)"].abs().max()) + 1.5)

    for _, row in df_sec.iterrows():
        c_pt = color_map.get(str(row["Variante"]), "#94A3B8")
        n_act = int(row["Señales"]) + int(row["Vigilancia"])
        sz = 18 if n_act >= 2 else 15 if n_act == 1 else 12
        fig.add_trace(
            go.Scatter(
                x=[float(row["Z-Score"])],
                y=[float(row["RS 20d (pp)"])],
                mode="markers+text",
                showlegend=False,
                text=[f"<b>{row['ETF']}</b>"],
                textposition="top center",
                textfont=dict(size=11, color="#E6EDF3", family="JetBrains Mono, monospace"),
                marker=dict(size=sz, color=c_pt, line=dict(color="#0E1117", width=1.5)),
                hovertemplate=(
                    f"<b>{row['ETF']} · {html.escape(str(row['Sector']))}</b><br>"
                    f"Semáforo: {row['Semáforo']}<br>"
                    f"RS 20d vs SPY: {float(row['RS 20d (pp)']):+.2f} pp<br>"
                    f"Ret 5d: {float(row['Ret 5d (%)']):+.2f}% · Ret 20d: {float(row['Ret 20d (%)']):+.2f}%<br>"
                    f"RSI 14: {float(row['RSI 14']):.1f} · Z-Score: {float(row['Z-Score']):+.2f}σ<br>"
                    f"Señales: {int(row['Señales'])} · Vigilancia: {int(row['Vigilancia'])}<extra></extra>"
                ),
            )
        )

    fig.add_shape(type="rect", x0=0, x1=z_abs_max, y0=0, y1=rs_abs_max, fillcolor="rgba(16,185,129,0.06)", line_width=0, layer="below")
    fig.add_shape(type="rect", x0=-z_abs_max, x1=-1.2, y0=-rs_abs_max, y1=rs_abs_max, fillcolor="rgba(56,189,248,0.05)", line_width=0, layer="below")
    fig.add_hline(y=0, line_dash="dash", line_color="rgba(148,163,184,0.35)", line_width=1.0)
    fig.add_vline(x=0, line_dash="dash", line_color="rgba(148,163,184,0.35)", line_width=1.0)
    fig.add_vline(x=-1.2, line_dash="dot", line_color="rgba(56,189,248,0.45)", line_width=1.0)
    fig.add_vline(x=1.5, line_dash="dot", line_color="rgba(251,191,36,0.45)", line_width=1.0)

    for qx, qy, qtxt, qcol, xa in [
        (0.98, 0.96, "LÍDERES (RS > 0 · Alto impulso)", "#34D399", "right"),
        (0.02, 0.96, "DESCUENTO + RS > 0", "#38BDF8", "left"),
        (0.02, 0.04, "ZONA DE GIRO (Z ≤ -1.2σ)", "#38BDF8", "left"),
        (0.98, 0.04, "DEBILITÁNDOSE (RS < 0)", "#F87171", "right"),
    ]:
        fig.add_annotation(
            x=qx, y=qy, xref="paper", yref="paper", text=qtxt,
            showarrow=False, xanchor=xa, yanchor="middle",
            font=dict(size=10, color=qcol),
        )

    aplicar_layout_plotly_oscuro(fig, altura=360, titulo="Mapa de Rotación Sectorial (Fuerza Relativa 20d vs Z-Score 100d)")
    fig.update_layout(margin=dict(l=52, r=24, t=46, b=46))
    fig.update_xaxes(title_text="Z-Score 100 sesiones (← Descuento · Extendido →)", range=[-z_abs_max, z_abs_max], zeroline=False)
    fig.update_yaxes(title_text="Fuerza Relativa vs SPY (20d, pp)", range=[-rs_abs_max, rs_abs_max], zeroline=False)
    return fig


def _render_tarjetas_semaforo_html(df_sec: pd.DataFrame, spy_info: Dict[str, Any]) -> str:
    """Construye la cinta de SPY + grid compacto 3×3 en una sola línea HTML segura para Streamlit."""
    borde_map = {"pass": "#34D399", "info": "#38BDF8", "warn": "#FBBF24", "block": "#F87171"}

    n_fav = int((df_sec["Prioridad_Sec"] == 1).sum())
    n_giro = int((df_sec["Prioridad_Sec"] == 2).sum())
    n_mix = int((df_sec["Prioridad_Sec"] == 3).sum())
    n_baj = int((df_sec["Prioridad_Sec"] == 4).sum())

    spy_pill = badge_html(html.escape(str(spy_info.get("estado", "RÉGIMEN MIXTO"))), str(spy_info.get("variante", "warn")))
    spy_var_c = "#34D399" if float(spy_info.get("var_1d", 0.0)) >= 0 else "#F87171"
    spy_20_c = "#34D399" if float(spy_info.get("ret_20d", 0.0)) >= 0 else "#F87171"
    spy_line = (
        '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;background:#131823;border:1px solid #2A2E39;border-radius:10px;padding:10px 14px;margin-bottom:10px;">'
        '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;">'
        '<span style="font-family:\'JetBrains Mono\',monospace;font-weight:700;font-size:13px;color:#E6EDF3;">SPY (S&amp;P 500)</span>'
        f'{spy_pill}'
        f'<span class="mono" style="font-size:12px;color:#CBD5E1;">${float(spy_info.get("cierre", 0.0)):,.2f} <span style="color:{spy_var_c};">({float(spy_info.get("var_1d", 0.0)):+.2f}% 1D)</span> · 20d <span style="color:{spy_20_c};">{float(spy_info.get("ret_20d", 0.0)):+.2f}%</span></span>'
        '</div>'
        '<div class="mono" style="font-size:11.5px;color:#9CA3AF;display:flex;flex-wrap:wrap;gap:12px;">'
        f'<span><b style="color:#34D399;">{n_fav}</b> Favor</span>'
        f'<span><b style="color:#38BDF8;">{n_giro}</b> Giro</span>'
        f'<span><b style="color:#FBBF24;">{n_mix}</b> Mixto</span>'
        f'<span><b style="color:#F87171;">{n_baj}</b> Bajista</span>'
        '</div>'
        '</div>'
    )

    cards: List[str] = []
    for _, row in df_sec.iterrows():
        etf = html.escape(str(row["ETF"]))
        sec_n = html.escape(str(row["Sector"]))
        var_i = str(row["Variante"])
        borde_c = borde_map.get(var_i, "#2A2E39")
        pill = badge_html(html.escape(str(row["Semáforo"])), var_i)
        ext_badge = f'{badge_html("Z ≥ +1.5σ", "warn")}' if bool(row.get("Extendido", False)) else ""
        v1d = float(row["Var 1D (%)"])
        rs20 = float(row["RS 20d (pp)"])
        r5 = float(row["Ret 5d (%)"])
        r20 = float(row["Ret 20d (%)"])
        c_v1d = "#34D399" if v1d >= 0 else "#F87171"
        c_rs = "#34D399" if rs20 >= 0 else "#F87171"
        n_s = int(row["Señales"])
        n_v = int(row["Vigilancia"])
        if n_s > 0 or n_v > 0:
            pie_rad = f'<span style="color:#34D399;font-weight:600;">{n_s} señal{"es" if n_s != 1 else ""}</span> · <span style="color:#CBD5E1;">{n_v} vig.</span>'
        else:
            pie_rad = '<span style="color:#6E7681;">Sin señales hoy</span>'

        cards.append(
            f'<div style="background:#161B26;border:1px solid #2A2E39;border-left:3px solid {borde_c};border-radius:10px;padding:11px 13px;">'
            '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:6px;margin-bottom:6px;">'
            f'<div><span style="font-family:\'JetBrains Mono\',monospace;font-size:15px;font-weight:700;color:#E6EDF3;">{etf}</span> <span style="font-size:11.5px;color:#8B949E;">{sec_n}</span></div>'
            f'<span class="mono" style="font-size:12px;color:{c_v1d};font-weight:600;">{v1d:+.2f}%</span>'
            '</div>'
            f'<div style="margin-bottom:8px;display:flex;flex-wrap:wrap;gap:5px;align-items:center;">{pill}{ext_badge}</div>'
            '<div style="display:flex;justify-content:space-between;font-size:11px;color:#9CA3AF;border-top:1px solid rgba(42,46,57,0.65);padding-top:6px;">'
            f'<span>RS 20d: <b class="mono" style="color:{c_rs};">{rs20:+.2f}pp</b></span>'
            f'<span class="mono">5d {r5:+.1f}% · 20d {r20:+.1f}%</span>'
            '</div>'
            '<div style="display:flex;justify-content:space-between;font-size:11px;color:#8B949E;margin-top:4px;">'
            f'<span class="mono">RSI {float(row["RSI 14"]):.0f} · Z {float(row["Z-Score"]):+.2f}σ</span>'
            f'<span>{pie_rad}</span>'
            '</div>'
            '</div>'
        )

    grid_html = (
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px;margin-bottom:6px;">'
        + "".join(cards)
        + "</div>"
    )
    return spy_line + grid_html


def render_semaforo_rotacion_sectorial(df_radar: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """
    Dibuja el Semáforo de Rotación Sectorial en 01 · Radar y Buscador (sin expanders anidados).
    Devuelve {'etf_map': {etf: dict}, 'priorizar': bool, 'etf_filtro': str}.
    """
    vacio = {"etf_map": {}, "priorizar": False, "etf_filtro": "Todos los sectores"}
    with st.spinner("Actualizando semáforo sectorial de ETFs..."):
        datos_etfs, fallidos_etf = cargar_datos_etfs_sectoriales(tuple(sorted(CATALOGO_ETFS_SECTORIALES.keys())))

    df_sec, spy_info = evaluar_rotacion_sectorial(datos_etfs, df_radar=df_radar)
    if df_sec.empty:
        st.caption("Semáforo sectorial temporalmente no disponible (sin velas suficientes de ETFs).")
        return vacio

    etf_map = {str(r["ETF"]): dict(r) for _, r in df_sec.iterrows()}

    with st.expander("Semáforo de Rotación Sectorial (ETFs SPDR vs. SPY) — Enfoque Top-Down", expanded=True):
        st.markdown(_render_tarjetas_semaforo_html(df_sec, spy_info), unsafe_allow_html=True)
        if fallidos_etf:
            st.caption(f"ETFs sin datos completos en esta consulta: {', '.join(fallidos_etf)}")
        st.caption(
            "Semiconductores y Software comparten `XLK`; `XLB` actúa como proxy principal de Materiales e Infraestructura "
            "(`NEE` pertenece a Utilities/XLU y `AMT` a Real Estate/XLRE). Prioriza señales en sectores **VIENTO A FAVOR** (tendencia alcista + RS ≥ 0) "
            "o en **ZONA DE GIRO** (descuento `Z ≤ -1.2σ`)."
        )

        c_rot1, c_rot2, c_rot3 = st.columns([1.25, 1.05, 1.45])
        with c_rot1:
            priorizar_sec = st.toggle(
                "Priorizar por viento sectorial",
                value=bool(st.session_state.get("radar_priorizar_sector", False)),
                key="tog_radar_priorizar_sec",
                help="Reordena el Panel General colocando primero los activos cuyos ETFs están en VIENTO A FAVOR o ZONA DE GIRO dentro de cada nivel de señal.",
            )
            st.session_state["radar_priorizar_sector"] = bool(priorizar_sec)
        with c_rot2:
            ver_mapa = st.toggle(
                "Ver mapa RS vs. Z-Score",
                value=bool(st.session_state.get("radar_ver_mapa_rrg", False)),
                key="tog_radar_ver_mapa_rrg",
                help="Muestra el gráfico de 4 cuadrantes (Fuerza Relativa vs. SPY frente al Z-Score de 100 sesiones).",
            )
            st.session_state["radar_ver_mapa_rrg"] = bool(ver_mapa)
        with c_rot3:
            opciones_etf = ["Todos los sectores"] + [
                f"{etf} · {nom}" for etf, nom in CATALOGO_ETFS_SECTORIALES.items()
            ]
            etf_filtro = st.selectbox(
                "Filtrar Radar por ETF / Sector",
                options=opciones_etf,
                label_visibility="collapsed",
                key="sel_filtro_etf_radar",
            )

        if ver_mapa:
            st.plotly_chart(construir_mapa_rotacion_plotly(df_sec), use_container_width=True)

    return {
        "etf_map": etf_map,
        "priorizar": bool(priorizar_sec),
        "etf_filtro": str(etf_filtro).split(" · ")[0] if etf_filtro != "Todos los sectores" else "Todos los sectores",
    }


def enriquecer_radar_con_sectores(
    df_base: pd.DataFrame,
    info_sectores: Dict[str, Any],
) -> pd.DataFrame:
    """Agrega columnas 'ETF' y 'Clima Sector', filtra por ETF y opcionalmente prioriza por rotación."""
    if df_base is None or df_base.empty:
        return df_base
    out = df_base.copy()
    etf_map = info_sectores.get("etf_map") or {}

    etfs_col: List[str] = []
    clima_col: List[str] = []
    pri_sec_col: List[int] = []
    rs_col: List[float] = []

    for sec_raw in out["Sector"].astype(str):
        etf_k = MAPA_SECTOR_ETF.get(sec_raw, "")
        etfs_col.append(etf_k if etf_k else "—")
        meta = etf_map.get(etf_k)
        if meta:
            clima_col.append(str(meta["Semáforo"]))
            pri_sec_col.append(int(meta["Prioridad_Sec"]))
            rs_col.append(float(meta["RS 20d (pp)"]))
        else:
            clima_col.append("—")
            pri_sec_col.append(5)
            rs_col.append(-999.0)

    out["ETF"] = etfs_col
    out["Clima Sector"] = clima_col
    out["_pri_sec"] = pri_sec_col
    out["_rs_sec"] = rs_col

    etf_flt = str(info_sectores.get("etf_filtro", "Todos los sectores"))
    if etf_flt != "Todos los sectores":
        out = out[out["ETF"] == etf_flt].copy()

    if info_sectores.get("priorizar") and not out.empty and "Prioridad" in out.columns:
        sort_cols = ["Prioridad", "_pri_sec", "_rs_sec"]
        asc_cols = [True, True, False]
        if "Z-Score" in out.columns:
            sort_cols.append("Z-Score")
            asc_cols.append(True)
        if "Ticker" in out.columns:
            sort_cols.append("Ticker")
            asc_cols.append(True)
        out = out.sort_values(by=sort_cols, ascending=asc_cols).reset_index(drop=True)

    return out.drop(columns=["_pri_sec", "_rs_sec"], errors="ignore")

# ==============================================================================
# MOTOR DE ZONAS HEATMAP Y POSIBLE ENTRADA PROYECTADA (ENFOQUE A + B)
# ==============================================================================
def calcular_plan_heatmap_1d(
    df_1d: pd.DataFrame,
    precio_ref: Optional[float] = None,
    prioridad: int = 7,
    stop_actual: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Combina pivotes estructurales pendientes (R1-R3 / S1-S3), medias EMA 8/21/50 y
    bandas de regresión (±1.5σ) para construir el Mapa HeatMap tanto en activos con
    SEÑAL ACTIVA (Zona Activa + Retesteo) como sin señal hoy (Posible Entrada).
    """
    vacio: Dict[str, Any] = {
        "disponible": False,
        "es_proyectado": False,
        "en_zona_ahora": False,
        "etiqueta_modo": "SIN DATOS",
        "variante_modo": "neutral",
        "origen_zona": "Historial insuficiente",
        "entrada_plan": 0.0,
        "entrada_retesteo": 0.0,
        "zona_baja": 0.0,
        "zona_alta": 0.0,
        "dist_entrada_pct": 0.0,
        "stop_plan": 0.0,
        "dist_stop_plan_pct": 0.0,
        "riesgo_unit": 0.0,
        "tp1_plan_2r": 0.0,
        "tp2_plan_3r": 0.0,
        "zona_verde_r1": None,
        "objetivo_verde": 0.0,
        "origen_verde": "Banda +1.5σ",
        "recorrido_verde_r": 0.0,
        "techo_cercano_alerta": False,
        "piso_respaldo": None,
        "atr_14": 0.0,
        "niveles_sr": {"resistencias": [], "soportes": []},
    }
    if df_1d is None or df_1d.empty or len(df_1d) < 30:
        return vacio

    closes_s = pd.to_numeric(df_1d["Close"], errors="coerce").dropna()
    highs_s = pd.to_numeric(df_1d["High"], errors="coerce").reindex(closes_s.index)
    lows_s = pd.to_numeric(df_1d["Low"], errors="coerce").reindex(closes_s.index)
    if len(closes_s) < 30:
        return vacio

    cierre_1d = float(closes_s.iloc[-1])
    px = float(precio_ref) if (precio_ref and precio_ref > 0) else cierre_1d

    ema8 = float(closes_s.ewm(span=8, adjust=False).mean().iloc[-1])
    ema21 = float(closes_s.ewm(span=21, adjust=False).mean().iloc[-1])
    ema50 = float(closes_s.ewm(span=50, adjust=False).mean().iloc[-1])
    prev_c = closes_s.shift(1)
    tr = pd.concat(
        [
            (highs_s - lows_s),
            (highs_s - prev_c).abs(),
            (lows_s - prev_c).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr_raw = float(tr.rolling(14, min_periods=1).mean().iloc[-1])
    atr = atr_raw if (np.isfinite(atr_raw) and atr_raw > 0) else (px * 0.02)
    swing_low_10 = float(lows_s.tail(10).min())
    swing_low_15 = float(lows_s.tail(15).min())

    win = closes_s.tail(100).to_numpy(dtype=float)
    if len(win) >= 20:
        x_arr = np.arange(len(win), dtype=float)
        dx = x_arr - x_arr.mean()
        denom = float((dx * dx).sum())
        pend = float(((win - win.mean()) * dx).sum() / denom) if denom > 0 else 0.0
        y_hat = win.mean() + pend * dx
        sd = float((win - y_hat).std(ddof=1)) if len(win) > 2 else (atr * 1.2)
        sd = sd if (np.isfinite(sd) and sd > 1e-6) else (atr * 1.2)
        z_val = float((win[-1] - y_hat[-1]) / sd)
        banda_roja = float(y_hat[-1] - 1.5 * sd)
        banda_verde = float(y_hat[-1] + 1.5 * sd)
    else:
        z_val = 0.0
        banda_roja = ema50 - 1.5 * atr
        banda_verde = ema50 + 1.5 * atr

    niveles_sr = calcular_niveles_horizontales_pendientes(df_1d, precio_ref=px)
    resistencias = niveles_sr.get("resistencias", [])
    soportes = niveles_sr.get("soportes", [])
    s1 = float(soportes[0]["precio"]) if soportes else None
    r1 = float(resistencias[0]["precio"]) if resistencias else None

    pri = int(prioridad)
    ent_retest = 0.0

    if pri <= 3:
        es_proyectado = False
        en_zona_ahora = True
        etiqueta_modo = "ZONA ACTIVA HOY"
        variante_modo = "pass"
        ent = round(cierre_1d, 2)

        candidatos_apoyo: List[float] = []
        if pri in (1, 2):
            for m_ref in (ema8, ema21):
                if ent - 1.6 * atr <= m_ref <= ent:
                    candidatos_apoyo.append(m_ref)
        if s1 and (ent - 1.6 * atr <= s1 <= ent):
            candidatos_apoyo.append(s1)
        if banda_roja > 0 and (ent - 1.6 * atr <= banda_roja <= ent):
            candidatos_apoyo.append(banda_roja)

        apoyo_base = min(candidatos_apoyo) if candidatos_apoyo else (ent - 0.55 * atr)
        z_baja = round(max(0.05, min(apoyo_base, ent - 0.30 * atr)), 2)
        z_alta = round(max(ent, px) + 0.12 * atr, 2)

        if stop_actual and 0 < stop_actual < ent:
            sl = round(float(stop_actual), 2)
        else:
            sl = round(max(0.05, min(swing_low_10 - 0.20 * atr, ent - atr)), 2)

        ent_retest_cand = round(0.50 * z_baja + 0.50 * ent, 2)
        ent_retest = ent_retest_cand if ent_retest_cand > (sl + 0.35 * atr) else ent

        if pri == 1:
            origen = "Doble confirmación 1D (Cruce EMAs + Giro en Zona Roja)"
        elif pri == 2:
            origen = "Ruptura confirmada al cierre sobre EMA 8 / 21 / 50"
        else:
            origen = "Rebote confirmado desde Zona Roja (-1.5σ)"

    elif pri in (5, 6):
        es_proyectado = True
        en_zona_ahora = False
        etiqueta_modo = "POSIBLE ENTRADA · PULLBACK"
        variante_modo = "info"
        ema_obj = ema21 if ema21 <= px - 0.35 * atr else min(ema21, ema50, px - 0.80 * atr)
        if s1 and (px * 0.84 <= s1 <= px * 0.992) and abs(s1 - ema_obj) <= 2.2 * atr:
            z_baja_raw = min(s1, ema_obj) - 0.15 * atr
            z_alta_raw = max(s1, ema_obj) + 0.15 * atr
            if (z_alta_raw - z_baja_raw) > 1.15 * atr:
                mid = 0.5 * (s1 + ema_obj)
                z_baja_raw, z_alta_raw = mid - 0.5 * atr, mid + 0.5 * atr
            z_baja = round(max(0.05, z_baja_raw), 2)
            z_alta = round(min(px * 0.995, max(z_baja + 0.05, z_alta_raw)), 2)
            ent = round(min(px * 0.992, 0.55 * z_alta + 0.45 * z_baja), 2)
            origen = "Confluencia EMA 21 + Piso histórico S1"
        else:
            ent = round(max(0.05, min(px * 0.99, ema_obj)), 2)
            z_baja = round(max(0.05, ent - 0.40 * atr), 2)
            z_alta = round(min(px * 0.995, ent + 0.25 * atr), 2)
            origen = "Descanso proyectado hacia EMA 21/50"

        sl_cand = min(z_baja - 0.65 * atr, ent - 1.10 * atr)
        if s1 and s1 < ent and (ent - s1) <= 2.2 * atr:
            sl_cand = min(sl_cand, s1 - 0.25 * atr)
        sl = round(max(0.05, sl_cand), 2)
        ent_retest = ent

    else:
        es_proyectado = True
        if z_val <= -1.35:
            en_zona_ahora = True
            etiqueta_modo = "EN ZONA ROJA · ESPERAR GIRO"
            variante_modo = "warn"
            piso_ref = s1 if (s1 and abs(px - s1) <= 1.5 * atr) else min(px, max(0.05, banda_roja))
            z_baja = round(max(0.05, min(piso_ref, px) - 0.25 * atr), 2)
            z_alta = round(max(z_baja + 0.05, max(piso_ref, px) + 0.15 * atr), 2)
            ent = round(cierre_1d, 2)
            sl = round(max(0.05, min(swing_low_10 - 0.20 * atr, z_baja - 0.55 * atr, ent - atr)), 2)
            origen = "Ya en Zona Roja (-1.5σ) · Falta vela diaria verde"
        else:
            en_zona_ahora = False
            etiqueta_modo = "POSIBLE ENTRADA · ZONA ROJA"
            variante_modo = "warn"
            s1_valido = s1 if (s1 and px * 0.80 <= s1 <= px * 0.992) else None
            br_valida = banda_roja if (0.05 < banda_roja <= px * 0.992) else None

            if s1_valido and br_valida and abs(s1_valido - br_valida) <= 1.8 * atr:
                z_baja_raw = min(s1_valido, br_valida) - 0.15 * atr
                z_alta_raw = max(s1_valido, br_valida) + 0.20 * atr
                if (z_alta_raw - z_baja_raw) > 1.2 * atr:
                    mid = 0.5 * (s1_valido + br_valida)
                    z_baja_raw, z_alta_raw = mid - 0.5 * atr, mid + 0.5 * atr
                z_baja = round(max(0.05, z_baja_raw), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, z_alta_raw)), 2)
                ent = round(min(px * 0.992, 0.60 * z_alta + 0.40 * z_baja), 2)
                origen = "Confluencia Piso S1 + Banda -1.5σ"
            elif s1_valido and (not br_valida or s1_valido >= br_valida * 0.92):
                z_baja = round(max(0.05, s1_valido - 0.15 * atr), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, s1_valido + 0.45 * atr)), 2)
                ent = round(min(px * 0.992, s1_valido + 0.20 * atr), 2)
                origen = "Piso histórico pendiente (S1)"
            elif br_valida:
                ent = round(max(0.05, min(px * 0.992, br_valida + 0.15 * atr)), 2)
                z_baja = round(max(0.05, br_valida - 0.35 * atr), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, ent + 0.20 * atr)), 2)
                origen = "Banda estadística de descuento (-1.5σ)"
            else:
                ent = round(max(0.05, px - 1.35 * atr), 2)
                z_baja = round(max(0.05, ent - 0.40 * atr), 2)
                z_alta = round(min(px * 0.995, ent + 0.20 * atr), 2)
                origen = "Zona de soporte por volatilidad (ATR)"

            sl = round(max(0.05, min(z_baja - 0.65 * atr, ent - 1.05 * atr)), 2)
        ent_retest = ent

    if sl >= ent:
        sl = round(max(0.01, ent * 0.96), 2)

    riesgo_u = round(max(0.05, ent - sl), 2)
    tp1_2r = round(ent + 2.0 * riesgo_u, 2)
    tp2_3r = round(ent + 3.0 * riesgo_u, 2)
    dist_ent_pct = round(((ent - px) / px) * 100.0, 2) if px > 0 else 0.0
    dist_sl_pct = round((riesgo_u / ent) * 100.0, 2) if ent > 0 else 0.0

    r1_sobre_ent: Optional[float] = None
    for niv_r in resistencias:
        if float(niv_r["precio"]) > ent + 0.25 * riesgo_u:
            r1_sobre_ent = round(float(niv_r["precio"]), 2)
            break
    if r1_sobre_ent is None and px > ent + 1.2 * riesgo_u:
        max_20d = float(highs_s.tail(20).max())
        if max_20d > ent + 0.5 * riesgo_u:
            r1_sobre_ent = round(max_20d, 2)

    if r1_sobre_ent is not None:
        obj_verde = r1_sobre_ent
        origen_verde = "Techo R1"
    elif banda_verde > ent + 0.6 * riesgo_u:
        obj_verde = round(banda_verde, 2)
        origen_verde = "Banda +1.5σ"
    else:
        obj_verde = round(ent + 2.5 * riesgo_u, 2)
        origen_verde = "Expansión +2.5R"

    rec_verde_r = round((obj_verde - ent) / riesgo_u, 2) if riesgo_u > 0 else 0.0
    techo_alerta = bool(r1 is not None and r1 > ent and ((r1 - ent) / riesgo_u) < 1.50)
    piso_respaldo = round(swing_low_15, 2) if (not soportes and swing_low_15 < px) else None

    return {
        "disponible": True,
        "es_proyectado": es_proyectado,
        "en_zona_ahora": en_zona_ahora,
        "etiqueta_modo": etiqueta_modo,
        "variante_modo": variante_modo,
        "origen_zona": origen,
        "entrada_plan": ent,
        "entrada_retesteo": ent_retest,
        "zona_baja": min(z_baja, ent),
        "zona_alta": max(z_alta, ent),
        "dist_entrada_pct": dist_ent_pct,
        "stop_plan": sl,
        "dist_stop_plan_pct": dist_sl_pct,
        "riesgo_unit": riesgo_u,
        "tp1_plan_2r": tp1_2r,
        "tp2_plan_3r": tp2_3r,
        "zona_verde_r1": r1_sobre_ent,
        "objetivo_verde": obj_verde,
        "origen_verde": origen_verde,
        "recorrido_verde_r": rec_verde_r,
        "techo_cercano_alerta": techo_alerta,
        "piso_respaldo": piso_respaldo,
        "atr_14": round(atr, 2),
        "niveles_sr": niveles_sr,
    }


def _aplicar_plan_boleta_callback(
    tk: str,
    entry_val: float,
    stop_val: float,
    tp1_val: float,
    tp2_val: float,
    activar_heatmap: bool = True,
) -> None:
    """Carga en un clic la entrada HeatMap / Retesteo (o restaura el cierre 1D) antes de instanciar widgets."""
    st.session_state[f"entry_{tk}"] = round(float(entry_val), 2)
    st.session_state[f"stop_{tk}"] = round(float(stop_val), 2)
    st.session_state[f"tp_{tk}_tp1"] = round(float(tp1_val), 2)
    st.session_state[f"tp_{tk}_tp2"] = round(float(tp2_val), 2)
    st.session_state[f"tipo_ord_{tk}"] = "Limit (Precio exacto)"
    if activar_heatmap:
        st.session_state["sr_horizontales_activo"] = True
        st.session_state["tog_sr_analisis"] = True


def render_panel_heatmap_estacion02(
    tk: str,
    plan_hm: Dict[str, Any],
    cierre_1d: float,
    stop_sug_1d: float,
    tp1_sug_1d: float,
    tp2_sug_1d: float,
    entry_actual_input: float,
) -> None:
    """
    Muestra en 02 · Análisis y Ejecución la tarjeta completa del Mapa HeatMap
    tanto en SEÑAL ACTIVA como en activos sin gatillo hoy, con su botón de ajuste en 1 clic.
    """
    if not plan_hm.get("disponible"):
        return

    ent_p = float(plan_hm["entrada_plan"])
    ent_ret = float(plan_hm.get("entrada_retesteo", ent_p))
    sl_p = float(plan_hm["stop_plan"])
    tp1_p = float(plan_hm["tp1_plan_2r"])
    tp2_p = float(plan_hm["tp2_plan_3r"])
    z_b = float(plan_hm["zona_baja"])
    z_a = float(plan_hm["zona_alta"])
    dist_p = float(plan_hm["dist_entrada_pct"])
    obj_v = float(plan_hm["objetivo_verde"])
    orig_v = str(plan_hm.get("origen_verde", "Zona Verde"))
    rec_v = float(plan_hm["recorrido_verde_r"])
    pill_hm = badge_html(html.escape(str(plan_hm["etiqueta_modo"])), str(plan_hm["variante_modo"]))

    if not plan_hm.get("es_proyectado"):
        tiene_retesteo = (ent_p - ent_ret) >= max(0.15, ent_p * 0.0035) and ent_ret > sl_p
        riesgo_ret = max(0.05, round(ent_ret - sl_p, 2))
        tp1_ret = round(ent_ret + 2.0 * riesgo_ret, 2)
        tp2_ret = round(ent_ret + 3.0 * riesgo_ret, 2)
        retesteo_cargado = tiene_retesteo and abs(entry_actual_input - ent_ret) <= 0.03

        if plan_hm.get("techo_cercano_alerta") and plan_hm.get("zona_verde_r1"):
            r1_px = float(plan_hm["zona_verde_r1"])
            nota_ruta = f" · ⚠ Techo R1 cercano (${r1_px:,.2f} · +{rec_v:.2f}R antes de TP1)"
            borde_c = "#F59E0B"
        else:
            nota_ruta = " · Ruta despejada hacia TP1"
            borde_c = "#26A69A"

        txt_retest = f" · retesteo ${ent_ret:,.2f}" if tiene_retesteo else ""

        c_hm_info, c_hm_btn = st.columns([2.85, 1.15])
        with c_hm_info:
            md_html(
                f'<div style="background:#101723;border:1px solid #243146;border-left:4px solid {borde_c};border-radius:10px;padding:10px 14px;margin-bottom:8px;">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:5px;">'
                f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">'
                f'<span style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#34D399;font-weight:700;">Mapa HeatMap · Zona de Entrada Activa</span>'
                f'{pill_hm}'
                f'</div>'
                f'<span style="font-size:11.5px;color:#94A3B8;">{html.escape(str(plan_hm["origen_zona"]) + nota_ruta)}</span>'
                f'</div>'
                f'<div style="display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:#CBD5E1;">'
                f'<span>Entrada Activa: <b class="mono" style="color:#6EE7B7;">${ent_p:,.2f}</b> <span class="mono" style="color:#94A3B8;">(franja ${z_b:,.2f}–${z_a:,.2f}{txt_retest})</span></span>'
                f'<span>Stop bajo zona: <b class="mono" style="color:#FCA5A5;">${sl_p:,.2f}</b> <span class="mono" style="color:#94A3B8;">(-{float(plan_hm["dist_stop_plan_pct"]):.2f}%)</span></span>'
                f'<span>TP1 (+2R): <b class="mono" style="color:#6EE7B7;">${tp1_p:,.2f}</b></span>'
                f'<span>1.ª Zona Verde: <b class="mono" style="color:#34D399;">${obj_v:,.2f}</b> <span class="mono" style="color:#94A3B8;">(+{rec_v:.2f}R · {html.escape(orig_v)})</span></span>'
                f'</div>'
                f'</div>'
            )
        with c_hm_btn:
            md_html("<div style='margin-top:6px;'></div>")
            if tiene_retesteo and not retesteo_cargado and abs(entry_actual_input - cierre_1d) <= 0.05:
                st.button(
                    f"Probar Retesteo (${ent_ret:,.2f})",
                    key=f"btn_retest_hm_{tk}",
                    type="secondary",
                    use_container_width=True,
                    on_click=_aplicar_plan_boleta_callback,
                    args=(tk, ent_ret, sl_p, tp1_ret, tp2_ret, True),
                    help="Simula una orden Buy Limit en la mitad de la franja activa de soporte para mejorar el precio de entrada.",
                )
            elif abs(entry_actual_input - cierre_1d) > 0.05:
                st.button(
                    f"Restaurar Cierre 1D (${cierre_1d:,.2f})",
                    key=f"btn_reset_1d_{tk}",
                    type="secondary",
                    use_container_width=True,
                    on_click=_aplicar_plan_boleta_callback,
                    args=(tk, cierre_1d, stop_sug_1d, tp1_sug_1d, tp2_sug_1d, True),
                    help="Devuelve la boleta a los niveles del último cierre diario.",
                )
        return

    plan_cargado = abs(entry_actual_input - ent_p) <= 0.03 and abs(ent_p - cierre_1d) > 0.05
    borde_c = "#38BDF8" if str(plan_hm["variante_modo"]) == "info" else "#F59E0B"
    dist_txt = "en zona actual" if abs(dist_p) < 0.25 else f"{dist_p:+.2f}% vs. actual"

    c_hm_info, c_hm_btn = st.columns([2.85, 1.15])
    with c_hm_info:
        md_html(
            f'<div style="background:#101723;border:1px solid #27344B;border-left:4px solid {borde_c};border-radius:10px;padding:10px 14px;margin-bottom:8px;">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:5px;">'
            f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">'
            f'<span style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#FBBF24;font-weight:700;">Mapa HeatMap · ¿Dónde esperar al precio?</span>'
            f'{pill_hm}'
            f'</div>'
            f'<span style="font-size:11.5px;color:#94A3B8;">{html.escape(str(plan_hm["origen_zona"]))}</span>'
            f'</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:#CBD5E1;">'
            f'<span>Posible Entrada: <b class="mono" style="color:#FDE68A;">${ent_p:,.2f}</b> <span class="mono" style="color:#94A3B8;">({dist_txt} · franja ${z_b:,.2f}–${z_a:,.2f})</span></span>'
            f'<span>Stop bajo zona: <b class="mono" style="color:#FCA5A5;">${sl_p:,.2f}</b> <span class="mono" style="color:#94A3B8;">(-{float(plan_hm["dist_stop_plan_pct"]):.2f}%)</span></span>'
            f'<span>TP1 (+2R): <b class="mono" style="color:#6EE7B7;">${tp1_p:,.2f}</b></span>'
            f'<span>1.ª Zona Verde: <b class="mono" style="color:#34D399;">${obj_v:,.2f}</b> <span class="mono" style="color:#94A3B8;">(+{rec_v:.2f}R · {html.escape(orig_v)})</span></span>'
            f'</div>'
            f'</div>'
        )
    with c_hm_btn:
        md_html("<div style='margin-top:6px;'></div>")
        if not plan_cargado and abs(ent_p - cierre_1d) > 0.05:
            st.button(
                f"Cargar Posible Entrada (${ent_p:,.2f})",
                key=f"btn_load_hm_{tk}",
                type="secondary",
                use_container_width=True,
                on_click=_aplicar_plan_boleta_callback,
                args=(tk, ent_p, sl_p, tp1_p, tp2_p, True),
                help="Copia este nivel de espera, su Stop bajo la zona y TP1 (+2R) en la boleta para simularlo en Monte Carlo.",
            )
        elif abs(entry_actual_input - cierre_1d) > 0.05:
            st.button(
                f"Restaurar Cierre 1D (${cierre_1d:,.2f})",
                key=f"btn_reset_1d_{tk}",
                type="secondary",
                use_container_width=True,
                on_click=_aplicar_plan_boleta_callback,
                args=(tk, cierre_1d, stop_sug_1d, tp1_sug_1d, tp2_sug_1d, True),
                help="Devuelve la boleta a los niveles del último cierre diario.",
            )

def construir_grafico_1d(
    ticker: str,
    df_1d: pd.DataFrame,
    stop_sug: float,
    tp1_2r: float,
    tp2_3r: Optional[float] = None,
    entry_ref: Optional[float] = None,
    n_velas: int = 126,
    sombrear_zonas: bool = True,
    precio_vivo: Optional[float] = None,
    titulo_custom: Optional[str] = None,
    mostrar_sr: bool = False,
    niveles_sr: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    mostrar_emas: bool = True,
    mostrar_canal: bool = True,
    mostrar_senales: bool = True,
    mostrar_earnings: bool = True,
    info_earnings: Optional[Dict[str, Any]] = None,
    plan_heatmap: Optional[Dict[str, Any]] = None,
) -> go.Figure:
    """
    Gráfico diario 1D estilo terminal institucional (TradingView):
    - 3 pisos: Precio (60%), Volumen + Prom. 20d (20%) y RSI 14 (20%).
    - Escala en el eje derecho con prefijo $.
    - Margen futuro adaptativo a la derecha con etiquetas píldora anti-colisión.
    - Capas conmutables: EMAs, Canal ±1.5σ, Zonas SL/TP, Niveles S/R, Señales previas y Earnings (E).
    """
    df_ind_full = calcular_indicadores_1d(df_1d).copy()
    if "Volume" in df_ind_full.columns:
        df_ind_full["Volume"] = pd.to_numeric(df_ind_full["Volume"], errors="coerce").fillna(0.0)
    else:
        df_ind_full["Volume"] = 0.0
    df_ind_full["VOL_MA20"] = df_ind_full["Volume"].rolling(window=20, min_periods=1).mean()

    df_ind = df_ind_full.tail(max(10, int(n_velas))).copy()
    ultima_fecha = df_ind.index[-1]
    primera_fecha = df_ind.index[0]
    px_ref_sr = (
        float(precio_vivo)
        if (precio_vivo and precio_vivo > 0)
        else (float(df_ind["Close"].iloc[-1]) if not df_ind.empty else 0.0)
    )

    # ---- MARGEN FUTURO ADAPTATIVO A LA DERECHA ----
    n_margen_bdays = _calcular_margen_derecho_bdays(len(df_ind))
    fechas_futuras = pd.bdate_range(start=ultima_fecha + pd.Timedelta(days=1), periods=n_margen_bdays)
    fecha_conector = fechas_futuras[0]
    fecha_pill = fechas_futuras[2] if len(fechas_futuras) > 2 else fechas_futuras[0]
    fecha_fin_x = fechas_futuras[-1]
    fecha_ini_x = primera_fecha - pd.Timedelta(days=1)

    # Máscaras de señales previas (para markers y auto-escalado)
    if "ATR_14" in df_ind.columns:
        atr_serie = pd.to_numeric(df_ind["ATR_14"], errors="coerce").fillna(df_ind["Close"] * 0.02)
    else:
        atr_serie = df_ind["Close"] * 0.02
    offset_sig = np.maximum(atr_serie * 0.48, df_ind["Close"] * 0.008)

    sig_ema_mask = (
        df_ind["SIG_EMA_CRUCE"].fillna(False).astype(bool)
        if "SIG_EMA_CRUCE" in df_ind.columns
        else pd.Series(False, index=df_ind.index)
    )
    sig_roja_mask = (
        df_ind["SIG_ZONA_ROJA_GIRO"].fillna(False).astype(bool)
        if "SIG_ZONA_ROJA_GIRO" in df_ind.columns
        else pd.Series(False, index=df_ind.index)
    )
    sig_doble_mask = sig_ema_mask & sig_roja_mask
    sig_ema_solo = sig_ema_mask & ~sig_doble_mask
    sig_roja_solo = sig_roja_mask & ~sig_doble_mask
    hay_senales = bool(mostrar_senales and (sig_ema_solo.any() or sig_roja_solo.any() or sig_doble_mask.any()))

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.038,
        row_heights=[0.64, 0.18, 0.18],
    )

    # Recolectar únicamente los valores Y de las capas ACTIVAS para auto-escalar bien
    cols_y_activas: List[str] = ["High", "Low"]
    if mostrar_emas:
        cols_y_activas.extend(["EMA_8", "EMA_21", "EMA_50"])
    if mostrar_canal:
        cols_y_activas.extend(["REG_ZONA_VERDE", "REG_ZONA_ROJA"])

    y_vals: List[float] = []
    for col_y in cols_y_activas:
        if col_y in df_ind.columns:
            serie_ok = pd.to_numeric(df_ind[col_y], errors="coerce").dropna()
            if not serie_ok.empty:
                y_vals.extend([float(serie_ok.min()), float(serie_ok.max())])

    if hay_senales:
        any_sig = sig_ema_solo | sig_roja_solo | sig_doble_mask
        min_sig_y = float((df_ind.loc[any_sig, "Low"] - offset_sig.loc[any_sig]).min())
        y_vals.append(min_sig_y)

    for v_ref in [entry_ref, precio_vivo, stop_sug, tp1_2r, tp2_3r]:
        if v_ref is not None and v_ref > 0:
            y_vals.append(float(v_ref))

    datos_sr: Dict[str, List[Dict[str, Any]]] = {"resistencias": [], "soportes": []}
    if mostrar_sr and not df_ind.empty:
        datos_sr = (
            niveles_sr
            if niveles_sr is not None
            else calcular_niveles_horizontales_pendientes(df_1d, precio_ref=px_ref_sr)
        )
        for lst_sr in (datos_sr.get("resistencias", []), datos_sr.get("soportes", [])):
            for niv in lst_sr:
                y_vals.append(float(niv["precio"]))
   
    atr_ult = float(atr_serie.iloc[-1]) if not atr_serie.empty else (px_ref_sr * 0.02)
    esp_banda_sr = max(0.05, min(0.45 * atr_ult, px_ref_sr * 0.011))

    if mostrar_sr and plan_heatmap and plan_heatmap.get("disponible"):
        for v_hm in (
            plan_heatmap.get("zona_baja"),
            plan_heatmap.get("zona_alta"),
            plan_heatmap.get("entrada_plan"),
            plan_heatmap.get("objetivo_verde") if not datos_sr.get("resistencias") else None,
            plan_heatmap.get("piso_respaldo") if not datos_sr.get("soportes") else None,
        ):
            if v_hm is not None and float(v_hm) > 0:
                y_vals.append(float(v_hm))
                
    if y_vals:
        y_raw_min = min(y_vals)
        y_raw_max = max(y_vals)
        pad_y = max(0.5, (y_raw_max - y_raw_min) * 0.068)
        y_min_plot = y_raw_min - pad_y
        y_max_plot = y_raw_max + pad_y
    else:
        y_min_plot, y_max_plot = 0.0, 100.0

    # ---- PISO 1: VELAS DIARIAS ----
    fig.add_trace(
        go.Candlestick(
            x=df_ind.index,
            open=df_ind["Open"],
            high=df_ind["High"],
            low=df_ind["Low"],
            close=df_ind["Close"],
            name="Precio 1D",
            increasing_line_color="#26A69A",
            increasing_fillcolor="#26A69A",
            decreasing_line_color="#EF5350",
            decreasing_fillcolor="#EF5350",
        ),
        row=1,
        col=1,
    )

    # ---- ZONAS SOMBREADAS SL / TP1 ----
    if sombrear_zonas and entry_ref and stop_sug and tp1_2r and tp1_2r > entry_ref > stop_sug:
        fig.add_shape(
            type="rect",
            x0=fecha_ini_x,
            x1=fecha_conector,
            y0=entry_ref,
            y1=tp1_2r,
            fillcolor="rgba(16, 185, 129, 0.08)",
            line_width=0,
            layer="below",
            row=1,
            col=1,
        )
        fig.add_shape(
            type="rect",
            x0=fecha_ini_x,
            x1=fecha_conector,
            y0=stop_sug,
            y1=entry_ref,
            fillcolor="rgba(239, 68, 68, 0.09)",
            line_width=0,
            layer="below",
            row=1,
            col=1,
        )

    # ---- CAPA EMAs 8 / 21 / 50 ----
    if mostrar_emas:
        fig.add_trace(
            go.Scatter(
                x=df_ind.index,
                y=df_ind["EMA_8"],
                mode="lines",
                name="EMA 8",
                line=dict(color="#38BDF8", width=1.35),
                hovertemplate="EMA 8: $%{y:,.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df_ind.index,
                y=df_ind["EMA_21"],
                mode="lines",
                name="EMA 21",
                line=dict(color="#FBBF24", width=1.55),
                hovertemplate="EMA 21: $%{y:,.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df_ind.index,
                y=df_ind["EMA_50"],
                mode="lines",
                name="EMA 50",
                line=dict(color="#A78BFA", width=1.75),
                hovertemplate="EMA 50: $%{y:,.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )

    # ---- CAPA CANAL ESTADÍSTICO ±1.5σ ----
    if mostrar_canal:
        fig.add_trace(
            go.Scatter(
                x=df_ind.index,
                y=df_ind["REG_ZONA_VERDE"],
                mode="lines",
                name="Banda Sup. (+1.5σ)",
                line=dict(color="#34D399", width=1.0, dash="dot"),
                hovertemplate="Banda +1.5σ: $%{y:,.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df_ind.index,
                y=df_ind["REG_ZONA_ROJA"],
                mode="lines",
                name="Banda Inf. (-1.5σ)",
                line=dict(color="#F87171", width=1.0, dash="dot"),
                hovertemplate="Banda -1.5σ: $%{y:,.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )

    # ---- CAPA HUELLAS DE SEÑALES PREVIAS (TRIÁNGULOS / DIAMANTE BAJO VELAS) ----
    if hay_senales:
        leyenda_sig_puesta = False
        rsi_safe = (
            pd.to_numeric(df_ind["RSI_14"], errors="coerce").fillna(50.0)
            if "RSI_14" in df_ind.columns
            else pd.Series(50.0, index=df_ind.index)
        )
        z_safe = (
            pd.to_numeric(df_ind["Z_SCORE"], errors="coerce").fillna(0.0)
            if "Z_SCORE" in df_ind.columns
            else pd.Series(0.0, index=df_ind.index)
        )

        grupos_sig = [
            (sig_ema_solo, "Cruce 3 EMAs", "triangle-up", 8.0, "#10B981"),
            (sig_roja_solo, "Rebote -1.5σ", "triangle-up", 8.0, "#38BDF8"),
            (sig_doble_mask, "Doble Confirmación", "diamond", 9.0, "#FBBF24"),
        ]
        for mask_s, label_s, symbol_s, size_s, color_s in grupos_sig:
            if not mask_s.any():
                continue
            sub = df_ind.loc[mask_s]
            ys_m = (sub["Low"] - offset_sig.loc[mask_s]).astype(float)
            cd = np.column_stack(
                [
                    sub["Close"].to_numpy(dtype=float),
                    rsi_safe.loc[mask_s].to_numpy(dtype=float),
                    z_safe.loc[mask_s].to_numpy(dtype=float),
                ]
            )
            fig.add_trace(
                go.Scatter(
                    x=sub.index,
                    y=ys_m,
                    mode="markers",
                    name="Señales 1D",
                    legendgroup="sig_hist",
                    showlegend=(not leyenda_sig_puesta),
                    marker=dict(
                        symbol=symbol_s,
                        size=size_s,
                        color=color_s,
                        line=dict(color="#0B0F17", width=1.0),
                    ),
                    customdata=cd,
                    hovertemplate=(
                        f"<b>{label_s}</b> · Cierre $%{{customdata[0]:,.2f}} "
                        "(RSI %{customdata[1]:.1f} · Z %{customdata[2]:+.2f}σ)<extra></extra>"
                    ),
                ),
                row=1,
                col=1,
            )
            leyenda_sig_puesta = True

    pildoras_derecha: List[Dict[str, Any]] = []

    # ---- CAPA ZONAS HEATMAP (FRANJAS ROJAS DE DEMANDA / VERDES DE OBJETIVO + POS. ENT) ----
    if mostrar_sr and not df_ind.empty:
        for es_res, clave_sr, nom_leyenda, grp_leyenda, color_ln, bg_pill, pref_lbl in [
            (True, "resistencias", "Zonas Verdes (Obj. R)", "sr_res", "#34D399", "#0F2E22", "R"),
            (False, "soportes", "Zonas Rojas (Pisos S)", "sr_sup", "#F87171", "#31161B", "S"),
        ]:
            lista_niv = datos_sr.get(clave_sr, [])
            for idx_n, niv in enumerate(lista_niv):
                px_niv = float(niv["precio"])
                f_orig = niv["fecha"]
                toques = int(niv.get("toques", 1))
                dist_pct = ((px_niv - px_ref_sr) / px_ref_sr * 100.0) if px_ref_sr > 0 else 0.0
                f_str = f_orig.strftime("%Y-%m-%d")
                es_previo = f_orig < primera_fecha

                df_seg = df_ind[df_ind.index >= f_orig]
                x_inicio_seg = df_seg.index[0] if not df_seg.empty else primera_fecha

                etiqueta_id = f"{pref_lbl}{idx_n + 1}"
                suf_toq = f" · {toques} toques" if toques > 1 else ""
                tipo_lbl = "Zona Verde" if es_res else "Zona Roja"

                if idx_n < 2:
                    if es_res:
                        y0_b, y1_b = px_niv - esp_banda_sr, px_niv + (0.12 * esp_banda_sr)
                        fill_b = "rgba(16, 185, 129, 0.12)" if idx_n == 0 else "rgba(16, 185, 129, 0.06)"
                    else:
                        y0_b, y1_b = px_niv - (0.12 * esp_banda_sr), px_niv + esp_banda_sr
                        fill_b = "rgba(239, 68, 68, 0.13)" if idx_n == 0 else "rgba(239, 68, 68, 0.065)"
                    fig.add_shape(
                        type="rect",
                        x0=x_inicio_seg,
                        x1=fecha_conector,
                        y0=y0_b,
                        y1=y1_b,
                        fillcolor=fill_b,
                        line_width=0,
                        layer="below",
                        row=1,
                        col=1,
                    )

                fig.add_trace(
                    go.Scatter(
                        x=[x_inicio_seg, fecha_conector],
                        y=[px_niv, px_niv],
                        mode="lines",
                        name=nom_leyenda,
                        legendgroup=grp_leyenda,
                        showlegend=(idx_n == 0),
                        line=dict(
                            color=color_ln,
                            width=1.65 if idx_n == 0 else 1.15,
                            dash="solid" if idx_n == 0 else "dash",
                        ),
                        opacity=0.92 if idx_n == 0 else 0.65,
                        hovertemplate=(
                            f"{tipo_lbl} {etiqueta_id}: $%{{y:,.2f}} "
                            f"({dist_pct:+.1f}% · origen {f_str}{suf_toq})<extra></extra>"
                        ),
                    ),
                    row=1,
                    col=1,
                )

                if not es_previo:
                    fig.add_trace(
                        go.Scatter(
                            x=[f_orig],
                            y=[px_niv],
                            mode="markers",
                            name=nom_leyenda,
                            legendgroup=grp_leyenda,
                            showlegend=False,
                            marker=dict(
                                size=6 if idx_n == 0 else 5,
                                color=color_ln,
                                line=dict(color="#0F1522", width=1),
                            ),
                            hoverinfo="skip",
                        ),
                        row=1,
                        col=1,
                    )

                pildoras_derecha.append(
                    {
                        "y_real": px_niv,
                        "texto": f"<b>{etiqueta_id}{'*' if es_previo else ''}</b> · ${px_niv:,.2f}",
                        "bg": bg_pill,
                        "borde": color_ln,
                        "fg": color_ln,
                        "conector": color_ln,
                        "grp": grp_leyenda,
                    }
                )

        if plan_heatmap and plan_heatmap.get("disponible"):
            x_caja_ini = df_ind.index[-min(len(df_ind), 28)]

            # Respaldo de Zona Verde superior si rompe máximos de 2 años y no hay R1 previo
            if not datos_sr.get("resistencias") and plan_heatmap.get("objetivo_verde"):
                zv_px = float(plan_heatmap["objetivo_verde"])
                orig_zv = str(plan_heatmap.get("origen_verde", "Proyectada"))
                if zv_px > px_ref_sr:
                    fig.add_shape(
                        type="rect",
                        x0=x_caja_ini,
                        x1=fecha_conector,
                        y0=zv_px - esp_banda_sr,
                        y1=zv_px + (0.15 * esp_banda_sr),
                        fillcolor="rgba(16, 185, 129, 0.12)",
                        line_width=0,
                        layer="below",
                        row=1,
                        col=1,
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=[x_caja_ini, fecha_conector],
                            y=[zv_px, zv_px],
                            mode="lines",
                            name="Zonas Verdes (Obj. R)",
                            legendgroup="sr_res",
                            showlegend=True,
                            line=dict(color="#34D399", width=1.5, dash="dash"),
                            hovertemplate=f"1.ª Zona Verde ({orig_zv}): $%{{y:,.2f}}<extra></extra>",
                        ),
                        row=1,
                        col=1,
                    )
                    pildoras_derecha.append(
                        {
                            "y_real": zv_px,
                            "texto": f"<b>ZV</b> · ${zv_px:,.2f}",
                            "bg": "#0F2E22",
                            "borde": "#34D399",
                            "fg": "#34D399",
                            "conector": "#34D399",
                            "grp": "sr_res",
                        }
                    )

            # Respaldo de Zona Roja inferior si el rebote viene de un mínimo reciente (<5 velas)
            if not datos_sr.get("soportes") and plan_heatmap.get("piso_respaldo"):
                zr_px = float(plan_heatmap["piso_respaldo"])
                fig.add_shape(
                    type="rect",
                    x0=x_caja_ini,
                    x1=fecha_conector,
                    y0=zr_px - (0.15 * esp_banda_sr),
                    y1=zr_px + esp_banda_sr,
                    fillcolor="rgba(239, 68, 68, 0.13)",
                    line_width=0,
                    layer="below",
                    row=1,
                    col=1,
                )
                fig.add_trace(
                    go.Scatter(
                        x=[x_caja_ini, fecha_conector],
                        y=[zr_px, zr_px],
                        mode="lines",
                        name="Zonas Rojas (Pisos S)",
                        legendgroup="sr_sup",
                        showlegend=True,
                        line=dict(color="#F87171", width=1.5, dash="dash"),
                        hovertemplate="Zona Roja reciente (mínimo 15d): $%{y:,.2f}<extra></extra>",
                    ),
                    row=1,
                    col=1,
                )
                pildoras_derecha.append(
                    {
                        "y_real": zr_px,
                        "texto": f"<b>S1</b> · ${zr_px:,.2f}",
                        "bg": "#31161B",
                        "borde": "#F87171",
                        "fg": "#F87171",
                        "conector": "#F87171",
                        "grp": "sr_sup",
                    }
                )

            # Caja HeatMap de Entrada (Ámbar si es espera futura · Esmeralda si es Señal Activa hoy)
            pos_ent = float(plan_heatmap["entrada_plan"])
            zb_hm = float(plan_heatmap["zona_baja"])
            za_hm = float(plan_heatmap["zona_alta"])
            es_proy_hm = bool(plan_heatmap.get("es_proyectado"))

            fill_caja = "rgba(245, 158, 11, 0.16)" if es_proy_hm else "rgba(16, 185, 129, 0.15)"
            borde_caja = "rgba(251, 191, 36, 0.75)" if es_proy_hm else "rgba(52, 211, 153, 0.78)"

            fig.add_shape(
                type="rect",
                x0=x_caja_ini,
                x1=fecha_conector,
                y0=zb_hm,
                y1=za_hm,
                fillcolor=fill_caja,
                line=dict(color=borde_caja, width=1.15, dash="dot"),
                layer="below",
                row=1,
                col=1,
            )

            if es_proy_hm:
                if entry_ref is None or abs(pos_ent - float(entry_ref)) >= max(0.05, px_ref_sr * 0.003):
                    dist_pos_pct = float(plan_heatmap.get("dist_entrada_pct", 0.0))
                    fig.add_trace(
                        go.Scatter(
                            x=[x_caja_ini, fecha_conector],
                            y=[pos_ent, pos_ent],
                            mode="lines",
                            name="Posible Entrada",
                            legendgroup="hm_pos",
                            showlegend=True,
                            line=dict(color="#F59E0B", width=1.45, dash="dashdot"),
                            hovertemplate=(
                                f"<b>Posible Entrada HeatMap</b>: $%{{y:,.2f}} "
                                f"({dist_pos_pct:+.2f}% · franja ${zb_hm:,.2f}–${za_hm:,.2f})<extra></extra>"
                            ),
                        ),
                        row=1,
                        col=1,
                    )
                    pildoras_derecha.append(
                        {
                            "y_real": pos_ent,
                            "texto": f"<b>POS</b> · ${pos_ent:,.2f}",
                            "bg": "#78350F",
                            "borde": "#F59E0B",
                            "fg": "#FEF3C7",
                            "conector": "#F59E0B",
                            "grp": "hm_pos",
                        }
                    )
            else:
                ent_ret_hm = float(plan_heatmap.get("entrada_retesteo", pos_ent))
                if (pos_ent - ent_ret_hm) >= max(0.15, px_ref_sr * 0.0035) and (
                    entry_ref is None or abs(ent_ret_hm - float(entry_ref)) >= max(0.05, px_ref_sr * 0.0025)
                ):
                    fig.add_trace(
                        go.Scatter(
                            x=[x_caja_ini, fecha_conector],
                            y=[ent_ret_hm, ent_ret_hm],
                            mode="lines",
                            name="Retesteo Zona Activa",
                            legendgroup="hm_pos",
                            showlegend=True,
                            line=dict(color="#2DD4BF", width=1.25, dash="dot"),
                            hovertemplate=(
                                f"<b>Retesteo Zona Activa</b>: $%{{y:,.2f}} "
                                f"(franja activa ${zb_hm:,.2f}–${za_hm:,.2f})<extra></extra>"
                            ),
                        ),
                        row=1,
                        col=1,
                    )

    # ---- LÍNEAS OPERATIVAS DEL PLAN ----
    niveles_operativos: List[Tuple[Optional[float], str, str, str, str, str, float, str]] = [
        (entry_ref, "ENT", "#60A5FA", "#1D4ED8", "#FFFFFF", "dot", 1.35, "Entrada"),
        (
            precio_vivo if (precio_vivo and (entry_ref is None or abs(precio_vivo - entry_ref) >= 0.02)) else None,
            "ACT", "#FBBF24", "#D97706", "#FFFFFF", "solid", 1.35, "Actual",
        ),
        (stop_sug, "SL", "#EF4444", "#B91C1C", "#FFFFFF", "dash", 1.45, "Stop Loss"),
        (tp1_2r, "TP1", "#10B981", "#047857", "#FFFFFF", "dash", 1.45, "TP1 (Alpaca)"),
        (
            tp2_3r if (tp2_3r and abs(tp2_3r - tp1_2r) >= 0.05) else None,
            "TP2", "#38BDF8", "#0369A1", "#FFFFFF", "dot", 1.35, "TP2 (3R Ref.)",
        ),
    ]
    for y_val, cod, c_ln, c_bg, c_fg, dash_st, w_ln, nom_tip in niveles_operativos:
        if y_val is None or y_val <= 0:
            continue
        fig.add_trace(
            go.Scatter(
                x=[fecha_ini_x, fecha_conector],
                y=[float(y_val), float(y_val)],
                mode="lines",
                showlegend=False,
                line=dict(color=c_ln, width=w_ln, dash=dash_st),
                hovertemplate=f"{nom_tip}: $%{{y:,.2f}}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        pildoras_derecha.append(
            {
                "y_real": float(y_val),
                "texto": f"<b>{cod}</b> · ${float(y_val):,.2f}",
                "bg": c_bg,
                "borde": c_ln,
                "fg": c_fg,
                "conector": c_ln,
                "grp": None,
            }
        )

    # ---- PÍLDORAS EN EL MARGEN FUTURO + CONECTORES INDEPENDIENTES ----
    altura_total = 720 if len(df_ind) >= 85 else 680
    altura_piso1_px = 0.64 * max(340.0, float(altura_total - 158))
    pildoras_pos = _calcular_posiciones_pildoras(
        pildoras_derecha,
        y_min=y_min_plot,
        y_max=y_max_plot,
        altura_panel_px=altura_piso1_px,
        min_gap_px=22.0,
    )
    for p in pildoras_pos:
        y_r = float(p["y_real"])
        y_l = float(p["y_label"])
        fig.add_trace(
            go.Scatter(
                x=[fecha_conector, fecha_pill],
                y=[y_r, y_l],
                mode="lines",
                showlegend=False,
                legendgroup=p["grp"] if p.get("grp") else None,
                line=dict(color=p["conector"], width=1.1),
                opacity=0.82 if p["desplazada"] else 0.72,
                hoverinfo="skip",
            ),
            row=1,
            col=1,
        )
        fig.add_annotation(
            x=fecha_pill,
            y=y_l,
            showarrow=False,
            text=p["texto"],
            xanchor="left",
            yanchor="middle",
            align="left",
            font=dict(size=10.5, color=p["fg"], family="JetBrains Mono, Consolas, monospace"),
            bgcolor=p["bg"],
            bordercolor=p["borde"],
            borderwidth=1,
            borderpad=3,
            row=1,
            col=1,
        )

    # ---- PISO 2: VOLUMEN DIARIO + MEDIA 20 SESIONES ----
    es_alcista = df_ind["Close"] >= df_ind["Open"]
    vol_sobre_media = df_ind["Volume"] >= df_ind["VOL_MA20"]
    colores_vol = [
        ("rgba(38, 166, 154, 0.85)" if sm else "rgba(38, 166, 154, 0.38)")
        if alc
        else ("rgba(239, 83, 80, 0.85)" if sm else "rgba(239, 83, 80, 0.38)")
        for alc, sm in zip(es_alcista, vol_sobre_media)
    ]
    fig.add_trace(
        go.Bar(
            x=df_ind.index,
            y=df_ind["Volume"],
            name="Volumen",
            marker_color=colores_vol,
            marker_line_width=0,
            hovertemplate="Vol: %{y:,.0f}<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["VOL_MA20"],
            mode="lines",
            name="Vol. Prom. 20d",
            line=dict(color="#CBD5E1", width=1.25),
            hovertemplate="Prom. 20d: %{y:,.0f}<extra></extra>",
        ),
        row=2,
        col=1,
    )

    # ---- PISO 3: RSI (14) + BANDAS 35 / 50 / 70 ----
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["RSI_14"],
            mode="lines",
            name="RSI (14)",
            line=dict(color="#38BDF8", width=1.65),
            hovertemplate="RSI (14): %{y:.1f}<extra></extra>",
        ),
        row=3,
        col=1,
    )
    fig.add_hrect(
        y0=35,
        y1=70,
        fillcolor="rgba(148, 163, 184, 0.06)",
        line_width=0,
        layer="below",
        row=3,
        col=1,
    )
    fig.add_hline(y=70, line_dash="dash", line_color="rgba(248, 113, 113, 0.78)", line_width=1.0, row=3, col=1)
    fig.add_hline(y=50, line_dash="dot", line_color="rgba(148, 163, 184, 0.35)", line_width=0.9, row=3, col=1)
    fig.add_hline(y=35, line_dash="dash", line_color="rgba(52, 211, 153, 0.78)", line_width=1.0, row=3, col=1)

    # ---- CAPA EARNINGS (E): LÍNEA VERTICAL ÁMBAR EN LOS 3 PISOS ----
    if mostrar_earnings and info_earnings and info_earnings.get("disponible"):
        f_earn_raw = info_earnings.get("fecha_ts")
        if f_earn_raw is not None:
            f_earn = _al_mismo_tz(f_earn_raw, df_ind.index)
            if fecha_ini_x <= f_earn <= fecha_fin_x:
                for xref_i, yref_i in [("x", "y domain"), ("x2", "y2 domain"), ("x3", "y3 domain")]:
                    fig.add_shape(
                        type="line",
                        x0=f_earn,
                        x1=f_earn,
                        y0=0.0,
                        y1=1.0,
                        xref=xref_i,
                        yref=yref_i,
                        line=dict(color="#F59E0B", width=1.4, dash="dash"),
                        layer="below",
                    )
                f_earn_lbl = f_earn.strftime("%d %b")
                fig.add_annotation(
                    x=f_earn,
                    y=1.01,
                    xref="x",
                    yref="y domain",
                    text=f"<b>E</b> · {f_earn_lbl}",
                    showarrow=False,
                    xanchor="center",
                    yanchor="bottom",
                    font=dict(size=10.5, color="#111827", family="JetBrains Mono, Consolas, monospace"),
                    bgcolor="#F59E0B",
                    bordercolor="#FDE68A",
                    borderwidth=1,
                    borderpad=3,
                )

    # Etiquetas internas discretas en paneles inferiores
    fig.add_annotation(
        x=0.008,
        y=0.94,
        xref="x2 domain",
        yref="y2 domain",
        text="Volumen · Prom. 20d",
        showarrow=False,
        xanchor="left",
        yanchor="top",
        font=dict(size=11, color="#94A3B8"),
    )
    fig.add_annotation(
        x=0.008,
        y=0.94,
        xref="x3 domain",
        yref="y3 domain",
        text="RSI (14) · 35 / 50 / 70",
        showarrow=False,
        xanchor="left",
        yanchor="top",
        font=dict(size=11, color="#94A3B8"),
    )

    aplicar_layout_plotly_oscuro(
        fig,
        altura=altura_total,
        titulo=titulo_custom or f"{ticker} · Gráfico Diario 1D (Precio · Volumen · RSI 14)",
    )
    fig.update_layout(
        xaxis_rangeslider_visible=False,
        xaxis2_rangeslider_visible=False,
        xaxis3_rangeslider_visible=False,
        hovermode="x unified",
        hoverlabel=dict(bgcolor="#0F1522", bordercolor="#2B3852", font=dict(color="#F0F6FC", size=12)),
        legend=dict(orientation="h", yanchor="top", y=-0.105, xanchor="center", x=0.5),
        margin=dict(l=18, r=72, t=52, b=106),
    )
    fig.update_xaxes(
        range=[fecha_ini_x, fecha_fin_x],
        rangebreaks=[dict(bounds=["sat", "mon"])],
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikecolor="rgba(148, 163, 184, 0.45)",
        spikethickness=1,
        spikedash="dot",
    )
    fig.update_yaxes(
        side="right",
        tickprefix="$",
        range=[y_min_plot, y_max_plot],
        gridcolor="#232836",
        row=1,
        col=1,
    )
    fig.update_yaxes(
        side="right",
        showgrid=False,
        row=2,
        col=1,
    )
    fig.update_yaxes(
        side="right",
        range=[0, 100],
        tickvals=[35, 50, 70],
        showgrid=False,
        row=3,
        col=1,
    )
    return fig

def construir_grafico_timemachine(
    ticker: str,
    tm_res: Dict[str, Any],
    entry_price: float,
    stop_price: float,
    tp_price: float,
    tp2_ref: Optional[float] = None,
) -> go.Figure:
    """Grafica el abanico de percentiles (P10, P50, P90) de la simulación de Monte Carlo."""
    curvas = tm_res["curvas"]
    dias = curvas["dias"]

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p90"],
            mode="lines",
            name="Percentil 90 (Optimista)",
            line=dict(color="#34D399", width=1.5),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p10"],
            mode="lines",
            name="Percentil 10 (Adverso)",
            line=dict(color="#F87171", width=1.5),
            fill="tonexty",
            fillcolor="rgba(38, 166, 154, 0.11)",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p50"],
            mode="lines+markers",
            name="Mediana (P50)",
            line=dict(color="#38BDF8", width=2.4),
            marker=dict(size=4),
        )
    )

    fig.add_hline(
        y=tp_price,
        line_dash="dash",
        line_color="#10B981",
        annotation_text=f"TP Objetivo ${tp_price:,.2f}",
        annotation_position="top right",
        annotation_font_color="#6EE7B7",
    )
    if tp2_ref is not None and tp2_ref > 0 and abs(tp2_ref - tp_price) >= 0.05:
        fig.add_hline(
            y=tp2_ref,
            line_dash="dot",
            line_color="#38BDF8",
            annotation_text=f"TP2 (3R) ${tp2_ref:,.2f}",
            annotation_position="top right",
            annotation_font_color="#7DD3FC",
        )
    fig.add_hline(
        y=entry_price,
        line_dash="dot",
        line_color="#94A3B8",
        annotation_text=f"Entrada ${entry_price:,.2f}",
        annotation_position="top left",
        annotation_font_color="#CBD5E1",
    )
    fig.add_hline(
        y=stop_price,
        line_dash="dash",
        line_color="#EF4444",
        annotation_text=f"SL ${stop_price:,.2f}",
        annotation_position="bottom right",
        annotation_font_color="#FCA5A5",
    )

    aplicar_layout_plotly_oscuro(
        fig,
        altura=390,
        titulo=f"{ticker} · Abanico Probabilístico de Monte Carlo ({tm_res['n_sims']:,} escenarios · {tm_res['horizonte_dias']} sesiones)",
    )
    fig.update_xaxes(title_text="Sesiones Hábiles desde Entrada")
    fig.update_yaxes(title_text="Precio Simulado (USD)")
    fig.update_layout(
        legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5),
        margin=dict(l=48, r=20, t=48, b=72),
    )
    return fig


def construir_grafico_replay_cerrada(
    ticker: str,
    df_1d: pd.DataFrame,
    fecha_entrada: str,
    fecha_salida: str,
    precio_entrada: float,
    precio_salida: float,
) -> go.Figure:
    """Reconstruye en gráfico 1D el punto exacto de entrada y salida de una operación cerrada."""
    df_ind = calcular_indicadores_1d(df_1d)
    f_in = pd.to_datetime(fecha_entrada)
    f_out = pd.to_datetime(fecha_salida)
    inicio_v = f_in - pd.Timedelta(days=45)
    fin_v = f_out + pd.Timedelta(days=20)
    recorte = df_ind[(df_ind.index >= inicio_v) & (df_ind.index <= fin_v)]
    if len(recorte) < 15:
        recorte = df_ind.tail(75)

    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=recorte.index,
            open=recorte["Open"],
            high=recorte["High"],
            low=recorte["Low"],
            close=recorte["Close"],
            name="Precio 1D",
            increasing_line_color="#26A69A",
            decreasing_line_color="#EF5350",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=recorte.index,
            y=recorte["EMA_21"],
            mode="lines",
            name="EMA 21",
            line=dict(color="#FBBF24", width=1.5),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=recorte.index,
            y=recorte["EMA_50"],
            mode="lines",
            name="EMA 50",
            line=dict(color="#A78BFA", width=1.7),
        )
    )

    color_out = "#34D399" if precio_salida >= precio_entrada else "#EF4444"
    fig.add_trace(
        go.Scatter(
            x=[f_in, f_out],
            y=[precio_entrada, precio_salida],
            mode="lines+markers",
            name="Trayectoria Ejecutada",
            line=dict(color=color_out, width=2.2, dash="dot"),
            marker=dict(
                size=[11, 12],
                color=["#38BDF8", color_out],
                symbol=["triangle-up", "x"],
                line=dict(color="#FFFFFF", width=1.5),
            ),
        )
    )
    fig.add_hline(
        y=precio_entrada,
        line_dash="dot",
        line_color="#60A5FA",
        annotation_text=f"Entrada ${precio_entrada:,.2f} ({fecha_entrada})",
        annotation_position="top left",
        annotation_font_color="#93C5FD",
    )
    fig.add_hline(
        y=precio_salida,
        line_dash="dash",
        line_color=color_out,
        annotation_text=f"Salida ${precio_salida:,.2f} ({fecha_salida})",
        annotation_position="bottom right",
        annotation_font_color="#FCA5A5" if precio_salida < precio_entrada else "#6EE7B7",
    )

    aplicar_layout_plotly_oscuro(
        fig,
        altura=400,
        titulo=f"{ticker} · Auditoría Post-Mortem en Velas Diarias (1D)",
    )
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_yaxes(title_text="Precio (USD)")
    fig.update_layout(
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="top", y=-0.15, xanchor="center", x=0.5),
        margin=dict(l=48, r=20, t=48, b=66),
    )
    return fig


def construir_grafico_equity(df_eq: pd.DataFrame) -> go.Figure:
    """Grafica la evolución diaria del capital (Equity Curve) de la cuenta Paper."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df_eq["Fecha"],
            y=df_eq["Equity ($)"],
            mode="lines+markers",
            name="Capital (Equity)",
            line=dict(color="#26A69A", width=2.4),
            fill="tozeroy",
            fillcolor="rgba(38, 166, 154, 0.14)",
        )
    )
    capital_base = float(df_eq["Equity ($)"].iloc[0])
    fig.add_hline(
        y=capital_base,
        line_dash="dot",
        line_color="#8B949E",
        annotation_text=f"Base ${capital_base:,.2f}",
        annotation_position="top left",
        annotation_font_color="#9CA3AF",
    )
    aplicar_layout_plotly_oscuro(
        fig,
        altura=360,
        titulo="Curva de Capital · Cuenta Paper",
    )
    fig.update_xaxes(title_text="Fecha")
    fig.update_yaxes(title_text="Capital (USD)")
    return fig


if not verificar_acceso():
    st.stop()

# Lectura segura de credenciales desde Streamlit Secrets o entorno
api_k = os.environ.get("ALPACA_API_KEY", "").strip()
sec_k = os.environ.get("ALPACA_SECRET_KEY", "").strip()
try:
    if "alpaca" in st.secrets:
        api_k = str(st.secrets["alpaca"].get("api_key", api_k)).strip()
        sec_k = str(st.secrets["alpaca"].get("secret_key", sec_k)).strip()
except Exception:
    pass

with st.sidebar:
    md_html(
        """
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:12px;">
            <div class="inv-logo-mark" style="width:30px; height:30px; font-size:15px;">⚡</div>
            <div>
                <div style="font-weight:700; font-size:15px; color:#E6EDF3;">Inver<span style="color:#26A69A;">Sync</span></div>
                <div style="font-size:11px; color:#8B949E;">Control de Riesgo</div>
            </div>
        </div>
        """
    )
    riesgo_pct = st.select_slider(
        "Riesgo por Operación (%)",
        options=[0.25, 0.30, 0.50, 1.00],
        value=0.30,
    )
    max_posiciones = st.slider("Cupo Máx. Simultáneo", min_value=2, max_value=10, value=6)
    max_por_sector = st.slider("Tope por Sector", min_value=1, max_value=3, value=2)
    st.divider()
    st.caption("Conexión cifrada mediante Secrets de Streamlit Cloud.")
    if st.button("Cerrar Sesión", use_container_width=True):
        st.session_state["autenticado"] = False
        st.rerun()

if not api_k or not sec_k:
    st.error("Faltan las credenciales `[alpaca]` en los Secrets de Streamlit Cloud.")
    st.stop()

try:
    broker = AlpacaPaperBroker(api_key=api_k, secret_key=sec_k, paper_only=True)
    cuenta = broker.obtener_cuenta()
    reloj = broker.obtener_reloj_mercado()
    posiciones_activas = broker.obtener_posiciones()
    ordenes_abiertas = broker.obtener_ordenes_abiertas()
except Exception as err:
    st.error(f"No fue posible conectar con Alpaca Paper API: {err}")
    st.stop()

mercado_abierto = bool(reloj.get("is_open", False))
riesgo_usd = round(cuenta["equity"] * (riesgo_pct / 100.0), 2)

# Precargar el escaneo del Swingfolio 30 + SPY si aún no existe en sesión
tickers_base = tuple(obtener_tickers_base())
tickers_descarga = tuple(sorted(set(tickers_base) | {"SPY"}))
mapa_sectores_base = obtener_mapa_sectores()

if "activos_manuales" not in st.session_state:
    st.session_state["activos_manuales"] = {}

if "df_radar" not in st.session_state:
    with st.spinner("Sincronizando 2 años de velas diarias (1D) del Swingfolio 30 y S&P 500..."):
        datos_all, fallidos_init = cargar_datos_swingfolio(tickers_descarga)
        df_spy_init = datos_all.get("SPY")
        datos_swing = {k: v for k, v in datos_all.items() if k in set(tickers_base)}
        fallidos_swing = [t for t in fallidos_init if t in set(tickers_base)]
        st.session_state["datos_1d"] = datos_swing
        st.session_state["df_spy"] = df_spy_init
        st.session_state["df_radar"] = escanear_swingfolio(datos_swing, mapa_sectores_base)
        st.session_state["fallidos_1d"] = fallidos_swing

df_radar_base: pd.DataFrame = st.session_state.get("df_radar", pd.DataFrame())
datos_1d_base: Dict[str, pd.DataFrame] = st.session_state.get("datos_1d", {})
df_spy: Optional[pd.DataFrame] = st.session_state.get("df_spy")
fallidos: List[str] = st.session_state.get("fallidos_1d", [])

# Unificar universo: Swingfolio 30 + activos consultados manualmente en la sesión
activos_manuales: Dict[str, Dict[str, Any]] = st.session_state.get("activos_manuales", {})
datos_1d: Dict[str, pd.DataFrame] = dict(datos_1d_base)
mapa_sectores: Dict[str, str] = dict(mapa_sectores_base)

filas_manuales_extra: List[Dict[str, Any]] = []
for tk_m, info_m in activos_manuales.items():
    datos_1d[tk_m] = info_m["df_1d"]
    mapa_sectores[tk_m] = info_m["sector"]
    if df_radar_base.empty or tk_m not in set(df_radar_base["Ticker"].tolist()):
        filas_manuales_extra.append(info_m["evaluacion"])

if filas_manuales_extra and not df_radar_base.empty:
    df_radar = pd.concat([pd.DataFrame(filas_manuales_extra), df_radar_base], ignore_index=True)
elif filas_manuales_extra:
    df_radar = pd.DataFrame(filas_manuales_extra)
else:
    df_radar = df_radar_base.copy()

# Asegurar columnas, nombre corporativo y Precio Actual ($) junto a Precio de Entrada ($)
cotizaciones_vivo: Dict[str, Dict[str, Optional[float]]] = {}
if not df_radar.empty:
    if "TP1 2R ($)" not in df_radar.columns:
        riesgo_col = (df_radar["Cierre ($)"] - df_radar["Stop Sugerido ($)"]).clip(lower=0.01)
        df_radar["TP1 2R ($)"] = (df_radar["Cierre ($)"] + 2.0 * riesgo_col).round(2)
    if "TP2 3R ($)" not in df_radar.columns:
        df_radar["TP2 3R ($)"] = df_radar["Objetivo 1:3 ($)"]
    if "Lectura Táctica" not in df_radar.columns:
        df_radar["Lectura Táctica"] = "Pulsa Actualizar Escáner y Precios para ver la lectura detallada."

    simbolos_cotizar = tuple(
        sorted(
            set(df_radar["Ticker"].astype(str).str.upper().tolist())
            | {str(o.get("symbol", "")).upper() for o in ordenes_abiertas if o.get("symbol")}
        )
    )
    cotizaciones_vivo = obtener_cotizaciones_alpaca_iex(
        tickers=simbolos_cotizar,
        api_key=api_k,
        secret_key=sec_k,
        mercado_abierto=mercado_abierto,
    )

    empresas_col: List[str] = []
    precios_actuales: List[float] = []
    variaciones_actuales: List[float] = []
    for _, r_tk in df_radar.iterrows():
        sym_r = str(r_tk["Ticker"]).upper()
        empresas_col.append(obtener_nombre_empresa(sym_r, activos_manuales))
        cierre_1d_r = float(r_tk["Cierre ($)"])
        var_1d_r = float(r_tk["Var 1D (%)"])
        snap_r = cotizaciones_vivo.get(sym_r)
        if mercado_abierto and snap_r and snap_r.get("precio"):
            precios_actuales.append(float(snap_r["precio"]))
            variaciones_actuales.append(
                float(snap_r["var_pct"]) if snap_r.get("var_pct") is not None else var_1d_r
            )
        else:
            precios_actuales.append(cierre_1d_r)
            variaciones_actuales.append(var_1d_r)

    df_radar["Empresa"] = empresas_col
    df_radar["Precio Actual ($)"] = precios_actuales
    df_radar["Entrada ($)"] = df_radar["Cierre ($)"].astype(float).round(2)
    df_radar["Var 1D (%)"] = variaciones_actuales

activos_en_uso = {
    str(p.get("symbol", "")).upper() for p in posiciones_activas if p.get("symbol")
} | {
    str(o.get("symbol", "")).upper() for o in ordenes_abiertas if o.get("symbol")
}
ultimo_cierre_hdr = str(df_radar["Fecha Vela"].iloc[0]) if not df_radar.empty else "Pendiente"

render_cabecera_ejecutiva(
    equity=float(cuenta["equity"]),
    cupo_usado=len(activos_en_uso),
    cupo_max=max_posiciones,
    mercado_abierto=mercado_abierto,
    ultimo_cierre=ultimo_cierre_hdr,
    cuenta_id=str(cuenta.get("id", "")),
)

# Cinta secundaria de liquidez y presupuesto operativo
md_html(
    f"""
    <div class="inv-kpi-grid">
        <div class="inv-kpi-card">
            <div class="inv-kpi-title">Efectivo Disponible</div>
            <div class="inv-kpi-value">${cuenta['cash']:,.2f}</div>
            <div class="inv-kpi-sub">Cuenta {cuenta['status']}</div>
        </div>
        <div class="inv-kpi-card">
            <div class="inv-kpi-title">Poder de Compra</div>
            <div class="inv-kpi-value">${cuenta['buying_power']:,.2f}</div>
            <div class="inv-kpi-sub">Margen operativo Paper</div>
        </div>
        <div class="inv-kpi-card">
            <div class="inv-kpi-title">Presupuesto de Riesgo (1R)</div>
            <div class="inv-kpi-value" style="color:#26A69A;">${riesgo_usd:,.2f}</div>
            <div class="inv-kpi-sub">{riesgo_pct:.2f}% del capital · Meta TP1 +${riesgo_usd * 2.0:,.2f}</div>
        </div>
        <div class="inv-kpi-card">
            <div class="inv-kpi-title">Exposición Actual</div>
            <div class="inv-kpi-value">{len(posiciones_activas)} pos · {len(ordenes_abiertas)} órd</div>
            <div class="inv-kpi-sub">Tope sectorial: máx. {max_por_sector} activos</div>
        </div>
    </div>
    """
)

# Barra ejecutiva de Clima General del Mercado (S&P 500 - SPY)
reg_spy = evaluar_regimen_mercado(df_spy)
if reg_spy.get("disponible"):
    var_spy = float(reg_spy["var_1d_pct"])
    c_var_spy = "#34D399" if var_spy >= 0 else "#F87171"
    md_html(
        f"""
        <div style="background:#121722; border:1px solid #252B3B; border-left:4px solid {reg_spy['color']}; border-radius:10px; padding:10px 16px; margin-bottom:10px; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px;">
            <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                <span style="font-size:11px; text-transform:uppercase; letter-spacing:0.06em; color:#8B949E; font-weight:700;">Clima S&amp;P 500 (SPY 1D)</span>
                {badge_html(reg_spy['estado'], reg_spy['variante'])}
                <span class="mono" style="font-size:13px; color:#E6EDF3; font-weight:600;">${reg_spy['cierre']:,.2f} <span style="color:{c_var_spy};">({var_spy:+.2f}%)</span> · RSI {reg_spy['rsi_14']:.1f}</span>
            </div>
            <div style="font-size:12.5px; color:#B6C0CE;">{html.escape(reg_spy['detalle'])}</div>
        </div>
        """
    )

# Menú Principal: Barra de 5 Botones Sólidos (Azul Cobalto activo / Pizarra inactivo)
estacion_activa = render_barra_navegacion_botones()

# ==============================================================================
# ESTACIÓN 01: RADAR SWINGFOLIO 30 + BUSCADOR MANUAL + GUÍA DE SEÑALES
# ==============================================================================
if estacion_activa == "radar":
    opciones_filtro_radar = [
        "Universo completo (30 + manuales)",
        "Señales Activas y En Vigilancia",
        "Solo Señales Activas",
        "En Tendencia (Sobre EMAs)",
        "Solo Zona Extendida (+1.5σ)",
    ]
    idx_flt_guardado = int(st.session_state.get("filtro_radar_idx", 0))
    if idx_flt_guardado >= len(opciones_filtro_radar):
        idx_flt_guardado = 0

    col_btn1, col_btn2, col_flt = st.columns([1.35, 0.95, 1.7])
    with col_btn1:
        ejecutar_scan = st.button(
            "Actualizar Escáner y Precios",
            type="primary",
            use_container_width=True,
        )
    with col_btn2:
        forzar_refresco = st.button("Limpiar Caché", use_container_width=True)
    with col_flt:
        filtro_vista = st.selectbox(
            "Filtro del Radar",
            options=opciones_filtro_radar,
            index=idx_flt_guardado,
            label_visibility="collapsed",
        )
        st.session_state["filtro_radar_idx"] = opciones_filtro_radar.index(filtro_vista)

    if forzar_refresco:
        cargar_datos_swingfolio.clear()
        cargar_datos_etfs_sectoriales.clear()
        evaluar_salud_negocio_4d.clear()
        cargar_ticker_individual_1d.clear()
        obtener_cotizaciones_alpaca_iex.clear()
        st.session_state.pop("datos_1d", None)
        st.session_state.pop("df_spy", None)
        st.session_state.pop("df_radar", None)
        st.session_state.pop("fallidos_1d", None)
        st.session_state.pop("tm_cache", None)
        st.rerun()

    if ejecutar_scan:
        obtener_cotizaciones_alpaca_iex.clear()
        with st.spinner("Actualizando precios actuales y velas diarias (1D) del Swingfolio 30..."):
            datos_all_up, fallidos_up = cargar_datos_swingfolio(tickers_descarga)
            df_spy_up = datos_all_up.get("SPY")
            datos_swing_up = {k: v for k, v in datos_all_up.items() if k in set(tickers_base)}
            st.session_state["datos_1d"] = datos_swing_up
            st.session_state["df_spy"] = df_spy_up
            st.session_state["df_radar"] = escanear_swingfolio(datos_swing_up, mapa_sectores_base)
            st.session_state["fallidos_1d"] = [t for t in fallidos_up if t in set(tickers_base)]
            st.rerun()

    # --- BUSCADOR MANUAL LIBRE (CUALQUIER ACCIÓN DE EE. UU.) ---
    with st.expander(
        "🔎 Buscador Manual Libre — Calcular Entrada, SL, TP1 (+2R) y TP2 (+3R) de cualquier acción",
        expanded=bool(activos_manuales),
    ):
        st.caption(
            "Consulta cualquier acción estadounidense fuera de las 30 base (ej. TTWO, AMD, UBER, DIS, AVGO). "
            "El motor verifica su disponibilidad en Alpaca Paper, calcula sus niveles técnicos 1D y la habilita en 02 · Análisis y Ejecución."
        )
        with st.form("form_busqueda_manual_swing"):
            cm1, cm2, cm3 = st.columns([1.5, 1.3, 1.2])
            with cm1:
                tk_query_in = st.text_input(
                    "Ticker en EE. UU.",
                    placeholder="Ej: TTWO, AMD, PLTR, DIS...",
                ).strip().upper()
            with cm2:
                sector_manual_in = st.selectbox(
                    "Clasificación sectorial (para control de cupo)",
                    options=["Búsqueda Manual"] + sorted(set(mapa_sectores_base.values())),
                )
            with cm3:
                md_html("<div style='margin-top:27px;'></div>")
                btn_calc_manual = st.form_submit_button(
                    "Calcular Niveles 1D",
                    type="primary",
                    use_container_width=True,
                )

        if btn_calc_manual:
            if not tk_query_in or not re.match(r"^[A-Z0-9.\-]{1,10}$", tk_query_in):
                st.error("Ingresa un símbolo de ticker válido (ej. TTWO, AMD, BRK-B).")
            else:
                with st.spinner(f"Validando {tk_query_in} en Alpaca Paper y descargando 2 años de velas 1D..."):
                    nombre_alpaca = NOMBRES_EMPRESAS_BASE.get(tk_query_in, tk_query_in)
                    negociable_alpaca = True
                    try:
                        info_asset = broker.validar_activo(tk_query_in)
                        raw_name = str(info_asset.get("name") or "").strip()
                        if raw_name:
                            raw_name = re.sub(
                                r"\s+(Common Stock|Ordinary Shares|Class [A-C].*)$",
                                "",
                                raw_name,
                                flags=re.IGNORECASE,
                            ).strip()
                            nombre_alpaca = raw_name or nombre_alpaca
                        negociable_alpaca = bool(
                            info_asset.get("tradable", False)
                            and str(info_asset.get("status", "")).lower() == "active"
                        )
                    except Exception:
                        negociable_alpaca = False

                    df_man = datos_1d.get(tk_query_in)
                    if df_man is None or df_man.empty:
                        df_man = cargar_ticker_individual_1d(tk_query_in)

                    if df_man is None or len(df_man) < 60:
                        st.error(
                            f"No se encontraron suficientes velas diarias (mínimo 60 sesiones) para `{tk_query_in}`."
                        )
                    else:
                        sec_final = mapa_sectores_base.get(tk_query_in, sector_manual_in)
                        eval_man = evaluar_activo_1d(tk_query_in, df_man, sector=sec_final)
                        st.session_state["activos_manuales"][tk_query_in] = {
                            "ticker": tk_query_in,
                            "nombre": nombre_alpaca,
                            "sector": sec_final,
                            "tradable": negociable_alpaca,
                            "df_1d": df_man,
                            "evaluacion": eval_man,
                        }
                        obtener_cotizaciones_alpaca_iex.clear()
                        st.session_state["ultimo_manual_tk"] = tk_query_in
                        st.session_state["ticker_activo"] = tk_query_in
                        st.rerun()

        ult_tk_man = st.session_state.get("ultimo_manual_tk")
        if ult_tk_man and ult_tk_man in activos_manuales:
            datos_m = activos_manuales[ult_tk_man]
            ev_m = datos_m["evaluacion"]
            ent_m = float(ev_m["Cierre ($)"])
            snap_man = cotizaciones_vivo.get(ult_tk_man)
            px_act_m = float(snap_man["precio"]) if (mercado_abierto and snap_man and snap_man.get("precio")) else ent_m
            sl_m = float(ev_m["Stop Sugerido ($)"])
            tp1_m = float(ev_m["TP1 2R ($)"])
            tp2_m = float(ev_m["TP2 3R ($)"])
            riesgo_acc_m = max(0.01, round(ent_m - sl_m, 2))
            qty_m = max(0, min(math.floor(riesgo_usd / riesgo_acc_m), math.floor(cuenta["cash"] / max(0.01, ent_m))))
            inv_m = round(qty_m * ent_m, 2)
            loss_m = round(qty_m * riesgo_acc_m, 2)
            gain_tp1_m = round(qty_m * (tp1_m - ent_m), 2)
            gain_tp2_m = round(qty_m * (tp2_m - ent_m), 2)

            est_m_txt = formatear_estado_corto(str(ev_m["Estado"]), int(ev_m["Prioridad"]))
            diag_m_txt = construir_diagnostico_fila(ev_m, riesgo_usd)
            pill_m = variante_badge_prioridad(int(ev_m["Prioridad"]))
            alpaca_badge = (
                badge_html("ALPACA TRADABLE", "pass")
                if datos_m["tradable"]
                else badge_html("NO DISPONIBLE EN ALPACA", "block")
            )

            md_html(
                f"""
                <div class="inv-ticket" style="margin-top:8px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
                        <div>
                            <span style="font-family:'JetBrains Mono',monospace; font-size:19px; font-weight:700; color:#E6EDF3;">{ult_tk_man}</span>
                            <span style="font-size:13px; color:#8B949E; margin-left:8px;">{html.escape(datos_m['nombre'])} · {html.escape(datos_m['sector'])}</span>
                        </div>
                        <div style="display:flex; gap:6px; flex-wrap:wrap;">{alpaca_badge} {badge_html(est_m_txt, pill_m)}</div>
                    </div>
                    <div style="font-size:13px; color:#B6C0CE; margin-bottom:10px;">
                        <b style="color:#E6EDF3;">Diagnóstico:</b> {html.escape(diag_m_txt)}
                    </div>
                    <div class="inv-kpi-grid" style="margin-bottom:6px;">
                        <div class="inv-kpi-card" style="padding:10px 12px;">
                            <div class="inv-kpi-title">Precio Actual / Entrada 1D</div>
                            <div class="inv-kpi-value" style="font-size:18px; color:#93C5FD;">${px_act_m:,.2f} / ${ent_m:,.2f}</div>
                            <div class="inv-kpi-sub">RSI {float(ev_m['RSI 14']):.1f} · Z {float(ev_m['Z-Score']):+.2f}σ</div>
                        </div>
                        <div class="inv-kpi-card" style="padding:10px 12px;">
                            <div class="inv-kpi-title">Stop Loss Técnico (-1R)</div>
                            <div class="inv-kpi-value" style="font-size:18px; color:#FCA5A5;">${sl_m:,.2f}</div>
                            <div class="inv-kpi-sub">-{float(ev_m['Dist. Stop (%)']):.2f}% · Riesgo -${loss_m:,.2f}</div>
                        </div>
                        <div class="inv-kpi-card" style="padding:10px 12px; border-color:rgba(16,185,129,0.45);">
                            <div class="inv-kpi-title">TP1 Principal (+2.0R · Alpaca)</div>
                            <div class="inv-kpi-value" style="font-size:18px; color:#6EE7B7;">${tp1_m:,.2f}</div>
                            <div class="inv-kpi-sub">{qty_m} acc. (${inv_m:,.0f}) · Meta +${gain_tp1_m:,.2f}</div>
                        </div>
                        <div class="inv-kpi-card" style="padding:10px 12px;">
                            <div class="inv-kpi-title">TP2 Extendido (+3.0R · Ref.)</div>
                            <div class="inv-kpi-value" style="font-size:18px; color:#38BDF8;">${tp2_m:,.2f}</div>
                            <div class="inv-kpi-sub">Proyección +${gain_tp2_m:,.2f}</div>
                        </div>
                    </div>
                </div>
                """
            )

            cb_m1, cb_m2 = st.columns([1.6, 1.0])
            with cb_m1:
                st.button(
                    f"Abrir {ult_tk_man} en 02 · Análisis y Ejecución ➔",
                    key="btn_jump_analisis_man",
                    type="primary",
                    use_container_width=True,
                    on_click=cambiar_estacion,
                    args=("analisis", ult_tk_man),
                )
            with cb_m2:
                if st.button("Limpiar Búsquedas Manuales", key="btn_clear_man", use_container_width=True):
                    st.session_state["activos_manuales"] = {}
                    st.session_state.pop("ultimo_manual_tk", None)
                    st.rerun()

    if df_radar.empty:
        st.warning("No se pudieron obtener velas diarias en este momento. Intenta actualizar en unos segundos.")
    else:
        if fallidos:
            st.caption(f"Sin datos completos para: {', '.join(fallidos)}")

        n_senales = int((df_radar["Prioridad"] <= 3).sum())
        n_vig = int((df_radar["Prioridad"] == 4).sum())
        n_tend = int((df_radar["Prioridad"] == 6).sum())
        fecha_ultima = str(df_radar["Fecha Vela"].iloc[0])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Señales Activas", f"{n_senales}")
        m2.metric("En Vigilancia", f"{n_vig}")
        m3.metric("En Tendencia", f"{n_tend}")
        m4.metric("Último Cierre 1D", fecha_ultima)

        # Semáforo de Rotación Sectorial (9 ETFs SPDR vs SPY)
        info_sectores_radar = render_semaforo_rotacion_sectorial(df_radar)

        if filtro_vista == "Señales Activas y En Vigilancia":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 4].copy()
        elif filtro_vista == "Solo Señales Activas":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 3].copy()
        elif filtro_vista == "En Tendencia (Sobre EMAs)":
            df_mostrar = df_radar[df_radar["Prioridad"] == 6].copy()
        elif filtro_vista == "Solo Zona Extendida (+1.5σ)":
            df_mostrar = df_radar[df_radar["Prioridad"] == 5].copy()
        else:
            df_mostrar = df_radar.copy()

        df_mostrar["Diagnóstico"] = [
            construir_diagnostico_fila(fila_r, riesgo_usd)
            for _, fila_r in df_mostrar.iterrows()
        ]
        df_mostrar["Estado"] = [
            formatear_estado_corto(est, int(pri))
            for est, pri in zip(df_mostrar["Estado"], df_mostrar["Prioridad"])
        ]
        df_mostrar["Stop Loss ($)"] = df_mostrar["Stop Sugerido ($)"]

        pos_ent_col: List[float] = []
        dist_zona_col: List[float] = []
        for _, fila_hm in df_mostrar.iterrows():
            tk_hm = str(fila_hm["Ticker"]).upper()
            px_hm = float(fila_hm["Precio Actual ($)"])
            pri_hm = int(fila_hm["Prioridad"])
            sl_hm = float(fila_hm["Stop Sugerido ($)"])
            plan_r = calcular_plan_heatmap_1d(
                df_1d=datos_1d.get(tk_hm),
                precio_ref=px_hm,
                prioridad=pri_hm,
                stop_actual=sl_hm,
            )
            if plan_r.get("disponible"):
                pos_ent_col.append(float(plan_r["entrada_plan"]))
                dist_zona_col.append(float(plan_r["dist_entrada_pct"]))
            else:
                pos_ent_col.append(float(fila_hm["Entrada ($)"]))
                dist_zona_col.append(0.0)

        df_mostrar["Pos. Entrada ($)"] = pos_ent_col
        df_mostrar["Dist. Zona (%)"] = dist_zona_col

        cols_tabla = [
            "Ticker",
            "Empresa",
            "Estado",
            "Precio Actual ($)",
            "Pos. Entrada ($)",
            "Dist. Zona (%)",
            "Var 1D (%)",
            "Entrada ($)",
            "Stop Loss ($)",
            "TP1 2R ($)",
            "TP2 3R ($)",
            "Dist. Stop (%)",
            "RSI 14",
            "Z-Score",
            "Sector",
            "Diagnóstico",
        ]

        df_mostrar = enriquecer_radar_con_sectores(df_mostrar, info_sectores_radar)
        if "ETF" in df_mostrar.columns and "Clima Sector" in df_mostrar.columns and "Estado" in cols_tabla:
            idx_est_col = cols_tabla.index("Estado") + 1
            for col_extra in ("Clima Sector", "ETF"):
                if col_extra not in cols_tabla:
                    cols_tabla.insert(idx_est_col, col_extra)

        fuente_px_txt = (
            "Cotización en vivo Alpaca IEX (refresco 60s)"
            if mercado_abierto
            else f"Precio al cierre oficial NY ({fecha_ultima})"
        )
        md_html(
            f"""
            <div style="display:flex; justify-content:space-between; align-items:baseline; flex-wrap:wrap; gap:10px; margin:6px 0 8px 0;">
                <div style="font-size:16px; font-weight:700; color:#E6EDF3;">Panel General · Semáforo Técnico 1D</div>
                <div style="font-size:12px; color:#94A3B8;">Fuente precios: <b style="color:#E6EDF3;">{html.escape(fuente_px_txt)}</b></div>
            </div>
            """
        )

        df_tabla_vis = df_mostrar[cols_tabla].copy()
        if df_tabla_vis.empty:
            st.info("No hay activos que coincidan con la combinación actual de filtro de señal y filtro de ETF/Sector.")
        else:
            st.dataframe(
                estilizar_tabla_radar(df_tabla_vis),
                use_container_width=True,
                hide_index=True,
                height=min(680, 46 + 36 * max(len(df_tabla_vis), 3)),
                column_config={
                    "Ticker": st.column_config.TextColumn("Ticker", width="small"),
                    "Empresa": st.column_config.TextColumn("Empresa", width="medium"),
                    "Estado": st.column_config.TextColumn("Estado", width="medium"),
                    "ETF": st.column_config.TextColumn("ETF", width="small"),
                    "Clima Sector": st.column_config.TextColumn("Clima Sector", width="medium"),
                    "Precio Actual ($)": st.column_config.NumberColumn("Precio Actual", format="$%.2f"),
                    "Pos. Entrada ($)": st.column_config.NumberColumn("Pos. Entrada", format="$%.2f"),
                    "Dist. Zona (%)": st.column_config.NumberColumn("Dist. Zona", format="%+.2f%%"),
                    "Var 1D (%)": st.column_config.NumberColumn("Var 1D", format="%+.2f%%"),
                    "Entrada ($)": st.column_config.NumberColumn("Cierre 1D", format="$%.2f"),
                    "Stop Loss ($)": st.column_config.NumberColumn("Stop Loss", format="$%.2f"),
                    "TP1 2R ($)": st.column_config.NumberColumn("TP1 (2R)", format="$%.2f"),
                    "TP2 3R ($)": st.column_config.NumberColumn("TP2 (3R)", format="$%.2f"),
                    "Dist. Stop (%)": st.column_config.NumberColumn("Riesgo %", format="-%.2f%%"),
                    "RSI 14": st.column_config.NumberColumn("RSI", format="%.1f"),
                    "Z-Score": st.column_config.NumberColumn("Z-Score", format="%+.2f"),
                    "Sector": st.column_config.TextColumn("Sector", width="medium"),
                    "Diagnóstico": st.column_config.TextColumn("Diagnóstico", width="large"),
                },
            )
        # Cuadro explicativo institucional de las 5 señales del Semáforo 1D
        render_cuadro_explicativo_senales_html(df_radar=df_radar, mercado_abierto=mercado_abierto)

# ==============================================================================
# ESTACIÓN 02: ANÁLISIS Y EJECUCIÓN (GRÁFICO 1D + MONTE CARLO + BOLETA ALPACA)
# ==============================================================================
elif estacion_activa == "analisis":
    if df_radar.empty:
        st.warning("Escanea primero el Swingfolio 30 en la estación 01 · Radar y Buscador.")
    else:
        opciones_tk = df_radar["Ticker"].tolist()
        mapa_etiquetas_tk = {
            tk: f"{tk} — {obtener_nombre_empresa(tk, activos_manuales)}"
            for tk in opciones_tk
        }
        tk_default = st.session_state.get("ticker_activo", opciones_tk[0])
        if tk_default not in opciones_tk:
            tk_default = opciones_tk[0]

        st.markdown("##### 01 · Plan de Operación e Inspección Técnica 1D")
        col_sel, col_meta, col_modo, col_hor = st.columns([1.45, 1.3, 1.05, 1.15])
        with col_sel:
            tk_boleta = st.selectbox(
                "Empresa a analizar",
                options=opciones_tk,
                index=opciones_tk.index(tk_default),
                format_func=lambda x: mapa_etiquetas_tk.get(x, x),
                key="sel_tk_boleta",
            )
            st.session_state["ticker_activo"] = tk_boleta

        fila_b = df_radar[df_radar["Ticker"] == tk_boleta].iloc[0]
        df_b = datos_1d[tk_boleta]
        nombre_emp_b = str(fila_b.get("Empresa") or obtener_nombre_empresa(tk_boleta, activos_manuales))
        px_actual_b = float(fila_b["Precio Actual ($)"])
        cierre_1d_b = float(fila_b["Cierre ($)"])
        liq_b = calcular_liquidez_20d(df_b)

        with col_meta:
            meta_sel = st.selectbox(
                "Objetivo para Orden Bracket (Alpaca)",
                options=["TP1 · Meta Principal (+2.0R)", "TP2 · Meta Extendida (+3.0R)"],
                index=0,
                key=f"meta_sel_{tk_boleta}",
            )
        es_tp1 = meta_sel.startswith("TP1")
        tag_meta = "tp1" if es_tp1 else "tp2"

        estado_b = str(fila_b["Estado"])
        idx_modo_def = 0
        if "EMA" in estado_b:
            idx_modo_def = 1
        elif "FIN CICLO" in estado_b:
            idx_modo_def = 2

        with col_modo:
            modo_tm = st.selectbox(
                "Patrón Backtest (2A)",
                options=["AMBOS", "EMA", "ZONA_ROJA"],
                index=idx_modo_def,
                key=f"modo_tm_{tk_boleta}",
            )
        with col_hor:
            horizonte_tm = st.slider(
                "Horizonte Swing (sesiones)",
                min_value=10,
                max_value=30,
                value=20,
                step=5,
                key=f"hor_tm_{tk_boleta}",
            )

        p1, p2, p3, p4 = st.columns([1.0, 1.0, 1.05, 1.25])
        with p1:
            entry_in = st.number_input(
                "Precio de Entrada ($)",
                min_value=0.05,
                value=cierre_1d_b,
                step=0.10,
                format="%.2f",
                key=f"entry_{tk_boleta}",
                help=f"Precio Actual: ${px_actual_b:,.2f} | Precio Señal 1D: ${cierre_1d_b:,.2f}",
            )
        with p2:
            stop_in = st.number_input(
                "Stop Loss ($)",
                min_value=0.01,
                value=float(fila_b["Stop Sugerido ($)"]),
                step=0.10,
                format="%.2f",
                key=f"stop_{tk_boleta}",
            )

        riesgo_base_calc = max(0.01, round(entry_in - stop_in, 2))
        tp1_calc = round(entry_in + 2.0 * riesgo_base_calc, 2)
        tp2_calc = round(entry_in + 3.0 * riesgo_base_calc, 2)
        valor_tp_def = float(fila_b["TP1 2R ($)"]) if es_tp1 else float(fila_b["TP2 3R ($)"])

        with p3:
            tp_in = st.number_input(
                f"Take Profit Alpaca ({'TP1 +2R' if es_tp1 else 'TP2 +3R'}) ($)",
                min_value=0.05,
                value=valor_tp_def,
                step=0.10,
                format="%.2f",
                key=f"tp_{tk_boleta}_{tag_meta}",
                help=f"Con tu entrada y Stop actuales -> TP1 (2R): ${tp1_calc:,.2f} | TP2 (3R): ${tp2_calc:,.2f}",
            )
        with p4:
            tipo_orden = st.radio(
                "Tipo de Orden de Entrada",
                options=["Limit (Precio exacto)", "Market (Apertura/Vivo)"],
                index=0,
                key=f"tipo_ord_{tk_boleta}",
            )

        es_orden_limit = tipo_orden.startswith("Limit")
        desv_actual_vs_ent = ((px_actual_b - entry_in) / entry_in * 100.0) if entry_in > 0 else 0.0
        color_desv = "#FBBF24" if abs(desv_actual_vs_ent) >= 1.2 else "#34D399"

        est_boleta_corto = formatear_estado_corto(estado_b, int(fila_b["Prioridad"]))
        dist_stop_actual_b = round((riesgo_base_calc / entry_in) * 100.0, 2) if entry_in > 0 else 0.0
        diag_boleta_txt = construir_diagnostico_claro(
            estado_raw=estado_b,
            prioridad=int(fila_b["Prioridad"]),
            z_score=float(fila_b["Z-Score"]),
            rsi=float(fila_b["RSI 14"]),
            dist_stop_pct=dist_stop_actual_b,
            riesgo_accion=riesgo_base_calc,
            riesgo_presupuesto_1r=riesgo_usd,
        )
        ratio_preview = round((tp_in - entry_in) / max(0.01, entry_in - stop_in), 2)

        md_html(
            f"""
            <div style="background:#111723; border:1px solid #252E42; border-radius:9px; padding:10px 14px; margin:4px 0 12px 0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; font-size:13px;">
                <div style="display:flex; align-items:center; gap:12px; flex-wrap:wrap;">
                    {badge_html(est_boleta_corto, variante_badge_prioridad(int(fila_b['Prioridad'])))}
                    <span style="color:#E6EDF3; font-weight:600;">{html.escape(nombre_emp_b)}</span>
                    <span style="color:#8B949E;">Precio Actual: <b class="mono" style="color:#F8FAFC;">${px_actual_b:,.2f}</b> <span class="mono" style="color:{color_desv};">({desv_actual_vs_ent:+.2f}% vs. entrada)</span></span>
                    <span style="color:#8B949E;">RSI: <b class="mono" style="color:#E6EDF3;">{float(fila_b['RSI 14']):.1f}</b> · Z: <b class="mono" style="color:#E6EDF3;">{float(fila_b['Z-Score']):+.2f}σ</b> · ATR: <b class="mono" style="color:#E6EDF3;">${float(fila_b['ATR 14 ($)']):.2f}</b> · Liq: <b class="mono" style="color:#E6EDF3;">${liq_b['volumen_usd_20d'] / 1e6:,.0f}M/d</b></span>
                </div>
                <div style="color:#B6C0CE; font-size:12.5px;">{html.escape(diag_boleta_txt)}</div>
            </div>
            """
        )

        # Auditoría Earnings independiente del interruptor visual del gráfico
        # Mapa HeatMap 1D: Posible Entrada proyectada + 1.ª Zona Verde + carga en 1 clic
        plan_hm_b = calcular_plan_heatmap_1d(
            df_1d=df_b,
            precio_ref=px_actual_b if mercado_abierto else cierre_1d_b,
            prioridad=int(fila_b["Prioridad"]),
            stop_actual=float(fila_b["Stop Sugerido ($)"]),
        )
        render_panel_heatmap_estacion02(
            tk=tk_boleta,
            plan_hm=plan_hm_b,
            cierre_1d=cierre_1d_b,
            stop_sug_1d=float(fila_b["Stop Sugerido ($)"]),
            tp1_sug_1d=float(fila_b["TP1 2R ($)"]),
            tp2_sug_1d=float(fila_b["TP2 3R ($)"]),
            entry_actual_input=entry_in,
        )
        
        info_earn_auditoria = obtener_proximo_earnings(tk_boleta, horizonte_dias=horizonte_tm)

        # Sello Fundamental (4 Checks de John): ¿Rebaja de precio o deterioro del negocio?
        info_salud_b = evaluar_salud_negocio_4d(tk_boleta, precio_ref=px_actual_b)
        render_sello_salud_negocio_html(
            salud=info_salud_b,
            z_score=float(fila_b["Z-Score"]),
            prioridad=int(fila_b["Prioridad"]),
        )
        
        # Gráfico 1D visible por defecto en esta estación (ventana + 6 capas persistentes)
        with st.expander(
            f"📊 Gráfico Diario 1D — {tk_boleta} ({nombre_emp_b}) · Niveles Entrada / SL / TP1 / TP2",
            expanded=True,
        ):
            cfg_g_b = render_controles_grafico_1d(prefijo="analisis", ventana_default="6M", compacto=False)
            px_ref_sr_b = px_actual_b if mercado_abierto else cierre_1d_b
            niveles_sr_b = (
                calcular_niveles_horizontales_pendientes(df_b, precio_ref=px_ref_sr_b)
                if cfg_g_b["mostrar_sr"]
                else {"resistencias": [], "soportes": []}
            )
            conteo_sig_b = (
                _contar_senales_ventana(df_b, cfg_g_b["n_velas"])
                if cfg_g_b["mostrar_senales"]
                else {"ema": 0, "roja": 0, "doble": 0}
            )
            info_earn_b = info_earn_auditoria if cfg_g_b["mostrar_earnings"] else {"disponible": False}
            resumen_capas_b = _formatear_resumen_capas_html(
                niveles_sr=niveles_sr_b,
                mostrar_sr=cfg_g_b["mostrar_sr"],
                mostrar_senales=cfg_g_b["mostrar_senales"],
                conteo_sig=conteo_sig_b,
                mostrar_earnings=cfg_g_b["mostrar_earnings"],
                info_earnings=info_earn_b,
                horizonte_dias=horizonte_tm,
            )
            if resumen_capas_b:
                md_html(resumen_capas_b)

            fig_prep = construir_grafico_1d(
                ticker=tk_boleta,
                df_1d=df_b,
                stop_sug=stop_in,
                tp1_2r=tp_in,
                tp2_3r=tp2_calc if es_tp1 else None,
                entry_ref=entry_in,
                n_velas=cfg_g_b["n_velas"],
                sombrear_zonas=cfg_g_b["sombrear_zonas"],
                precio_vivo=px_actual_b if mercado_abierto else None,
                titulo_custom=f"{tk_boleta} ({nombre_emp_b}) · Diario 1D ({cfg_g_b['ventana']}) · Zonas Operativas",
                mostrar_sr=cfg_g_b["mostrar_sr"],
                niveles_sr=niveles_sr_b,
                mostrar_emas=cfg_g_b["mostrar_emas"],
                mostrar_canal=cfg_g_b["mostrar_canal"],
                mostrar_senales=cfg_g_b["mostrar_senales"],
                mostrar_earnings=cfg_g_b["mostrar_earnings"],
                info_earnings=info_earn_b,
                plan_heatmap=plan_hm_b if cfg_g_b["mostrar_sr"] else None,
            )
            st.plotly_chart(fig_prep, use_container_width=True)
        huella_tm = (
            tk_boleta,
            round(entry_in, 2),
            round(stop_in, 2),
            round(tp_in, 2),
            int(horizonte_tm),
            str(modo_tm),
        )
        tm_cache: Dict[Any, Dict[str, Any]] = st.session_state.get("tm_cache", {})

        col_run, col_hint = st.columns([1.55, 2.45])
        with col_run:
            correr_tm = st.button(
                "Auditar Viabilidad Estadística",
                type="primary",
                use_container_width=True,
            )
        with col_hint:
            md_html(
                f"""
                <div style="padding-top: 6px; font-size: 13px; color: #8B949E;">
                    Ratio configurado: <span class="mono" style="color:#26A69A; font-weight:700;">{ratio_preview:.2f}R</span> ·
                    Ref. TP1 (2R): <span class="mono" style="color:#6EE7B7; font-weight:600;">${tp1_calc:,.2f}</span> ·
                    Ref. TP2 (3R): <span class="mono" style="color:#38BDF8;">${tp2_calc:,.2f}</span>
                </div>
                """
            )

        if correr_tm:
            try:
                with st.spinner(
                    f"Auditando viabilidad estadística (Monte Carlo + Backtest 2A) hacia ${tp_in:,.2f} para {tk_boleta}..."
                ):
                    res_tm = ejecutar_time_machine_1d(
                        df_1d=df_b,
                        entry_price=entry_in,
                        stop_price=stop_in,
                        tp_price=tp_in,
                        modo_senial=modo_tm,
                        horizonte_dias=horizonte_tm,
                        n_sims=10000,
                    )
                tm_cache[huella_tm] = res_tm
                st.session_state["tm_cache"] = tm_cache
            except Exception as err_tm:
                st.error(f"Error al auditar viabilidad estadística: {err_tm}")

        tm_actual = tm_cache.get(huella_tm)

        if tm_actual is not None:
            st.divider()
            md_html(
                f"""
                <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; margin-bottom:10px;">
                    <div style="font-size:16px; font-weight:600; color:#E6EDF3;">02 · Proyección Probabilística de Monte Carlo y Backtest (2A · {'TP1 +2R' if es_tp1 else 'TP2 +3R'})</div>
                    {clasificar_veredicto_html(tm_actual['veredicto'])}
                </div>
                """
            )

            render_guia_montecarlo_html(
                n_sims=int(tm_actual["n_sims"]),
                horizonte=int(tm_actual["horizonte_dias"]),
            )

            t1, t2, t3, t4, t5 = st.columns(5)
            t1.metric("Alcanza Objetivo", f"{tm_actual['pct_objetivo']:.1f}%")
            t2.metric("Toca Stop Loss", f"{tm_actual['pct_stop']:.1f}%")
            t3.metric("Sin Resolver", f"{tm_actual['pct_abierto']:.1f}%")
            t4.metric("Esperanza (R)", f"{tm_actual['esperanza_r']:+.3f}R")
            t5.metric("Win Rate Resueltas", f"{tm_actual['win_rate_resueltas_pct']:.1f}%")

            bt = tm_actual["backtest_real"]
            color_bt = "#34D399" if bt["esperanza_r"] > 0 else "#F87171"
            md_html(
                f"""
                <div class="inv-card inv-card-accent" style="padding: 12px 16px; font-size: 13px; color: #B6C0CE;">
                    <b style="color:#E6EDF3;">Evidencia Histórica (2 años · patrón {html.escape(str(modo_tm))}):</b>
                    <span class="mono">{bt['total']}</span> señales detectadas ·
                    <span class="mono" style="color:#34D399;">{bt['objetivo']} TP</span> ·
                    <span class="mono" style="color:#F87171;">{bt['stop']} SL</span> ·
                    <span class="mono">{bt['sin_resolver']}</span> abiertas al día {horizonte_tm} ·
                    Esperanza histórica: <span class="mono" style="color:{color_bt}; font-weight:700;">{bt['esperanza_r']:+.3f}R</span>
                </div>
                """
            )

            fig_tm = construir_grafico_timemachine(
                ticker=tk_boleta,
                tm_res=tm_actual,
                entry_price=entry_in,
                stop_price=stop_in,
                tp_price=tp_in,
                tp2_ref=tp2_calc if es_tp1 else None,
            )
            st.plotly_chart(fig_tm, use_container_width=True)
        else:
            with st.expander("ℹ️ ¿Qué evalúa la Proyección Probabilística de Monte Carlo?", expanded=False):
                render_guia_montecarlo_html(n_sims=10000, horizonte=horizonte_tm)

        st.divider()
        kwargs_riesgo: Dict[str, Any] = {}
        if _RISK_SOPORTA_EARNINGS:
            kwargs_riesgo["earnings_info"] = info_earn_auditoria
            kwargs_riesgo["horizonte_dias"] = horizonte_tm

        eval_riesgo = evaluar_orden_swing(
            ticker=tk_boleta,
            sector=str(fila_b["Sector"]),
            entry_price=entry_in,
            stop_price=stop_in,
            tp_price=tp_in,
            cuenta=cuenta,
            posiciones_abiertas=posiciones_activas,
            ordenes_abiertas=ordenes_abiertas,
            mapa_sectores=mapa_sectores,
            riesgo_pct=riesgo_pct,
            tm_resultado=tm_actual,
            df_1d=df_b,
            mercado_abierto=mercado_abierto,
            max_posiciones=max_posiciones,
            max_por_sector=max_por_sector,
            ratio_minimo=1.95,
            **kwargs_riesgo,
        )
        eval_riesgo = ajustar_auditoria_orden(
            eval_riesgo=eval_riesgo,
            es_orden_limit=es_orden_limit,
            mercado_abierto=mercado_abierto,
            salud_negocio=info_salud_b,
            contexto_gatillo={
                "prioridad": int(fila_b["Prioridad"]),
                "estado_corto": est_boleta_corto,
                "cierre_1d": cierre_1d_b,
                "entry_in": entry_in,
                "pos_entrada": float(plan_hm_b.get("entrada_plan", cierre_1d_b)),
            },
        )

        # Validar negociabilidad en Alpaca si es un activo buscado manualmente fuera del Swingfolio 30
        bloqueo_alpaca_manual = False
        if tk_boleta in activos_manuales and not activos_manuales[tk_boleta].get("tradable", True):
            bloqueo_alpaca_manual = True

        md_html(
            f"""
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; margin-bottom:12px;">
                <div style="font-size:16px; font-weight:600; color:#E6EDF3;">03 · Auditoría de Riesgo y Boleta Bracket GTC</div>
                {badge_html("BLOCK · ACTIVO NO NEGOCIABLE", "block") if bloqueo_alpaca_manual else clasificar_veredicto_html(eval_riesgo['veredicto'])}
            </div>
            """
        )

        col_aud, col_bol = st.columns([1.75, 1.05])
        with col_aud:
            render_tabla_auditoria_html(eval_riesgo["checks"])

        with col_bol:
            bol = eval_riesgo["boleta"]
            tp2_bol_usd = round(bol["qty_entera"] * max(0.0, tp2_calc - bol["entry_price"]), 2)
            render_boleta_bracket_html(
                bol=bol,
                nombre_empresa=nombre_emp_b,
                precio_actual_mkt=px_actual_b,
                es_tp1=es_tp1,
                es_orden_limit=es_orden_limit,
                tp2_calc=tp2_calc,
                tp2_bol_usd=tp2_bol_usd,
            )

            if bloqueo_alpaca_manual:
                st.error(f"`{bol['ticker']}` no figura habilitado para negociación en Alpaca Paper.")
            elif not eval_riesgo["aprobada"]:
                st.error("Envío bloqueado por el portero de riesgo. Resuelve las reglas en BLOCK.")
            else:
                if eval_riesgo["alertas"]:
                    st.warning("Aprobada con alertas preventivas. Revisa las filas marcadas en WARN antes de confirmar.")

                confirmado = st.checkbox(
                    f"Confirmo enviar orden Bracket GTC en cuenta Paper (#{cuenta['id']}) por {bol['qty_entera']} acc. de {bol['ticker']} hacia TP ${bol['tp_price']:,.2f}.",
                    key=f"chk_confirm_{tk_boleta}_{tag_meta}",
                )
                enviar_btn = st.button(
                    "Enviar Orden Bracket GTC a Alpaca Paper",
                    type="primary",
                    disabled=not confirmado,
                    use_container_width=True,
                )

                if enviar_btn and confirmado:
                    try:
                        limit_px = bol["entry_price"] if es_orden_limit else None
                        resp_orden = broker.enviar_orden_bracket_gtc(
                            symbol=bol["ticker"],
                            qty_entera=bol["qty_entera"],
                            stop_price=bol["stop_price"],
                            take_profit_price=bol["tp_price"],
                            limit_entry_price=limit_px,
                        )
                        st.session_state["ultima_orden_enviada_msg"] = (
                            f"Orden Bracket GTC aceptada por Alpaca Paper "
                            f"(ID: `{resp_orden.get('id', 'N/A')}` · Estado: `{resp_orden.get('status', 'N/A')}`)."
                        )
                        st.rerun()
                    except Exception as err_ord:
                        st.error(f"Alpaca rechazó la orden: {err_ord}")

            msg_ok_ord = st.session_state.pop("ultima_orden_enviada_msg", None)
            if msg_ok_ord:
                st.success(msg_ok_ord)
                st.button(
                    "Ir a 03 · Seguimiento en Vivo ➔",
                    key="btn_ir_seguimiento_post_ord",
                    use_container_width=True,
                    on_click=cambiar_estacion,
                    args=("seguimiento",),
                )

# ==============================================================================
# ESTACIÓN 03: MONITOR GRÁFICO DE SEGUIMIENTO EN VIVO Y ÓRDENES ALPACA
# ==============================================================================
elif estacion_activa == "seguimiento":
    col_ref, col_inf = st.columns([1.25, 2.75])
    with col_ref:
        if st.button("Actualizar Estado de Alpaca", type="primary", use_container_width=True):
            obtener_cotizaciones_alpaca_iex.clear()
            st.rerun()
    with col_inf:
        md_html(
            "<div style='padding-top:8px; font-size:13px; color:#8B949E;'>Monitoreo visual en tiempo real de tus posiciones abiertas y órdenes Bracket pendientes en Alpaca Paper.</div>"
        )

    # Rescatar patas de salida OCO en estado 'held' de posiciones abiertas
    # (Alpaca las omite en status=open&nested=true cuando la orden madre BUY ya pasó a 'filled')
    ESTADOS_ORDEN_VIVA = {
        "new",
        "held",
        "accepted",
        "pending_new",
        "partially_filled",
        "accepted_for_bidding",
        "pending_replace",
    }
    simbolos_con_posicion = {
        str(p.get("symbol", "")).upper() for p in posiciones_activas if p.get("symbol")
    }
    ordenes_salidas_oco: List[Dict[str, Any]] = []
    if simbolos_con_posicion:
        try:
            resp_oco = requests.get(
                f"{broker.base_url}/v2/orders",
                headers=broker.headers,
                params={
                    "status": "all",
                    "symbols": ",".join(sorted(simbolos_con_posicion)),
                    "limit": 100,
                    "nested": "false",
                },
                timeout=8,
            )
            if resp_oco.ok:
                for o_raw in resp_oco.json() or []:
                    if not isinstance(o_raw, dict):
                        continue
                    tk_raw = str(o_raw.get("symbol", "")).upper()
                    lado_raw = str(o_raw.get("side", "")).lower()
                    st_raw = str(o_raw.get("status", "")).lower()
                    if (
                        tk_raw in simbolos_con_posicion
                        and lado_raw == "sell"
                        and st_raw in ESTADOS_ORDEN_VIVA
                    ):
                        ordenes_salidas_oco.append(o_raw)
        except Exception:
            ordenes_salidas_oco = []

    ids_abiertas = {str(o.get("id", "")) for o in ordenes_abiertas if o.get("id")}
    ordenes_visibles = list(ordenes_abiertas) + [
        o for o in ordenes_salidas_oco if str(o.get("id", "")) not in ids_abiertas
    ]

    # Mapa de salidas activas (SL y TP) en Alpaca para cruzar con posiciones abiertas
    niveles_por_simbolo: Dict[str, Dict[str, Optional[float]]] = {}
    for o in ordenes_visibles:
        tk_ord = str(o.get("symbol", "")).upper()
        lado_ord = str(o.get("side", "")).lower()
        tipo_ord = str(o.get("type", "")).lower()
        st_ord = str(o.get("status", "")).lower()
        if st_ord and st_ord not in ESTADOS_ORDEN_VIVA:
            continue
        info_tk = niveles_por_simbolo.setdefault(tk_ord, {"sl": None, "tp": None})

        niv_nested = broker.extraer_niveles_bracket(o)
        if niv_nested.get("sl_price"):
            info_tk["sl"] = float(niv_nested["sl_price"])
        if niv_nested.get("tp_price"):
            info_tk["tp"] = float(niv_nested["tp_price"])

        if lado_ord == "sell":
            if tipo_ord in ("stop", "stop_limit") and o.get("stop_price"):
                info_tk["sl"] = float(o["stop_price"])
            elif tipo_ord == "limit" and o.get("limit_price"):
                info_tk["tp"] = float(o["limit_price"])

    # Construir catálogo unificado de operaciones para el Monitor Gráfico de Seguimiento
    operaciones_seguimiento: Dict[str, Dict[str, Any]] = {}

    for p in posiciones_activas:
        tk_p = str(p.get("symbol", "")).upper()
        ent_p = float(p.get("avg_entry_price", 0.0))
        act_p = float(p.get("current_price", ent_p))
        qty_p = float(p.get("qty", 0.0))
        pnl_p = float(p.get("unrealized_pl", 0.0))
        pnl_pct_p = float(p.get("unrealized_plpc", 0.0)) * 100.0
        niv_p = niveles_por_simbolo.get(tk_p, {})
        sl_p = niv_p.get("sl")
        tp_p = niv_p.get("tp")

        etiqueta_p = f"🟢 EN MERCADO · {tk_p} — {obtener_nombre_empresa(tk_p, activos_manuales)} ({int(qty_p) if qty_p % 1 == 0 else qty_p} acc.) · PnL ${pnl_p:+,.2f} ({pnl_pct_p:+.2f}%)"
        operaciones_seguimiento[etiqueta_p] = {
            "modo": "POSICION",
            "ticker": tk_p,
            "qty": qty_p,
            "entrada": ent_p,
            "actual": act_p,
            "sl": sl_p,
            "tp": tp_p,
            "pnl_usd": pnl_p,
            "pnl_pct": pnl_pct_p,
            "dias_cola": 0,
            "status": "FILLED / ACTIVA",
        }

    simbolos_con_posicion = {str(p.get("symbol", "")).upper() for p in posiciones_activas}
    ahora_utc = datetime.now(timezone.utc)

    for o in ordenes_abiertas:
        tk_o = str(o.get("symbol", "")).upper()
        lado_o = str(o.get("side", "")).lower()
        if lado_o != "buy" or tk_o in simbolos_con_posicion:
            continue

        niv_o = broker.extraer_niveles_bracket(o)
        lim_o = float(o["limit_price"]) if o.get("limit_price") else None
        sl_o = niv_o.get("sl_price")
        tp_o = niv_o.get("tp_price")
        qty_o = float(o.get("qty") or 0.0)

        dias_cola = 0
        sub_at = o.get("submitted_at")
        if sub_at:
            try:
                dt_sub = datetime.fromisoformat(str(sub_at).replace("Z", "+00:00"))
                dias_cola = max(0, int((ahora_utc - dt_sub).total_seconds() // 86400))
            except Exception:
                dias_cola = 0

        df_ref_o = datos_1d.get(tk_o)
        if df_ref_o is None or df_ref_o.empty:
            df_ref_o = cargar_ticker_individual_1d(tk_o)
        cierre_ref_o = float(df_ref_o["Close"].iloc[-1]) if df_ref_o is not None and not df_ref_o.empty else (lim_o or 0.0)
        snap_o = cotizaciones_vivo.get(tk_o)
        px_ref_o = float(snap_o["precio"]) if (mercado_abierto and snap_o and snap_o.get("precio")) else cierre_ref_o
        ent_ref_o = lim_o if lim_o else px_ref_o

        etiqueta_o = f"⏳ EN COLA ({o.get('status', 'new')}) · {tk_o} — {obtener_nombre_empresa(tk_o, activos_manuales)} ({int(qty_o) if qty_o % 1 == 0 else qty_o} acc. @ ${ent_ref_o:,.2f})"
        operaciones_seguimiento[etiqueta_o] = {
            "modo": "ORDEN_COLA",
            "ticker": tk_o,
            "qty": qty_o,
            "entrada": ent_ref_o,
            "actual": px_ref_o,
            "sl": sl_o,
            "tp": tp_o,
            "pnl_usd": 0.0,
            "pnl_pct": 0.0,
            "dias_cola": dias_cola,
            "status": str(o.get("status", "PENDING")).upper(),
        }

    st.markdown("#### 📡 Cabina Gráfica de Seguimiento")
    if operaciones_seguimiento:
        op_label = st.selectbox(
            "📡 Cabina Gráfica de Seguimiento — Operación activa o en cola:",
            options=list(operaciones_seguimiento.keys()),
            key="sel_monitor_vivo",
        )
        op_sel = operaciones_seguimiento[op_label]
        tk_mon = op_sel["ticker"]
        nom_mon = obtener_nombre_empresa(tk_mon, activos_manuales)
        df_mon = datos_1d.get(tk_mon)
        if df_mon is None or df_mon.empty:
            df_mon = cargar_ticker_individual_1d(tk_mon)

        ent_mon = float(op_sel["entrada"])
        act_mon = float(op_sel["actual"])
        sl_mon = float(op_sel["sl"]) if op_sel["sl"] else round(ent_mon * 0.97, 2)
        tp_mon = float(op_sel["tp"]) if op_sel["tp"] else round(ent_mon + 2.0 * max(0.01, ent_mon - sl_mon), 2)
        riesgo_u_mon = max(0.01, ent_mon - sl_mon)
        tp2_ref_mon = round(ent_mon + 3.0 * riesgo_u_mon, 2)

        es_pos = op_sel["modo"] == "POSICION"
        mult_r_vivo = (act_mon - ent_mon) / riesgo_u_mon if es_pos else 0.0
        falta_tp_usd = max(0.0, (tp_mon - act_mon) * op_sel["qty"])
        colchon_sl_pct = ((act_mon - sl_mon) / act_mon) * 100.0 if act_mon > 0 else 0.0

        render_banda_seguimiento_compacta_html(
            ticker=tk_mon,
            nombre_empresa=nom_mon,
            sector=mapa_sectores.get(tk_mon, "Acción EE. UU."),
            es_posicion=es_pos,
            dias_cola=int(op_sel["dias_cola"]),
            qty=float(op_sel["qty"]),
            entrada=ent_mon,
            precio_actual=act_mon,
            stop_loss=op_sel["sl"],
            take_profit=op_sel["tp"],
            colchon_sl_pct=colchon_sl_pct,
            pnl_usd=float(op_sel["pnl_usd"]),
            mult_r_vivo=mult_r_vivo,
            falta_tp_usd=falta_tp_usd,
        )

        if op_sel["modo"] == "ORDEN_COLA" and op_sel["dias_cola"] >= 3:
            st.warning(
                f"⏰ Esta orden Limit lleva **{op_sel['dias_cola']} días** esperando ejecución. "
                f"Verifica que la estructura técnica en 1D siga vigente antes de mantenerla activa."
            )

        if df_mon is not None and not df_mon.empty:
            cfg_g_mon = render_controles_grafico_1d(prefijo="seguimiento", ventana_default="3M", compacto=False)
            niveles_sr_mon = (
                calcular_niveles_horizontales_pendientes(df_mon, precio_ref=act_mon)
                if cfg_g_mon["mostrar_sr"]
                else {"resistencias": [], "soportes": []}
            )
            conteo_sig_mon = (
                _contar_senales_ventana(df_mon, cfg_g_mon["n_velas"])
                if cfg_g_mon["mostrar_senales"]
                else {"ema": 0, "roja": 0, "doble": 0}
            )
            info_earn_mon = (
                obtener_proximo_earnings(tk_mon)
                if cfg_g_mon["mostrar_earnings"]
                else {"disponible": False}
            )
            resumen_capas_mon = _formatear_resumen_capas_html(
                niveles_sr=niveles_sr_mon,
                mostrar_sr=cfg_g_mon["mostrar_sr"],
                mostrar_senales=cfg_g_mon["mostrar_senales"],
                conteo_sig=conteo_sig_mon,
                mostrar_earnings=cfg_g_mon["mostrar_earnings"],
                info_earnings=info_earn_mon,
            )
            if resumen_capas_mon:
                md_html(resumen_capas_mon)

            fig_mon = construir_grafico_1d(
                ticker=tk_mon,
                df_1d=df_mon,
                stop_sug=sl_mon,
                tp1_2r=tp_mon,
                tp2_3r=tp2_ref_mon,
                entry_ref=ent_mon,
                n_velas=cfg_g_mon["n_velas"],
                sombrear_zonas=cfg_g_mon["sombrear_zonas"],
                precio_vivo=act_mon,
                titulo_custom=f"{tk_mon} ({nom_mon}) · Seguimiento en Vivo ({cfg_g_mon['ventana']} · {'En Mercado' if es_pos else 'Orden en Cola'})",
                mostrar_sr=cfg_g_mon["mostrar_sr"],
                niveles_sr=niveles_sr_mon,
                mostrar_emas=cfg_g_mon["mostrar_emas"],
                mostrar_canal=cfg_g_mon["mostrar_canal"],
                mostrar_senales=cfg_g_mon["mostrar_senales"],
                mostrar_earnings=cfg_g_mon["mostrar_earnings"],
                info_earnings=info_earn_mon,
            )
            st.plotly_chart(fig_mon, use_container_width=True)
        else:
            st.info(f"No se pudieron descargar velas históricas 1D para graficar `{tk_mon}`.")
    else:
        st.info(
            "No tienes posiciones abiertas ni órdenes pendientes en Alpaca en este momento. "
            "En cuanto envíes una orden Bracket desde **`02 · Análisis y Ejecución`**, aquí aparecerá automáticamente su gráfico 1D de seguimiento en vivo y su barra de progreso hacia TP1. "
            "(Para revisar gráficamente tus operaciones ya finalizadas como KO o AAPL, abre **`04 · Bitácora y Replay`**)."
        )
    st.divider()
    st.markdown("##### Posiciones Activas en Alpaca")
    if posiciones_activas:
        filas_pos: List[Dict[str, Any]] = []
        for p in posiciones_activas:
            tk_sym = str(p.get("symbol", "")).upper()
            niv_sym = niveles_por_simbolo.get(tk_sym, {})
            filas_pos.append(
                {
                    "Ticker": tk_sym,
                    "Empresa": obtener_nombre_empresa(tk_sym, activos_manuales),
                    "Sector": mapa_sectores.get(tk_sym, "Otro"),
                    "Cant.": float(p.get("qty", 0)),
                    "Entrada Prom. ($)": float(p.get("avg_entry_price", 0)),
                    "Precio Actual ($)": float(p.get("current_price", 0)),
                    "Stop Loss ($)": niv_sym.get("sl"),
                    "Take Profit ($)": niv_sym.get("tp"),
                    "Valor Mercado ($)": float(p.get("market_value", 0)),
                    "PnL Abierto ($)": float(p.get("unrealized_pl", 0)),
                    "PnL (%)": float(p.get("unrealized_plpc", 0)) * 100.0,
                }
            )
        df_pos = pd.DataFrame(filas_pos)
        st.dataframe(
            df_pos,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Entrada Prom. ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Precio Actual ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Stop Loss ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Take Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Valor Mercado ($)": st.column_config.NumberColumn(format="$%.2f"),
                "PnL Abierto ($)": st.column_config.NumberColumn(format="$%+.2f"),
                "PnL (%)": st.column_config.NumberColumn(format="%+.2f%%"),
            },
        )

        with st.expander("Cerrar una posición abierta (cancela automáticamente su SL/TP)"):
            simbolos_pos = [str(p.get("symbol")) for p in posiciones_activas]
            tk_cerrar = st.selectbox("Selecciona el ticker a cerrar a mercado", options=simbolos_pos, key="sel_cerrar_pos")
            conf_cerrar = st.checkbox(
                f"Confirmo cerrar la posición completa de {tk_cerrar} y cancelar sus órdenes asociadas.",
                key="chk_cerrar_pos",
            )
            if st.button("Confirmar Cierre a Mercado", disabled=not conf_cerrar, key="btn_cerrar_pos"):
                try:
                    broker.cerrar_posicion(tk_cerrar)
                    st.success(f"Solicitud de cierre enviada para {tk_cerrar}.")
                    st.rerun()
                except Exception as err_c:
                    st.error(f"No fue posible cerrar {tk_cerrar}: {err_c}")
    else:
        st.caption("Sin posiciones abiertas actualmente.")

    st.divider()
    st.markdown("##### Órdenes Bracket y Pendientes en Cola")
    if ordenes_visibles:
        filas_ord: List[Dict[str, Any]] = []
        opciones_cancelar: Dict[str, str] = {}

        for o in ordenes_visibles:
            niveles = broker.extraer_niveles_bracket(o)
            lado_o_up = str(o.get("side", "")).upper()
            tipo_o_up = str(o.get("type", "")).upper()
            lim_raw = float(o["limit_price"]) if o.get("limit_price") else None
            stop_raw = float(o["stop_price"]) if o.get("stop_price") else None

            if lado_o_up == "SELL":
                ent_col = None
                sl_p = stop_raw if tipo_o_up in ("STOP", "STOP_LIMIT") else niveles.get("sl_price")
                tp_p = lim_raw if tipo_o_up == "LIMIT" else niveles.get("tp_price")
            else:
                ent_col = lim_raw
                sl_p = niveles["sl_price"] if niveles.get("sl_price") is not None else stop_raw
                tp_p = niveles.get("tp_price")

            oid = str(o.get("id", ""))
            tk_o = str(o.get("symbol", "")).upper()
            snap_ord = cotizaciones_vivo.get(tk_o)
            px_ord_act = float(snap_ord["precio"]) if (snap_ord and snap_ord.get("precio")) else None

            filas_ord.append(
                {
                    "Ticker": tk_o,
                    "Empresa": obtener_nombre_empresa(tk_o, activos_manuales),
                    "Lado": lado_o_up,
                    "Tipo": tipo_o_up,
                    "Cant.": o.get("qty"),
                    "Precio Actual ($)": px_ord_act,
                    "Entrada ($)": ent_col,
                    "Stop Loss ($)": sl_p,
                    "Take Profit ($)": tp_p,
                    "Clase": o.get("order_class") or "simple",
                    "Vigencia": str(o.get("time_in_force", "")).upper(),
                    "Estado": str(o.get("status", "")).upper(),
                }
            )
            tag_prot = " [SALIDA PROTECCIÓN]" if (lado_o_up == "SELL" and tk_o in simbolos_con_posicion) else ""
            etiqueta = f"{tk_o} · {lado_o_up} {tipo_o_up} {o.get('qty')} ({o.get('status')}){tag_prot} · ID {oid[:8]}"
            opciones_cancelar[etiqueta] = oid

        df_ord = pd.DataFrame(filas_ord)
        st.dataframe(
            df_ord,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Precio Actual ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Entrada ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Stop Loss ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Take Profit ($)": st.column_config.NumberColumn(format="$%.2f"),
            },
        )

        with st.expander("Cancelar una orden pendiente"):
            ord_sel_label = st.selectbox(
                "Selecciona la orden pendiente a cancelar",
                options=list(opciones_cancelar.keys()),
                key="sel_cancelar_ord",
            )
            conf_canc = st.checkbox(
                f"Confirmo cancelar la orden seleccionada ({ord_sel_label}).",
                key="chk_cancelar_ord",
            )
            if st.button("Cancelar Orden en Alpaca", disabled=not conf_canc, key="btn_cancelar_ord"):
                try:
                    broker.cancelar_orden(opciones_cancelar[ord_sel_label])
                    st.success("Orden cancelada correctamente en Alpaca Paper.")
                    st.rerun()
                except Exception as err_del:
                    st.error(f"No fue posible cancelar la orden: {err_del}")
    else:
        st.caption("Sin órdenes pendientes en cola.")

# ==============================================================================
# ESTACIÓN 04: BITÁCORA DE TRADES, CURVA DE CAPITAL Y REPLAY GRÁFICO
# ==============================================================================
elif estacion_activa == "bitacora":
    col_b1, col_b2 = st.columns([1.3, 2.7])
    with col_b1:
        periodo_eq = st.selectbox(
            "Ventana Curva de Capital",
            options=["1M", "3M", "6M", "1A"],
            index=0,
            key="sel_periodo_eq",
        )
    with col_b2:
        md_html(
            "<div style='padding-top:26px; font-size:13px; color:#8B949E;'>Sincronizado con el historial real de ejecuciones y portafolio de tu cuenta Paper.</div>"
        )

    try:
        hist_eq = broker.obtener_historial_equity(period=periodo_eq, timeframe="1D")
        df_eq = procesar_curva_equity(hist_eq)
    except Exception as err_eq:
        df_eq = pd.DataFrame()
        st.warning(f"No se pudo cargar el historial de capital en este momento: {err_eq}")

    if not df_eq.empty and len(df_eq) >= 2:
        max_dd = float(df_eq["Drawdown (%)"].min())
        eq_ini = float(df_eq["Equity ($)"].iloc[0])
        eq_fin = float(df_eq["Equity ($)"].iloc[-1])
        ret_tot_pct = ((eq_fin - eq_ini) / eq_ini) * 100.0 if eq_ini > 0 else 0.0

        e1, e2, e3 = st.columns(3)
        e1.metric("Capital Inicial (ventana)", f"${eq_ini:,.2f}")
        e2.metric("Retorno Acumulado", f"{ret_tot_pct:+.2f}%", delta=f"${eq_fin - eq_ini:+,.2f}")
        e3.metric("Caída Máx. (Drawdown)", f"{max_dd:.2f}%")

        st.plotly_chart(construir_grafico_equity(df_eq), use_container_width=True)
    else:
        st.info("La curva de capital diaria aparecerá automáticamente en cuanto la cuenta acumule al menos 2 sesiones con historial.")

    st.divider()
    st.markdown("##### Diario de Operaciones Cerradas (FIFO)")
    try:
        ordenes_cerradas = broker.obtener_ordenes_cerradas(limit=100)
        df_trades = construir_bitacora_trades(ordenes_cerradas, mapa_sectores=mapa_sectores)
        kpis = calcular_metricas_bitacora(df_trades)
    except Exception as err_bt:
        df_trades = pd.DataFrame()
        kpis = calcular_metricas_bitacora(df_trades)
        st.warning(f"No se pudo leer el historial de órdenes cerradas: {err_bt}")

    if df_trades.empty:
        st.info(
            "Sin operaciones cerradas aún. Cuando una orden Bracket complete su ciclo "
            "(por Take Profit, Stop Loss o cierre manual), aparecerá registrada aquí "
            "con su Win Rate, Profit Factor y exportación a CSV."
        )
    else:
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Operaciones Cerradas", f"{kpis['total_trades']}")
        k2.metric("Win Rate", f"{kpis['win_rate_pct']:.1f}%")
        k3.metric("Profit Factor", f"{kpis['profit_factor']:.2f}")
        k4.metric("PnL Neto Realizado", f"${kpis['pnl_neto_usd']:+,.2f}")
        k5.metric("Expectativa / Trade", f"${kpis['expectativa_usd']:+,.2f}")

        st.caption(
            f"Ganadoras: {kpis['ganadoras']} (prom. +${kpis['ganancia_prom_usd']:,.2f}) · "
            f"Perdedoras: {kpis['perdedoras']} (prom. ${kpis['perdida_prom_usd']:,.2f}) · "
            f"Duración promedio: {kpis['dias_prom']:.1f} días."
        )

        def _color_pnl_trade(val: Any) -> str:
            try:
                v = float(val)
            except Exception:
                return ""
            if v > 0:
                return "color: #34D399; font-weight: 700;"
            if v < 0:
                return "color: #F87171; font-weight: 700;"
            return ""

        styler_trades = df_trades.style
        for col_p in ["PnL ($)", "Retorno (%)"]:
            if col_p in df_trades.columns:
                styler_trades = _aplicar_estilo_celda(styler_trades, _color_pnl_trade, [col_p])

        st.dataframe(
            styler_trades,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Entrada ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Salida ($)": st.column_config.NumberColumn(format="$%.2f"),
                "PnL ($)": st.column_config.NumberColumn(format="$%+.2f"),
                "Retorno (%)": st.column_config.NumberColumn(format="%+.2f%%"),
            },
        )

        csv_bytes = df_trades.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Descargar Bitácora (CSV)",
            data=csv_bytes,
            file_name="inversync_bitacora_swing.csv",
            mime="text/csv",
        )

        st.divider()
        st.markdown("##### 🔎 Replay Gráfico de Operaciones Cerradas (Auditoría Post-Mortem)")
        opciones_rep = [
            f"#{i + 1} · {row['Ticker']} ({obtener_nombre_empresa(str(row['Ticker']), activos_manuales)}) | {row['Fecha Entrada']} ➔ {row['Fecha Salida']} | PnL ${float(row['PnL ($)']):+,.2f} ({float(row['Retorno (%)']):+.2f}%)"
            for i, row in df_trades.iterrows()
        ]
        sel_rep = st.selectbox("Selecciona una operación cerrada para auditar en gráfico 1D:", options=opciones_rep, key="sel_replay_trade")
        idx_rep = opciones_rep.index(sel_rep)
        tr_sel = df_trades.iloc[idx_rep]
        tk_rep = str(tr_sel["Ticker"]).upper()
        df_rep = datos_1d.get(tk_rep)
        if df_rep is None or df_rep.empty:
            df_rep = cargar_ticker_individual_1d(tk_rep)
        if df_rep is not None and not df_rep.empty:
            fig_rep = construir_grafico_replay_cerrada(
                ticker=tk_rep,
                df_1d=df_rep,
                fecha_entrada=str(tr_sel["Fecha Entrada"]),
                fecha_salida=str(tr_sel["Fecha Salida"]),
                precio_entrada=float(tr_sel["Entrada ($)"]),
                precio_salida=float(tr_sel["Salida ($)"]),
            )
            st.plotly_chart(fig_rep, use_container_width=True)

# ==============================================================================
# ESTACIÓN 05: METODOLOGÍA Y DICCIONARIO TÉCNICO DE LA TABLA
# ==============================================================================
else:
    render_estacion_metodologia_pro(
        equity=float(cuenta["equity"]),
        riesgo_pct=float(riesgo_pct),
        riesgo_usd=float(riesgo_usd),
    )
