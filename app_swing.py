import hmac
import html
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from engine.alpaca_broker import AlpacaPaperBroker
from engine.journal import (
    calcular_metricas_bitacora,
    construir_bitacora_trades,
    procesar_curva_equity,
)
from engine.risk_budget import evaluar_orden_swing
from engine.signals_1d import calcular_indicadores_1d, escanear_swingfolio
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
    render_barra_rr,
    render_cabecera_ejecutiva,
    render_pestana_metodologia,
)

st.set_page_config(
    page_title="InverSync | Swing Engine",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)
aplicar_tema_institucional()


def limpiar_texto_institucional(texto: Any) -> str:
    """Elimina emojis decorativos para mantener etiquetas tipográficas limpias."""
    raw = str(texto or "").strip()
    limpio = re.sub(
        r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u20E3]+",
        "",
        raw,
    )
    return re.sub(r"\s+", " ", limpio).strip()


def formatear_estado_institucional(estado_raw: str, prioridad: int) -> str:
    """Traduce el estado interno del motor al estándar institucional."""
    txt = str(estado_raw or "").upper()
    if prioridad <= 3 or "GATILLO" in txt:
        if "DOBLE" in txt or ("EMA" in txt and "CICLO" in txt):
            return "SEÑAL ACTIVA · CONFLUENCIA"
        if "EMA" in txt:
            return "SEÑAL ACTIVA · TENDENCIA EMA"
        if "CICLO" in txt or "ROJA" in txt:
            return "SEÑAL ACTIVA · REVERSIÓN"
        return "SEÑAL ACTIVA"
    if prioridad == 4 or "PREPARAC" in txt:
        return "EN VIGILANCIA"
    if prioridad == 5 or "VERDE" in txt:
        return "ZONA VERDE (EXTENDIDA)"
    return "NEUTRO"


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


