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
            st.write(f"**ATR (14):** `${fila_sel['ATR 14 ($)']:.2f}`")
            st.write(f"**Vol. Prom. 20d:** `${liq['volumen_usd_20d'] / 1e6:,.1f}M/día`")
            st.write(f"**Stop Sugerido:** `${fila_sel['Stop Sugerido ($)']:,.2f}` (`-{fila_sel['Dist. Stop (%)']:.2f}%`)")
            st.write(f"**Objetivo 1:3:** `${fila_sel['Objetivo 1:3 ($)']:,.2f}`")
            st.caption("👉 Pasa a la pestaña **🧪 2. Time Machine y Boleta** para simular 10,000 escenarios y auditar el envío.")

# ==============================================================================
# PESTAÑA 2: TIME MACHINE Y BOLETA (PASS / BLOCK)
# ==============================================================================
with tab_boleta:
    if df_radar.empty:
        st.warning("⚠️ Escanea primero el Swingfolio 30 en la Pestaña 1.")
    else:
        opciones_tk = df_radar["Ticker"].tolist()
        tk_default = st.session_state.get("ticker_activo", opciones_tk[0])
        if tk_default not in opciones_tk:
            tk_default = opciones_tk[0]

        col_sel, col_modo, col_hor = st.columns([1.4, 1.3, 1.3])
        with col_sel:
            tk_boleta = st.selectbox(
                "Activo a auditar:",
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
                "Regla para Backtest 2 Años:",
                options=["AMBOS", "EMA", "ZONA_ROJA"],
                index=idx_modo_def,
                key=f"modo_tm_{tk_boleta}",
            )
        with col_hor:
            horizonte_tm = st.slider(
                "Horizonte Swing (días hábiles):",
                min_value=10,
                max_value=30,
                value=20,
                step=5,
                key=f"hor_tm_{tk_boleta}",
            )

        st.markdown("#### 1️⃣ Niveles de la Operación (Editable antes de simular)")
        p1, p2, p3, p4 = st.columns([1.0, 1.0, 1.0, 1.2])
        with p1:
            entry_in = st.number_input(
                "Precio de Entrada ($):",
                min_value=0.05,
                value=float(fila_b["Cierre ($)"]),
                step=0.10,
                format="%.2f",
                key=f"entry_{tk_boleta}",
            )
        with p2:
            stop_in = st.number_input(
                "Stop Loss ($):",
                min_value=0.01,
                value=float(fila_b["Stop Sugerido ($)"]),
                step=0.10,
                format="%.2f",
                key=f"stop_{tk_boleta}",
            )
        with p3:
            tp_default = round(entry_in + 3.0 * max(0.01, entry_in - stop_in), 2)
            tp_in = st.number_input(
                "Take Profit ($):",
                min_value=0.05,
                value=float(fila_b["Objetivo 1:3 ($)"]),
                step=0.10,
                format="%.2f",
                key=f"tp_{tk_boleta}",
                help=f"Referencia exacta 1:3 con tus niveles actuales: ${tp_default:,.2f}",
            )
        with p4:
            tipo_orden = st.radio(
                "Tipo de Orden de Entrada:",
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

        col_run, col_hint = st.columns([1.6, 2.4])
        with col_run:
            correr_tm = st.button(
                "⏳ Ejecutar Time Machine (10,000 sims)",
                type="primary",
                use_container_width=True,
            )
        with col_hint:
            st.caption(
                f"Estado Radar: **{fila_b['Estado']}** · Sector: **{fila_b['Sector']}** · "
                f"Ratio actual: **{round((tp_in - entry_in) / max(0.01, entry_in - stop_in), 2):.2f}R**"
            )

        if correr_tm:
            try:
                with st.spinner(f"Simulando 10,000 trayectorias de {horizonte_tm} días para {tk_boleta}..."):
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
                st.error(f"❌ Error en Time Machine: {err_tm}")

        tm_actual = tm_cache.get(huella_tm)

        if tm_actual is not None:
            st.divider()
            st.markdown(f"#### 2️⃣ Resultado Time Machine — {tm_actual['veredicto']}")

            t1, t2, t3, t4, t5 = st.columns(5)
            t1.metric("🎯 Llegó a Objetivo", f"{tm_actual['pct_objetivo']:.1f}%")
            t2.metric("🛑 Tocó Stop Loss", f"{tm_actual['pct_stop']:.1f}%")
            t3.metric("⏳ Sin Resolver", f"{tm_actual['pct_abierto']:.1f}%")
            t4.metric("⚖️ Esperanza (R)", f"{tm_actual['esperanza_r']:+.3f}R")
            t5.metric("🏆 Win Rate Resueltas", f"{tm_actual['win_rate_resueltas_pct']:.1f}%")

            bt = tm_actual["backtest_real"]
            st.caption(
                f"**Backtest real (últimos 2 años, modo `{modo_tm}`):** "
                f"`{bt['total']}` señales detectadas · `{bt['objetivo']}` Objetivo · "
                f"`{bt['stop']}` Stop · `{bt['sin_resolver']}` sin resolver al día {horizonte_tm} · "
                f"Esperanza histórica: **`{bt['esperanza_r']:+.3f}R`**."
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

        st.markdown(f"#### 3️⃣ Auditoría de Riesgo y Boleta 0.30% — {eval_riesgo['veredicto']}")

        col_aud, col_bol = st.columns([1.8, 1.0])
        with col_aud:
            df_checks = pd.DataFrame(eval_riesgo["checks"])
            st.dataframe(
                df_checks,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Regla": st.column_config.TextColumn(width="medium"),
                    "Estado": st.column_config.TextColumn(width="small"),
                    "Detalle": st.column_config.TextColumn(width="large"),
                },
            )

        with col_bol:
            bol = eval_riesgo["boleta"]
            st.markdown("**🧾 Resumen de Orden Bracket GTC**")
            st.write(f"- **Activo:** `{bol['ticker']}` ({bol['sector']})")
            st.write(f"- **Cantidad:** `{bol['qty_entera']}` acciones enteras")
            st.write(f"- **Tipo:** `{tipo_orden}`")
            st.write(f"- **Entrada ref.:** `${bol['entry_price']:,.2f}`")
            st.write(f"- **Stop Loss:** `${bol['stop_price']:,.2f}` (`-{bol['dist_stop_pct']:.2f}%`)")
            st.write(f"- **Take Profit:** `${bol['tp_price']:,.2f}` (`{bol['ratio_r']:.2f}R`)")
            st.write(f"- **Inversión aprox.:** `${bol['inversion_usd']:,.2f}` ({bol['peso_cuenta_pct']:.1f}% cuenta)")
            st.write(f"- **Pérdida planeada:** `-${bol['perdida_planeada_usd']:,.2f}` ({bol['riesgo_real_pct']:.2f}%)")
            st.write(f"- **Objetivo estimado:** `+${bol['ganancia_objetivo_usd']:,.2f}`")

            if not eval_riesgo["aprobada"]:
                st.error("🛑 **Envío bloqueado** hasta resolver las reglas marcadas en rojo.")
            else:
                if eval_riesgo["alertas"]:
                    st.warning("⚠️ Aprobada con alertas preventivas. Revisa las filas en amarillo antes de confirmar.")

                confirmado = st.checkbox(
                    f"Confirmo enviar orden Bracket GTC en cuenta Paper (#{cuenta['id']}) por {bol['qty_entera']} acc. de {bol['ticker']}.",
                    key=f"chk_confirm_{tk_boleta}",
                )
                enviar_btn = st.button(
                    "🚀 Enviar Orden Bracket GTC a Alpaca Paper",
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
                            f"✅ Orden Bracket GTC aceptada por Alpaca Paper "
                            f"(ID: `{resp_orden.get('id', 'N/A')}` · Estado: `{resp_orden.get('status', 'N/A')}`)."
                        )
                    except Exception as err_ord:
                        st.error(f"❌ Alpaca rechazó la orden: {err_ord}")

# ==============================================================================
# PESTAÑA 3: CUENTA PAPER, ÓRDENES BRACKET Y GESTIÓN ACTIVA
# ==============================================================================
with tab_cuenta:
    if st.button("🔄 Actualizar Posiciones y Órdenes de Alpaca"):
        st.rerun()

    st.markdown("#### 📂 Posiciones Activas en Alpaca")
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

        with st.expander("🛑 Cerrar una Posición Abierta (cancela automáticamente su SL/TP)"):
            simbolos_pos = [str(p.get("symbol")) for p in posiciones_activas]
            tk_cerrar = st.selectbox("Selecciona el ticker a cerrar a mercado:", options=simbolos_pos, key="sel_cerrar_pos")
            conf_cerrar = st.checkbox(
                f"Confirmo cerrar la posición completa de {tk_cerrar} y cancelar sus órdenes asociadas.",
                key="chk_cerrar_pos",
            )
            if st.button("⚡ Cerrar Posición Ahora", disabled=not conf_cerrar, key="btn_cerrar_pos"):
                try:
                    broker.cerrar_posicion(tk_cerrar)
                    st.success(f"✅ Solicitud de cierre enviada para {tk_cerrar}.")
                    st.rerun()
                except Exception as err_c:
                    st.error(f"❌ No fue posible cerrar {tk_cerrar}: {err_c}")
    else:
        st.caption("Sin posiciones abiertas en este momento.")

    st.divider()
    st.markdown("#### 🛡️ Órdenes Bracket / Pendientes (con Niveles Anidados)")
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
                    "Lado": o.get("side"),
                    "Tipo": o.get("type"),
                    "Cant.": o.get("qty"),
                    "Entrada ($)": lim_p,
                    "Stop Loss ($)": sl_p,
                    "Take Profit ($)": tp_p,
                    "Clase": o.get("order_class") or "simple",
                    "Vigencia": o.get("time_in_force"),
                    "Estado": o.get("status"),
                }
            )
            etiqueta = f"{tk_o} · {o.get('side', '').upper()} {o.get('qty')} ({o.get('status')}) · ID {oid[:8]}"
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

        with st.expander("🗑️ Cancelar una Orden Pendiente"):
            ord_sel_label = st.selectbox(
                "Selecciona la orden pendiente a cancelar:",
                options=list(opciones_cancelar.keys()),
                key="sel_cancelar_ord",
            )
            conf_canc = st.checkbox(
                f"Confirmo cancelar la orden seleccionada ({ord_sel_label}).",
                key="chk_cancelar_ord",
            )
            if st.button("🗑️ Cancelar Orden en Alpaca", disabled=not conf_canc, key="btn_cancelar_ord"):
                try:
                    broker.cancelar_orden(opciones_cancelar[ord_sel_label])
                    st.success("✅ Orden cancelada correctamente en Alpaca Paper.")
                    st.rerun()
                except Exception as err_del:
                    st.error(f"❌ No fue posible cancelar la orden: {err_del}")
    else:
        st.caption("Sin órdenes pendientes en cola.")

