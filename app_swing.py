import hmac
import os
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

st.set_page_config(page_title="InverSync Swing Trading", page_icon="🎯", layout="wide")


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

    st.title("🔒 Acceso Privado — InverSync Swing Trading")
    if not clave_esperada:
        st.error(
            "Acceso bloqueado por seguridad: falta configurar `[auth] password` "
            "en los Secrets de Streamlit Cloud."
        )
        return False

    with st.form("form_login_swing"):
        clave_ingresada = st.text_input("Contraseña de acceso:", type="password")
        entrar = st.form_submit_button("Ingresar", use_container_width=True)

    if entrar:
        if hmac.compare_digest(clave_ingresada.strip(), clave_esperada):
            st.session_state["autenticado"] = True
            st.rerun()
        else:
            st.error("❌ Contraseña incorrecta.")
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
            increasing_line_color="#26a69a",
            decreasing_line_color="#ef5350",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_8"],
            mode="lines",
            name="EMA 8",
            line=dict(color="#29b6f6", width=1.4),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_21"],
            mode="lines",
            name="EMA 21",
            line=dict(color="#ffa726", width=1.6),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["EMA_50"],
            mode="lines",
            name="EMA 50",
            line=dict(color="#ab47bc", width=1.8),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["REG_ZONA_VERDE"],
            mode="lines",
            name="Zona Verde (+1.5σ)",
            line=dict(color="#66bb6a", width=1.2, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_ind.index,
            y=df_ind["REG_ZONA_ROJA"],
            mode="lines",
            name="Zona Roja (-1.5σ)",
            line=dict(color="#ef5350", width=1.2, dash="dot"),
        )
    )

    if entry_ref is not None and entry_ref > 0:
        fig.add_hline(
            y=entry_ref,
            line_dash="dot",
            line_color="#42a5f5",
            annotation_text=f"Entrada: ${entry_ref:,.2f}",
            annotation_position="top left",
        )

    fig.add_hline(
        y=stop_sug,
        line_dash="dash",
        line_color="#ff5252",
        annotation_text=f"Stop Loss: ${stop_sug:,.2f}",
        annotation_position="bottom right",
    )
    fig.add_hline(
        y=tp_3r,
        line_dash="dash",
        line_color="#00e676",
        annotation_text=f"Objetivo: ${tp_3r:,.2f}",
        annotation_position="top right",
    )

    fig.update_layout(
        title=dict(
            text=f"{ticker} — Gráfico Diario (1D) · EMA 8/21/50 + Canal de Regresión",
            x=0.01,
            xanchor="left",
            y=0.97,
        ),
        height=540,
        template="plotly_dark",
        xaxis_rangeslider_visible=False,
        xaxis=dict(rangebreaks=[dict(bounds=["sat", "mon"])]),
        yaxis_title="Precio (USD)",
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.14,
            xanchor="center",
            x=0.5,
        ),
        margin=dict(l=15, r=15, t=55, b=70),
    )
    return fig


def construir_grafico_timemachine(
    ticker: str,
    tm_res: Dict[str, Any],
    entry_price: float,
    stop_price: float,
    tp_price: float,
) -> go.Figure:
    """Grafica el abanico de percentiles (P10, P50, P90) de las 10,000 simulaciones Monte Carlo."""
    curvas = tm_res["curvas"]
    dias = curvas["dias"]

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p90"],
            mode="lines",
            name="Escenario Optimista (P90)",
            line=dict(color="#66bb6a", width=1.6),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p10"],
            mode="lines",
            name="Escenario Pesimista (P10)",
            line=dict(color="#ef5350", width=1.6),
            fill="tonexty",
            fillcolor="rgba(66, 165, 245, 0.12)",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=dias,
            y=curvas["p50"],
            mode="lines+markers",
            name="Trayectoria Mediana (P50)",
            line=dict(color="#29b6f6", width=2.4),
            marker=dict(size=4),
        )
    )

    fig.add_hline(
        y=tp_price,
        line_dash="dash",
        line_color="#00e676",
        annotation_text=f"TP: ${tp_price:,.2f}",
        annotation_position="top right",
    )
    fig.add_hline(
        y=entry_price,
        line_dash="dot",
        line_color="#b0bec5",
        annotation_text=f"Entrada: ${entry_price:,.2f}",
        annotation_position="top left",
    )
    fig.add_hline(
        y=stop_price,
        line_dash="dash",
        line_color="#ff5252",
        annotation_text=f"Stop: ${stop_price:,.2f}",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title=dict(
            text=f"{ticker} — Abanico Time Machine ({tm_res['n_sims']:,} simulaciones a {tm_res['horizonte_dias']} días)",
            x=0.01,
            xanchor="left",
            y=0.97,
        ),
        height=390,
        template="plotly_dark",
        xaxis_title="Sesiones Hábiles desde Entrada",
        yaxis_title="Precio Simulado (USD)",
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.20,
            xanchor="center",
            x=0.5,
        ),
        margin=dict(l=15, r=15, t=55, b=75),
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
            line=dict(color="#26a69a", width=2.4),
            fill="tozeroy",
            fillcolor="rgba(38, 166, 154, 0.14)",
        )
    )
    capital_base = float(df_eq["Equity ($)"].iloc[0])
    fig.add_hline(
        y=capital_base,
        line_dash="dot",
        line_color="#90a4ae",
        annotation_text=f"Base: ${capital_base:,.2f}",
        annotation_position="top left",
    )
    fig.update_layout(
        title=dict(
            text="Evolución de Capital (Equity Curve — Cuenta Paper)",
            x=0.01,
            xanchor="left",
            y=0.96,
        ),
        height=360,
        template="plotly_dark",
        xaxis_title="Fecha",
        yaxis_title="Capital (USD)",
        margin=dict(l=15, r=15, t=55, b=40),
    )
    return fig