def render_tabla_auditoria_html(checks: List[Dict[str, Any]]) -> None:
    """Renderiza la auditoría de riesgo en formato institucional con píldoras."""
    filas_html = []
    for chk in checks:
        regla = html.escape(limpiar_texto_institucional(chk.get("Regla", "")))
        detalle = html.escape(limpiar_texto_institucional(chk.get("Detalle", "")))
        etiqueta, variante = clasificar_estado_check(str(chk.get("Estado", "")))
        bg_row = (
            "background: rgba(239, 68, 68, 0.06);"
            if variante == "block"
            else "background: rgba(245, 158, 11, 0.04);"
            if variante == "warn"
            else ""
        )
        filas_html.append(
            f"""
            <tr style="{bg_row} border-bottom: 1px solid #232836;">
                <td style="padding: 10px 12px; font-weight: 600; color: #E6EDF3; width: 25%;">{regla}</td>
                <td style="padding: 10px 10px; width: 14%;">{badge_html(etiqueta, variante)}</td>
                <td style="padding: 10px 12px; color: #B6C0CE; font-size: 13px;">{detalle}</td>
            </tr>
            """
        )

    tabla = f"""
    <div style="background:#131823; border:1px solid #2A2E39; border-radius:10px; overflow:hidden;">
        <table style="width:100%; border-collapse:collapse; font-size:13px;">
            <thead>
                <tr style="background:#1A202E; border-bottom:1px solid #2A2E39; text-align:left;">
                    <th style="padding:10px 12px; color:#8B949E; font-size:11px; text-transform:uppercase; letter-spacing:0.06em;">Regla de Control</th>
                    <th style="padding:10px 10px; color:#8B949E; font-size:11px; text-transform:uppercase; letter-spacing:0.06em;">Estado</th>
                    <th style="padding:10px 12px; color:#8B949E; font-size:11px; text-transform:uppercase; letter-spacing:0.06em;">Diagnóstico</th>
                </tr>
            </thead>
            <tbody>
                {"".join(filas_html)}
            </tbody>
        </table>
    </div>
    """
    st.markdown(tabla, unsafe_allow_html=True)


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
        st.markdown(
            """
            <div class="inv-card" style="margin-top: 3rem; text-align: center; padding: 28px 24px 18px 24px;">
                <div class="inv-logo-mark" style="margin: 0 auto 12px auto;">⚡</div>
                <div class="inv-title" style="font-size: 24px;">Inver<span>Sync</span> · Swing Engine</div>
                <div class="inv-subtitle" style="margin-top: 6px;">Acceso Privado · Entorno Alpaca Paper Trading</div>
            </div>
            """,
            unsafe_allow_html=True,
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
    """Descarga y almacena en caché por 15 minutos las velas 1D del Swingfolio."""
    return descargar_velas_1d(list(tickers), periodo="2y")


def construir_grafico_1d(
    ticker: str,
    df_1d: pd.DataFrame,
    stop_sug: float,
    tp_3r: float,
    entry_ref: Optional[float] = None,
) -> go.Figure:
    """Genera el gráfico diario (últimas 120 velas) con EMA 8/21/50, Canal Z-Score y niveles 1:3."""
    df_ind = calcular_indicadores_1d(df_1d).tail(120)

    fig = go.Figure()

    fig.add_trace(
        go.Candlestick(
            x=df_ind.index,
            open=df_ind["Open"],
            high=df_ind["High"],
            low=df_ind["Low"],
            close=df_ind["Close"],
            name="Precio 1D",
            increasing_line_color="#26A69A",
            decreasing_line_color="#EF5350",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_8"],
            mode="lines",
            name="EMA 8",
            line=dict(color="#38BDF8", width=1.4),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_21"],
            mode="lines",
            name="EMA 21",
            line=dict(color="#FBBF24", width=1.6),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_50"],
            mode="lines",
            name="EMA 50",
            line=dict(color="#A78BFA", width=1.8),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["REG_ZONA_VERDE"],
            mode="lines",
            name="Banda Superior (+1.5σ)",
            line=dict(color="#34D399", width=1.1, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["REG_ZONA_ROJA"],
            mode="lines",
            name="Banda Inferior (-1.5σ)",
            line=dict(color="#F87171", width=1.1, dash="dot"),
        )
    )

    if entry_ref is not None and entry_ref > 0:
        fig.add_hline(
            y=entry_ref,
            line_dash="dot",
            line_color="#60A5FA",
            annotation_text=f"Entrada ${entry_ref:,.2f}",
            annotation_position="top left",
            annotation_font_color="#93C5FD",
        )

    fig.add_hline(
        y=stop_sug,
        line_dash="dash",
        line_color="#EF4444",
        annotation_text=f"Stop Loss ${stop_sug:,.2f}",
        annotation_position="bottom right",
        annotation_font_color="#FCA5A5",
    )
    fig.add_hline(
        y=tp_3r,
        line_dash="dash",
        line_color="#10B981",
        annotation_text=f"Objetivo 1:3 ${tp_3r:,.2f}",
        annotation_position="top right",
        annotation_font_color="#6EE7B7",
    )

    aplicar_layout_plotly_oscuro(
        fig,
        altura=520,
        titulo=f"{ticker} · Gráfico Diario 1D · EMA 8/21/50 y Canal Estadístico",
    )
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_yaxes(title_text="Precio (USD)")
    fig.update_layout(
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="center", x=0.5),
        margin=dict(l=48, r=20, t=48, b=66),
    )
    return fig


def construir_grafico_timemachine(
    ticker: str,
    tm_res: Dict[str, Any],
    entry_price: float,
    stop_price: float,
    tp_price: float,
) -> go.Figure:
    """Grafica el abanico de percentiles (P10, P50, P90) de las simulaciones Monte Carlo."""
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
        annotation_text=f"TP ${tp_price:,.2f}",
        annotation_position="top right",
        annotation_font_color="#6EE7B7",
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
        titulo=f"{ticker} · Proyección Monte Carlo ({tm_res['n_sims']:,} rutas · {tm_res['horizonte_dias']} sesiones)",
    )
    fig.update_xaxes(title_text="Sesiones Hábiles desde Entrada")
    fig.update_yaxes(title_text="Precio Simulado (USD)")
    fig.update_layout(
        legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5),
        margin=dict(l=48, r=20, t=48, b=72),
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
    st.markdown(
        """
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:12px;">
            <div class="inv-logo-mark" style="width:30px; height:30px; font-size:15px;">⚡</div>
            <div>
                <div style="font-weight:700; font-size:15px; color:#E6EDF3;">Inver<span style="color:#26A69A;">Sync</span></div>
                <div style="font-size:11px; color:#8B949E;">Control de Riesgo</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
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

# Precargar el escaneo del Swingfolio 30 si aún no existe en sesión
tickers_base = tuple(obtener_tickers_base())
mapa_sectores = obtener_mapa_sectores()

if "df_radar" not in st.session_state:
    with st.spinner("Sincronizando 2 años de velas diarias (1D) del Swingfolio 30..."):
        datos_init, fallidos_init = cargar_datos_swingfolio(tickers_base)
        st.session_state["datos_1d"] = datos_init
        st.session_state["df_radar"] = escanear_swingfolio(datos_init, mapa_sectores)
        st.session_state["fallidos_1d"] = fallidos_init

df_radar: pd.DataFrame = st.session_state.get("df_radar", pd.DataFrame())
datos_1d: Dict[str, pd.DataFrame] = st.session_state.get("datos_1d", {})
fallidos: List[str] = st.session_state.get("fallidos_1d", [])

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
st.markdown(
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
            <div class="inv-kpi-sub">{riesgo_pct:.2f}% del capital por operación</div>
        </div>
        <div class="inv-kpi-card">
            <div class="inv-kpi-title">Exposición Actual</div>
            <div class="inv-kpi-value">{len(posiciones_activas)} pos · {len(ordenes_abiertas)} órd</div>
            <div class="inv-kpi-sub">Tope sectorial: máx. {max_por_sector} activos</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

tab_radar, tab_boleta, tab_cuenta, tab_bitacora, tab_metodologia = st.tabs(
    [
        "◈ Radar Swingfolio 30",
        "◷ Time Machine y Boleta",
        "▣ Cuenta Paper y Órdenes",
        "▤ Bitácora y Rendimiento",
        "◎ Metodología",
    ]
)

# ==============================================================================
# PESTAÑA 1: RADAR SWINGFOLIO 30 (1D)
# ==============================================================================
with tab_radar:
    col_btn1, col_btn2, col_flt = st.columns([1.4, 1.0, 1.6])
    with col_btn1:
        ejecutar_scan = st.button(
            "Actualizar Escáner 1D",
            type="primary",
            use_container_width=True,
        )
    with col_btn2:
        forzar_refresco = st.button("Limpiar Caché", use_container_width=True)
    with col_flt:
        filtro_vista = st.selectbox(
            "Filtro del Radar",
            options=[
                "Universo completo (30 activos)",
                "Señales Activas y En Vigilancia",
                "Solo Señales Activas",
                "Solo Zona Verde (Extendida)",
            ],
            label_visibility="collapsed",
        )

    if forzar_refresco:
        cargar_datos_swingfolio.clear()
        st.session_state.pop("datos_1d", None)
        st.session_state.pop("df_radar", None)
        st.session_state.pop("fallidos_1d", None)
        st.session_state.pop("tm_cache", None)
        st.rerun()

    if ejecutar_scan:
        with st.spinner("Actualizando velas diarias (1D) y evaluando el Swingfolio 30..."):
            datos_1d, fallidos = cargar_datos_swingfolio(tickers_base)
            df_radar = escanear_swingfolio(datos_1d, mapa_sectores)
            st.session_state["datos_1d"] = datos_1d
            st.session_state["df_radar"] = df_radar
            st.session_state["fallidos_1d"] = fallidos
            st.rerun()

    if df_radar.empty:
        st.warning("No se pudieron obtener velas diarias en este momento. Intenta actualizar en unos segundos.")
    else:
        if fallidos:
            st.caption(f"Sin datos completos para: {', '.join(fallidos)}")

        n_senales = int((df_radar["Prioridad"] <= 3).sum())
        n_vig = int((df_radar["Prioridad"] == 4).sum())
        n_verde = int((df_radar["Prioridad"] == 5).sum())
        fecha_ultima = str(df_radar["Fecha Vela"].iloc[0])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Señales Activas", f"{n_senales}")
        m2.metric("En Vigilancia", f"{n_vig}")
        m3.metric("Zona Verde (Extendida)", f"{n_verde}")
        m4.metric("Último Cierre 1D", fecha_ultima)

        # Spotlight para activos con SEÑAL ACTIVA
        df_senales_top = df_radar[df_radar["Prioridad"] <= 3]
        if not df_senales_top.empty:
            st.markdown("##### Oportunidades Prioritarias del Cierre")
            n_cols_spot = min(len(df_senales_top), 3)
            cols_spot = st.columns(n_cols_spot)
            for idx_s, (_, row_s) in enumerate(df_senales_top.head(6).iterrows()):
                tk_s = str(row_s["Ticker"])
                var_s = float(row_s["Var 1D (%)"])
                color_var = "#34D399" if var_s >= 0 else "#F87171"
                est_inst = formatear_estado_institucional(str(row_s["Estado"]), int(row_s["Prioridad"]))
                with cols_spot[idx_s % n_cols_spot]:
                    st.markdown(
                        f"""
                        <div class="inv-spotlight">
                            <div class="inv-spot-top">
                                <span class="inv-spot-ticker">{tk_s}</span>
                                <span class="inv-spot-price">${float(row_s['Cierre ($)']):,.2f} <span style="color:{color_var}; font-size:12px;">({var_s:+.2f}%)</span></span>
                            </div>
                            <div style="margin-bottom:8px;">{badge_html(est_inst, "pass")}</div>
                            <div class="inv-spot-meta">
                                Sector: <b style="color:#E6EDF3;">{html.escape(str(row_s['Sector']))}</b><br>
                                Stop: <span class="mono" style="color:#FCA5A5;">${float(row_s['Stop Sugerido ($)']):,.2f}</span> ·
                                TP 1:3: <span class="mono" style="color:#6EE7B7;">${float(row_s['Objetivo 1:3 ($)']):,.2f}</span><br>
                                RSI 14: <span class="mono">{float(row_s['RSI 14']):.1f}</span> · Z-Score: <span class="mono">{float(row_s['Z-Score']):+.2f}</span>
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if st.button(f"Auditar {tk_s} en Time Machine", key=f"spot_btn_{tk_s}", use_container_width=True):
                        st.session_state["ticker_activo"] = tk_s
                        st.toast(f"{tk_s} cargado. Abre la pestaña 'Time Machine y Boleta' para simular.")

        if filtro_vista == "Señales Activas y En Vigilancia":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 4].copy()
        elif filtro_vista == "Solo Señales Activas":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 3].copy()
        elif filtro_vista == "Solo Zona Verde (Extendida)":
            df_mostrar = df_radar[df_radar["Prioridad"] == 5].copy()
        else:
            df_mostrar = df_radar.copy()

        df_mostrar["Estado Institucional"] = [
            formatear_estado_institucional(est, pri)
            for est, pri in zip(df_mostrar["Estado"], df_mostrar["Prioridad"])
        ]
        df_mostrar["Modo A (EMAs)"] = df_mostrar["Modo A (EMAs)"].apply(limpiar_texto_institucional)
        df_mostrar["Modo B (Regresión)"] = df_mostrar["Modo B (Regresión)"].apply(limpiar_texto_institucional)

        cols_tabla = [
            "Ticker",
            "Sector",
            "Estado Institucional",
            "Cierre ($)",
            "Var 1D (%)",
            "Modo A (EMAs)",
            "Modo B (Regresión)",
            "RSI 14",
            "Z-Score",
            "Stop Sugerido ($)",
            "Dist. Stop (%)",
            "Objetivo 1:3 ($)",
        ]

        st.markdown("##### Panel General · Swingfolio 30")
        st.dataframe(
            df_mostrar[cols_tabla],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Estado Institucional": st.column_config.TextColumn("Estado", width="medium"),
                "Cierre ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Var 1D (%)": st.column_config.NumberColumn(format="%.2f%%"),
                "RSI 14": st.column_config.NumberColumn(format="%.1f"),
                "Z-Score": st.column_config.NumberColumn(format="%.2f"),
                "Stop Sugerido ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Dist. Stop (%)": st.column_config.NumberColumn(format="%.2f%%"),
                "Objetivo 1:3 ($)": st.column_config.NumberColumn(format="$%.2f"),
            },
        )

        st.divider()
        st.markdown("#### Inspector Técnico 1D")

        opciones_tk = df_radar["Ticker"].tolist()
        if "ticker_activo" not in st.session_state or st.session_state["ticker_activo"] not in opciones_tk:
            st.session_state["ticker_activo"] = opciones_tk[0]

        tk_sel = st.selectbox(
            "Activo en inspección (sincronizado con Time Machine y Boleta)",
            options=opciones_tk,
            index=opciones_tk.index(st.session_state["ticker_activo"]),
            key="sel_tk_radar",
        )
        st.session_state["ticker_activo"] = tk_sel

        fila_sel = df_radar[df_radar["Ticker"] == tk_sel].iloc[0]
        df_tk_sel = datos_1d[tk_sel]
        liq = calcular_liquidez_20d(df_tk_sel)

        est_sel_clean = formatear_estado_institucional(str(fila_sel["Estado"]), int(fila_sel["Prioridad"]))
        var_pill = (
            "pass"
            if int(fila_sel["Prioridad"]) <= 3
            else "warn"
            if int(fila_sel["Prioridad"]) == 4
            else "info"
            if int(fila_sel["Prioridad"]) == 5
            else "neutral"
        )

        col_chart, col_card = st.columns([2.35, 1.0])
        with col_chart:
            fig = construir_grafico_1d(
                ticker=tk_sel,
                df_1d=df_tk_sel,
                stop_sug=float(fila_sel["Stop Sugerido ($)"]),
                tp_3r=float(fila_sel["Objetivo 1:3 ($)"]),
                entry_ref=float(fila_sel["Cierre ($)"]),
            )
            st.plotly_chart(fig, use_container_width=True)

        with col_card:
            st.markdown(
                f"""
                <div class="inv-ticket">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                        <div>
                            <div style="font-family:'JetBrains Mono',monospace; font-size:20px; font-weight:700; color:#E6EDF3;">{tk_sel}</div>
                            <div style="font-size:12px; color:#8B949E;">{html.escape(str(fila_sel['Sector']))}</div>
                        </div>
                        {badge_html(est_sel_clean, var_pill)}
                    </div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Cierre 1D</span><span class="inv-ticket-val">${float(fila_sel['Cierre ($)']):,.2f}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Modo A (Tendencia)</span><span class="inv-ticket-val">{html.escape(limpiar_texto_institucional(fila_sel['Modo A (EMAs)']))}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Modo B (Regresión)</span><span class="inv-ticket-val">{html.escape(limpiar_texto_institucional(fila_sel['Modo B (Regresión)']))}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">RSI (14) / Z-Score</span><span class="inv-ticket-val">{float(fila_sel['RSI 14']):.1f} / {float(fila_sel['Z-Score']):+.2f}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">ATR (14)</span><span class="inv-ticket-val">${float(fila_sel['ATR 14 ($)']):.2f}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Liquidez 20d</span><span class="inv-ticket-val">${liq['volumen_usd_20d'] / 1e6:,.1f}M / día</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Stop Sugerido</span><span class="inv-ticket-val" style="color:#FCA5A5;">${float(fila_sel['Stop Sugerido ($)']):,.2f} (-{float(fila_sel['Dist. Stop (%)']):.2f}%)</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Objetivo 1:3</span><span class="inv-ticket-val" style="color:#6EE7B7;">${float(fila_sel['Objetivo 1:3 ($)']):,.2f}</span></div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.caption("Pasa a la pestaña **Time Machine y Boleta** para ejecutar las 10,000 simulaciones y auditar el envío.")

# ==============================================================================
# PESTAÑA 2: TIME MACHINE Y BOLETA (PASS / BLOCK)
# ==============================================================================
with tab_boleta:
    if df_radar.empty:
        st.warning("Escanea primero el Swingfolio 30 en la pestaña Radar.")
    else:
        opciones_tk = df_radar["Ticker"].tolist()
        tk_default = st.session_state.get("ticker_activo", opciones_tk[0])
        if tk_default not in opciones_tk:
            tk_default = opciones_tk[0]

        st.markdown("##### 01 · Configuración de Escenario y Niveles")
        col_sel, col_modo, col_hor = st.columns([1.4, 1.3, 1.3])
        with col_sel:
            tk_boleta = st.selectbox(
                "Activo a auditar",
                options=opciones_tk,
                index=opciones_tk.index(tk_default),
                key="sel_tk_boleta",
            )
            st.session_state["ticker_activo"] = tk_boleta

        fila_b = df_radar[df_radar["Ticker"] == tk_boleta].iloc[0]
        df_b = datos_1d[tk_boleta]

        estado_b = str(fila_b["Estado"])
        idx_modo_def = 0
        if "EMA" in estado_b:
            idx_modo_def = 1
        elif "FIN CICLO" in estado_b:
            idx_modo_def = 2

        with col_modo:
            modo_tm = st.selectbox(
                "Regla Backtest 2 Años",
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

        p1, p2, p3, p4 = st.columns([1.0, 1.0, 1.0, 1.25])
        with p1:
            entry_in = st.number_input(
                "Precio de Entrada ($)",
                min_value=0.05,
                value=float(fila_b["Cierre ($)"]),
                step=0.10,
                format="%.2f",
                key=f"entry_{tk_boleta}",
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
        with p3:
            tp_default = round(entry_in + 3.0 * max(0.01, entry_in - stop_in), 2)
            tp_in = st.number_input(
                "Take Profit ($)",
                min_value=0.05,
                value=float(fila_b["Objetivo 1:3 ($)"]),
                step=0.10,
                format="%.2f",
                key=f"tp_{tk_boleta}",
                help=f"Referencia exacta 1:3 con tus niveles actuales: ${tp_default:,.2f}",
            )
        with p4:
            tipo_orden = st.radio(
                "Tipo de Orden de Entrada",
                options=["Limit (Precio exacto)", "Market (Apertura/Vivo)"],
                index=0 if not mercado_abierto else 1,
                key=f"tipo_ord_{tk_boleta}",
            )

        huella_tm = (
            tk_boleta,
            round(entry_in, 2),
            round(stop_in, 2),
            round(tp_in, 2),
            int(horizonte_tm),
            str(modo_tm),
        )
        tm_cache: Dict[Any, Dict[str, Any]] = st.session_state.get("tm_cache", {})

        est_boleta_inst = formatear_estado_institucional(estado_b, int(fila_b["Prioridad"]))
        ratio_preview = round((tp_in - entry_in) / max(0.01, entry_in - stop_in), 2)

        col_run, col_hint = st.columns([1.5, 2.5])
        with col_run:
            correr_tm = st.button(
                "Ejecutar Time Machine (10,000 sims)",
                type="primary",
                use_container_width=True,
            )
        with col_hint:
            st.markdown(
                f"""
                <div style="padding-top: 6px; font-size: 13px; color: #8B949E;">
                    Estado Radar: <b style="color:#E6EDF3;">{html.escape(est_boleta_inst)}</b> ·
                    Sector: <b style="color:#E6EDF3;">{html.escape(str(fila_b['Sector']))}</b> ·
                    Ratio actual: <span class="mono" style="color:#26A69A; font-weight:600;">{ratio_preview:.2f}R</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if correr_tm:
            try:
                with st.spinner(f"Simulando 10,000 trayectorias de {horizonte_tm} sesiones para {tk_boleta}..."):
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
                st.error(f"Error en Time Machine: {err_tm}")

        tm_actual = tm_cache.get(huella_tm)

        if tm_actual is not None:
            st.divider()
            st.markdown(
                f"""
                <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; margin-bottom:12px;">
                    <div style="font-size:16px; font-weight:600; color:#E6EDF3;">02 · Simulación Time Machine y Backtest 2A</div>
                    {clasificar_veredicto_html(tm_actual['veredicto'])}
                </div>
                """,
                unsafe_allow_html=True,
            )

            t1, t2, t3, t4, t5 = st.columns(5)
            t1.metric("Alcanza Objetivo", f"{tm_actual['pct_objetivo']:.1f}%")
            t2.metric("Toca Stop Loss", f"{tm_actual['pct_stop']:.1f}%")
            t3.metric("Sin Resolver", f"{tm_actual['pct_abierto']:.1f}%")
            t4.metric("Esperanza (R)", f"{tm_actual['esperanza_r']:+.3f}R")
            t5.metric("Win Rate Resueltas", f"{tm_actual['win_rate_resueltas_pct']:.1f}%")

            bt = tm_actual["backtest_real"]
            color_bt = "#34D399" if bt["esperanza_r"] > 0 else "#F87171"
            st.markdown(
                f"""
                <div class="inv-card inv-card-accent" style="padding: 12px 16px; font-size: 13px; color: #B6C0CE;">
                    <b style="color:#E6EDF3;">Evidencia Histórica (2 años · modo {html.escape(str(modo_tm))}):</b>
                    <span class="mono">{bt['total']}</span> señales detectadas ·
                    <span class="mono" style="color:#34D399;">{bt['objetivo']} TP</span> ·
                    <span class="mono" style="color:#F87171;">{bt['stop']} SL</span> ·
                    <span class="mono">{bt['sin_resolver']}</span> abiertas al día {horizonte_tm} ·
                    Esperanza histórica: <span class="mono" style="color:{color_bt}; font-weight:700;">{bt['esperanza_r']:+.3f}R</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            fig_tm = construir_grafico_timemachine(
                ticker=tk_boleta,
                tm_res=tm_actual,
                entry_price=entry_in,
                stop_price=stop_in,
                tp_price=tp_in,
            )
            st.plotly_chart(fig_tm, use_container_width=True)

        st.divider()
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
        )

        st.markdown(
            f"""
            <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; margin-bottom:12px;">
                <div style="font-size:16px; font-weight:600; color:#E6EDF3;">03 · Auditoría de Riesgo y Boleta Bracket GTC</div>
                {clasificar_veredicto_html(eval_riesgo['veredicto'])}
            </div>
            """,
            unsafe_allow_html=True,
        )

        col_aud, col_bol = st.columns([1.75, 1.05])
        with col_aud:
            render_tabla_auditoria_html(eval_riesgo["checks"])

        with col_bol:
            bol = eval_riesgo["boleta"]
            st.markdown(
                f"""
                <div class="inv-ticket">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                        <div>
                            <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.06em; color:#8B949E;">Order Ticket · Bracket GTC</div>
                            <div style="font-family:'JetBrains Mono',monospace; font-size:20px; font-weight:700; color:#E6EDF3;">{bol['ticker']} · {bol['qty_entera']} acc.</div>
                        </div>
                        {badge_html("BUY " + ("LIMIT" if tipo_orden.startswith("Limit") else "MARKET"), "info")}
                    </div>
                """,
                unsafe_allow_html=True,
            )

            render_barra_rr(
                entrada=float(bol["entry_price"]),
                stop_loss=float(bol["stop_price"]),
                take_profit=float(bol["tp_price"]),
                riesgo_usd=float(bol["perdida_planeada_usd"]),
                beneficio_usd=float(bol["ganancia_objetivo_usd"]),
                ratio_r=float(bol["ratio_r"]),
            )

            st.markdown(
                f"""
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Sector</span><span class="inv-ticket-val">{html.escape(str(bol['sector']))}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Entrada de referencia</span><span class="inv-ticket-val">${bol['entry_price']:,.2f}</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Stop Loss</span><span class="inv-ticket-val" style="color:#FCA5A5;">${bol['stop_price']:,.2f} (-{bol['dist_stop_pct']:.2f}%)</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Take Profit</span><span class="inv-ticket-val" style="color:#6EE7B7;">${bol['tp_price']:,.2f} ({bol['ratio_r']:.2f}R)</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Inversión estimada</span><span class="inv-ticket-val">${bol['inversion_usd']:,.2f} ({bol['peso_cuenta_pct']:.1f}%)</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Riesgo planeado (1R)</span><span class="inv-ticket-val" style="color:#FCA5A5;">-${bol['perdida_planeada_usd']:,.2f} ({bol['riesgo_real_pct']:.2f}%)</span></div>
                    <div class="inv-ticket-row"><span class="inv-ticket-key">Objetivo estimado</span><span class="inv-ticket-val" style="color:#6EE7B7;">+${bol['ganancia_objetivo_usd']:,.2f}</span></div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if not eval_riesgo["aprobada"]:
                st.error("Envío bloqueado por el portero de riesgo. Resuelve las reglas en BLOCK.")
            else:
                if eval_riesgo["alertas"]:
                    st.warning("Aprobada con alertas preventivas. Revisa las filas marcadas en WARN antes de confirmar.")

                confirmado = st.checkbox(
                    f"Confirmo enviar orden Bracket GTC en cuenta Paper (#{cuenta['id']}) por {bol['qty_entera']} acc. de {bol['ticker']}.",
                    key=f"chk_confirm_{tk_boleta}",
                )
                enviar_btn = st.button(
                    "Enviar Orden Bracket GTC a Alpaca Paper",
                    type="primary",
                    disabled=not confirmado,
                    use_container_width=True,
                )

                if enviar_btn and confirmado:
                    try:
                        limit_px = bol["entry_price"] if tipo_orden.startswith("Limit") else None
                        resp_orden = broker.enviar_orden_bracket_gtc(
                            symbol=bol["ticker"],
                            qty_entera=bol["qty_entera"],
                            stop_price=bol["stop_price"],
                            take_profit_price=bol["tp_price"],
                            limit_entry_price=limit_px,
                        )
                        st.success(
                            f"Orden Bracket GTC aceptada por Alpaca Paper "
                            f"(ID: `{resp_orden.get('id', 'N/A')}` · Estado: `{resp_orden.get('status', 'N/A')}`)."
                        )
                    except Exception as err_ord:
                        st.error(f"Alpaca rechazó la orden: {err_ord}")

# ==============================================================================
# PESTAÑA 3: CUENTA PAPER, ÓRDENES BRACKET Y GESTIÓN ACTIVA
# ==============================================================================
with tab_cuenta:
    col_ref, _ = st.columns([1.2, 2.8])
    with col_ref:
        if st.button("Actualizar Estado de Alpaca", type="primary", use_container_width=True):
            st.rerun()

    st.markdown("##### Posiciones Activas en Alpaca")
    if posiciones_activas:
        filas_pos: List[Dict[str, Any]] = []
        for p in posiciones_activas:
            filas_pos.append(
                {
                    "Ticker": p.get("symbol"),
                    "Sector": mapa_sectores.get(str(p.get("symbol", "")).upper(), "Otro"),
                    "Cant.": float(p.get("qty", 0)),
                    "Entrada Prom. ($)": float(p.get("avg_entry_price", 0)),
                    "Precio Actual ($)": float(p.get("current_price", 0)),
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
                "Valor Mercado ($)": st.column_config.NumberColumn(format="$%.2f"),
                "PnL Abierto ($)": st.column_config.NumberColumn(format="$%.2f"),
                "PnL (%)": st.column_config.NumberColumn(format="%.2f%%"),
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
        st.info("Sin posiciones abiertas en este momento.")

    st.divider()
    st.markdown("##### Órdenes Bracket y Pendientes (con Niveles Anidados)")
    if ordenes_abiertas:
        filas_ord: List[Dict[str, Any]] = []
        opciones_cancelar: Dict[str, str] = {}

        for o in ordenes_abiertas:
            niveles = broker.extraer_niveles_bracket(o)
            lim_p = float(o["limit_price"]) if o.get("limit_price") else None
            sl_p = niveles["sl_price"] if niveles["sl_price"] is not None else (
                float(o["stop_price"]) if o.get("stop_price") else None
            )
            tp_p = niveles["tp_price"]
            oid = str(o.get("id", ""))
            tk_o = str(o.get("symbol", "")).upper()

            filas_ord.append(
                {
                    "Ticker": tk_o,
                    "Lado": str(o.get("side", "")).upper(),
                    "Tipo": str(o.get("type", "")).upper(),
                    "Cant.": o.get("qty"),
                    "Entrada ($)": lim_p,
                    "Stop Loss ($)": sl_p,
                    "Take Profit ($)": tp_p,
                    "Clase": o.get("order_class") or "simple",
                    "Vigencia": str(o.get("time_in_force", "")).upper(),
                    "Estado": str(o.get("status", "")).upper(),
                }
            )
            etiqueta = f"{tk_o} · {str(o.get('side', '')).upper()} {o.get('qty')} ({o.get('status')}) · ID {oid[:8]}"
            opciones_cancelar[etiqueta] = oid

        df_ord = pd.DataFrame(filas_ord)
        st.dataframe(
            df_ord,
            use_container_width=True,
            hide_index=True,
            column_config={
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
        st.info("Sin órdenes pendientes en cola.")

# ==============================================================================
# PESTAÑA 4: BITÁCORA DE TRADES Y CURVA DE CAPITAL
# ==============================================================================
with tab_bitacora:
    col_b1, col_b2 = st.columns([1.3, 2.7])
    with col_b1:
        periodo_eq = st.selectbox(
            "Ventana Curva de Capital",
            options=["1M", "3M", "6M", "1A"],
            index=0,
            key="sel_periodo_eq",
        )
    with col_b2:
        st.markdown(
            "<div style='padding-top:26px; font-size:13px; color:#8B949E;'>Sincronizado con el historial real de ejecuciones y portafolio de tu cuenta Paper.</div>",
            unsafe_allow_html=True,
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

        st.dataframe(
            df_trades,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Entrada ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Salida ($)": st.column_config.NumberColumn(format="$%.2f"),
                "PnL ($)": st.column_config.NumberColumn(format="$%.2f"),
                "Retorno (%)": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )

        csv_bytes = df_trades.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Descargar Bitácora (CSV)",
            data=csv_bytes,
            file_name="inversync_bitacora_swing.csv",
            mime="text/csv",
        )

# ==============================================================================
# PESTAÑA 5: METODOLOGÍA Y GUÍA EDUCATIVA
# ==============================================================================
with tab_metodologia:
    render_pestana_metodologia()