# ==============================================================================
# PESTAÑA 4: BITÁCORA DE TRADES Y CURVA DE CAPITAL
# ==============================================================================
with tab_bitacora:
    col_b1, col_b2 = st.columns([1.4, 2.6])
    with col_b1:
        periodo_eq = st.selectbox(
            "Ventana Curva de Capital:",
            options=["1M", "3M", "6M", "1A"],
            index=0,
            key="sel_periodo_eq",
        )
    with col_b2:
        st.caption("Sincronizado directamente desde el historial real de ejecuciones y portafolio de tu cuenta Paper.")

    # 1. Curva de capital y Drawdown
    try:
        hist_eq = broker.obtener_historial_equity(period=periodo_eq, timeframe="1D")
        df_eq = procesar_curva_equity(hist_eq)
    except Exception as err_eq:
        df_eq = pd.DataFrame()
        st.warning(f"⚠️ No se pudo cargar el historial de capital en este momento: {err_eq}")

    if not df_eq.empty and len(df_eq) >= 2:
        max_dd = float(df_eq["Drawdown (%)"].min())
        eq_ini = float(df_eq["Equity ($)"].iloc[0])
        eq_fin = float(df_eq["Equity ($)"].iloc[-1])
        ret_tot_pct = ((eq_fin - eq_ini) / eq_ini) * 100.0 if eq_ini > 0 else 0.0

        e1, e2, e3 = st.columns(3)
        e1.metric("Capital Inicial (ventana)", f"${eq_ini:,.2f}")
        e2.metric("Retorno Acumulado", f"{ret_tot_pct:+.2f}%", delta=f"${eq_fin - eq_ini:+,.2f}")
        e3.metric("Caída Máx. (Max Drawdown)", f"{max_dd:.2f}%")

        st.plotly_chart(construir_grafico_equity(df_eq), use_container_width=True)
    else:
        st.info("📈 La curva de capital diaria aparecerá automáticamente en cuanto la cuenta acumule al menos 2 sesiones con historial.")

    st.divider()

    # 2. Bitácora FIFO de operaciones cerradas
    st.markdown("#### 📒 Diario de Operaciones Cerradas (FIFO)")
    try:
        ordenes_cerradas = broker.obtener_ordenes_cerradas(limit=100)
        df_trades = construir_bitacora_trades(ordenes_cerradas, mapa_sectores=mapa_sectores)
        kpis = calcular_metricas_bitacora(df_trades)
    except Exception as err_bt:
        df_trades = pd.DataFrame()
        kpis = calcular_metricas_bitacora(df_trades)
        st.warning(f"⚠️ No se pudo leer el historial de órdenes cerradas: {err_bt}")

    if df_trades.empty:
        st.info(
            "Sin operaciones cerradas aún. Cuando una orden Bracket complete su ciclo "
            "(por Take Profit, Stop Loss o cierre manual), aparecerá registrada automáticamente aquí "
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
            f"Ganadoras: `{kpis['ganadoras']}` (prom. `+$ {kpis['ganancia_prom_usd']:,.2f}`) · "
            f"Perdedoras: `{kpis['perdedoras']}` (prom. `${kpis['perdida_prom_usd']:,.2f}`) · "
            f"Duración promedio: `{kpis['dias_prom']:.1f}` días."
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
            label="📥 Descargar Bitácora en CSV",
            data=csv_bytes,
            file_name="inversync_bitacora_swing.csv",
            mime="text/csv",
        )