if not verificar_acceso():
    st.stop()

st.title("🎯 InverSync Swing Trading — US Equities (Paper Mode)")
st.caption("Sistema modular en gráficos diarios (1D) · Regla del 0.30% · Ratio 1:3 · Validación Time Machine")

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
    st.markdown("### ⚙️ Parámetros de Riesgo")
    riesgo_pct = st.select_slider(
        "Riesgo por Operación (%):",
        options=[0.25, 0.30, 0.50, 1.00],
        value=0.30,
    )
    max_posiciones = st.slider("Máx. Posiciones Simultáneas:", min_value=2, max_value=10, value=6)
    max_por_sector = st.slider("Máx. Activos por Sector:", min_value=1, max_value=3, value=2)
    st.divider()
    st.caption("🔐 Credenciales Alpaca protegidas en Secrets.")
    if st.button("🔒 Cerrar Sesión", use_container_width=True):
        st.session_state["autenticado"] = False
        st.rerun()

if not api_k or not sec_k:
    st.error("❌ Faltan las credenciales `[alpaca]` en los Secrets de Streamlit Cloud.")
    st.stop()

try:
    broker = AlpacaPaperBroker(api_key=api_k, secret_key=sec_k, paper_only=True)
    cuenta = broker.obtener_cuenta()
    reloj = broker.obtener_reloj_mercado()
    posiciones_activas = broker.obtener_posiciones()
    ordenes_abiertas = broker.obtener_ordenes_abiertas()
except Exception as err:
    st.error(f"❌ No fue posible conectar con Alpaca Paper API: {err}")
    st.stop()

mercado_abierto = bool(reloj.get("is_open", False))
riesgo_usd = round(cuenta["equity"] * (riesgo_pct / 100.0), 2)
estado_mkt = (
    "🟢 Mercado Abierto (NY)"
    if mercado_abierto
    else "🌙 Mercado Cerrado (Ideal Revisión 1D)"
)
st.success(f"✅ Conectado a Cuenta Paper `#{cuenta['id']}` ({cuenta['status']}) — {estado_mkt}")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Capital Total (Equity)", f"${cuenta['equity']:,.2f}")
c2.metric("Efectivo Disponible", f"${cuenta['cash']:,.2f}")
c3.metric(f"Riesgo Máx. ({riesgo_pct:.2f}%)", f"${riesgo_usd:,.2f}")
c4.metric("Poder de Compra", f"${cuenta['buying_power']:,.2f}")

st.divider()

# Precargar el escaneo del Swingfolio 30 si aún no existe en sesión
tickers_base = tuple(obtener_tickers_base())
mapa_sectores = obtener_mapa_sectores()

if "df_radar" not in st.session_state:
    with st.spinner("Descargando 2 años de velas diarias (1D) y evaluando el Swingfolio 30..."):
        datos_init, fallidos_init = cargar_datos_swingfolio(tickers_base)
        st.session_state["datos_1d"] = datos_init
        st.session_state["df_radar"] = escanear_swingfolio(datos_init, mapa_sectores)
        st.session_state["fallidos_1d"] = fallidos_init

df_radar: pd.DataFrame = st.session_state.get("df_radar", pd.DataFrame())
datos_1d: Dict[str, pd.DataFrame] = st.session_state.get("datos_1d", {})
fallidos: List[str] = st.session_state.get("fallidos_1d", [])

tab_radar, tab_boleta, tab_cuenta, tab_bitacora = st.tabs(
    [
        "📡 1. Radar Swingfolio 30 (1D)",
        "🧪 2. Time Machine y Boleta (PASS/BLOCK)",
        "💼 3. Cuenta Paper y Órdenes",
        "📒 4. Bitácora y Rendimiento",
    ]
)

# ==============================================================================
# PESTAÑA 1: RADAR SWINGFOLIO 30 (1D)
# ==============================================================================
with tab_radar:
    col_btn1, col_btn2, col_flt = st.columns([1.4, 1.0, 1.6])
    with col_btn1:
        ejecutar_scan = st.button(
            "🔄 Escanear Swingfolio 30 (Velas 1D)",
            type="primary",
            use_container_width=True,
        )
    with col_btn2:
        forzar_refresco = st.button("🧹 Limpiar Caché", use_container_width=True)
    with col_flt:
        filtro_vista = st.selectbox(
            "Filtro del Radar:",
            options=[
                "Todos los activos (30)",
                "Solo Gatillos y En Preparación",
                "Solo Gatillos Confirmados (🟢)",
                "Solo Zona Verde (🎯)",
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
        with st.spinner("Actualizando velas diarias (1D) y evaluando los 30 jugadores..."):
            datos_1d, fallidos = cargar_datos_swingfolio(tickers_base)
            df_radar = escanear_swingfolio(datos_1d, mapa_sectores)
            st.session_state["datos_1d"] = datos_1d
            st.session_state["df_radar"] = df_radar
            st.session_state["fallidos_1d"] = fallidos
            st.rerun()

    if df_radar.empty:
        st.warning("⚠️ No se pudieron obtener velas diarias en este momento. Intenta refrescar en unos segundos.")
    else:
        if fallidos:
            st.caption(f"⚠️ Sin datos completos para: {', '.join(fallidos)}")

        n_gatillos = int((df_radar["Prioridad"] <= 3).sum())
        n_prep = int((df_radar["Prioridad"] == 4).sum())
        n_verde = int((df_radar["Prioridad"] == 5).sum())
        fecha_ultima = str(df_radar["Fecha Vela"].iloc[0])

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("🟢 Gatillos Confirmados", f"{n_gatillos}")
        m2.metric("⏳ En Preparación", f"{n_prep}")
        m3.metric("🎯 En Zona Verde", f"{n_verde}")
        m4.metric("📅 Último Cierre 1D", fecha_ultima)

        if filtro_vista == "Solo Gatillos y En Preparación":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 4]
        elif filtro_vista == "Solo Gatillos Confirmados (🟢)":
            df_mostrar = df_radar[df_radar["Prioridad"] <= 3]
        elif filtro_vista == "Solo Zona Verde (🎯)":
            df_mostrar = df_radar[df_radar["Prioridad"] == 5]
        else:
            df_mostrar = df_radar

        cols_tabla = [
            "Ticker",
            "Sector",
            "Estado",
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

        st.dataframe(
            df_mostrar[cols_tabla],
            use_container_width=True,
            hide_index=True,
            column_config={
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
        st.markdown("### 🔎 Inspector Visual 1D")

        opciones_tk = df_radar["Ticker"].tolist()
        if "ticker_activo" not in st.session_state or st.session_state["ticker_activo"] not in opciones_tk:
            st.session_state["ticker_activo"] = opciones_tk[0]

        tk_sel = st.selectbox(
            "Selecciona un activo para auditar su gráfico diario (se sincroniza con la Pestaña 2):",
            options=opciones_tk,
            index=opciones_tk.index(st.session_state["ticker_activo"]),
            key="sel_tk_radar",
        )
        st.session_state["ticker_activo"] = tk_sel

        fila_sel = df_radar[df_radar["Ticker"] == tk_sel].iloc[0]
        df_tk_sel = datos_1d[tk_sel]
        liq = calcular_liquidez_20d(df_tk_sel)

        col_chart, col_card = st.columns([2.3, 1.0])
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
            st.markdown(f"#### {tk_sel} · {fila_sel['Sector']}")
            st.info(f"**Estado:** {fila_sel['Estado']}")
            st.write(f"**Modo A (Tendencia):** {fila_sel['Modo A (EMAs)']}")
            st.write(f"**Modo B (Regresión):** {fila_sel['Modo B (Regresión)']}")
            st.write(f"**RSI (14):** `{fila_sel['RSI 14']}` · **Z-Score:** `{fila_sel['Z-Score']}`")
            st.write(f"**ATR (14):** `${fila_sel['ATR 14 ($)']:.2f}`") st.write(f"**Vol. Prom. 20d:** `${liq['
