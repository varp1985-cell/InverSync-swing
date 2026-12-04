import hmac
import math
import os
from typing import Dict, List, Tuple
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from engine.alpaca_broker import AlpacaPaperBroker
from engine.signals_1d import calcular_indicadores_1d, escanear_swingfolio
from engine.swingfolio import (
    calcular_liquidez_20d,
    descargar_velas_1d,
    obtener_mapa_sectores,
    obtener_tickers_base,
)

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


def construir_grafico_1d(ticker: str, df_1d: pd.DataFrame, stop_sug: float, tp_3r: float) -> go.Figure:
    """Genera el gráfico diario (últimas 120 velas) con EMA 8/21/50, Canal Z-Score y niveles 1:3."""
    df_ind = calcular_indicadores_1d(df_1d).tail(120)

    fig = go.Figure()

    # Velas japonesas 1D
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

    # Medias Móviles Exponenciales (Modo A)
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

    # Canal de Regresión Estadística (Modo B)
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

    # Niveles de salida planeados (Stop Loss y Objetivo 1:3)
    fig.add_hline(
        y=stop_sug,
        line_dash="dash",
        line_color="#ff5252",
        annotation_text=f"Stop Sugerido: ${stop_sug:,.2f}",
        annotation_position="bottom right",
    )
    fig.add_hline(
        y=tp_3r,
        line_dash="dash",
        line_color="#00e676",
        annotation_text=f"Objetivo 1:3: ${tp_3r:,.2f}",
        annotation_position="top right",
    )

    fig.update_layout(
        title=f"{ticker} — Gráfico Diario (1D) · EMA 8/21/50 + Canal de Regresión",
        height=520,
        template="plotly_dark",
        xaxis_rangeslider_visible=False,
        xaxis=dict(rangebreaks=[dict(bounds=["sat", "mon"])]),
        yaxis_title="Precio (USD)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=15, r=15, t=60, b=20),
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
    st.markdown("### ⚙️ Configuración de Riesgo")
    riesgo_pct = st.select_slider(
        "Riesgo por Operación (%):",
        options=[0.25, 0.30, 0.50, 1.00],
        value=0.30,
    )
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
except Exception as err:
    st.error(f"❌ No fue posible conectar con Alpaca Paper API: {err}")
    st.stop()

riesgo_usd = round(cuenta["equity"] * (riesgo_pct / 100.0), 2)
estado_mkt = (
    "🟢 Mercado Abierto (NY)"
    if reloj.get("is_open")
    else "🌙 Mercado Cerrado (Ideal Revisión 1D)"
)
st.success(f"✅ Conectado a Cuenta Paper `#{cuenta['id']}` ({cuenta['status']}) — {estado_mkt}")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Capital Total (Equity)", f"${cuenta['equity']:,.2f}")
c2.metric("Efectivo Disponible", f"${cuenta['cash']:,.2f}")
c3.metric(f"Riesgo Máx. ({riesgo_pct:.2f}%)", f"${riesgo_usd:,.2f}")
c4.metric("Poder de Compra", f"${cuenta['buying_power']:,.2f}")

st.divider()

tab_radar, tab_cuenta = st.tabs(
    ["📡 Radar Swingfolio 30 (1D)", "💼 Cuenta Paper y Posiciones (Alpaca)"]
)

with tab_radar:
    tickers_base = tuple(obtener_tickers_base())
    mapa_sectores = obtener_mapa_sectores()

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
        st.rerun()

    if ejecutar_scan or "df_radar" not in st.session_state:
        with st.spinner("Descargando 2 años de velas diarias (1D) y evaluando los 30 jugadores..."):
            datos_1d, fallidos = cargar_datos_swingfolio(tickers_base)
            df_radar = escanear_swingfolio(datos_1d, mapa_sectores)
            st.session_state["datos_1d"] = datos_1d
            st.session_state["df_radar"] = df_radar
            st.session_state["fallidos_1d"] = fallidos

    df_radar: pd.DataFrame = st.session_state.get("df_radar", pd.DataFrame())
    datos_1d: Dict[str, pd.DataFrame] = st.session_state.get("datos_1d", {})
    fallidos: List[str] = st.session_state.get("fallidos_1d", [])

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

        # Aplicar filtro visual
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
        st.markdown("### 🔎 Inspector Técnico 1D y Cálculo Preliminar (Regla 0.30%)")

        opciones_tk = df_radar["Ticker"].tolist()
        tk_sel = st.selectbox(
            "Selecciona un activo del Swingfolio para auditar su gráfico diario:",
            options=opciones_tk,
            index=0,
        )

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
            )
            st.plotly_chart(fig, use_container_width=True)

        with col_card:
            cierre_sel = float(fila_sel["Cierre ($)"])
            stop_sel = float(fila_sel["Stop Sugerido ($)"])
            tp_sel = float(fila_sel["Objetivo 1:3 ($)"])
            riesgo_acc = max(0.01, round(cierre_sel - stop_sel, 2))

            qty_por_riesgo = math.floor(riesgo_usd / riesgo_acc)
            qty_por_efectivo = math.floor(cuenta["cash"] / cierre_sel) if cierre_sel > 0 else 0
            qty_entera = min(qty_por_riesgo, qty_por_efectivo)

            inversion_est = round(qty_entera * cierre_sel, 2)
            perdida_est = round(qty_entera * riesgo_acc, 2)
            ganancia_est = round(qty_entera * (tp_sel - cierre_sel), 2)

            st.markdown(f"#### {tk_sel} · {fila_sel['Sector']}")
            st.info(f"**Estado:** {fila_sel['Estado']}")
            st.write(f"**Modo A (Tendencia):** {fila_sel['Modo A (EMAs)']}")
            st.write(f"**Modo B (Regresión):** {fila_sel['Modo B (Regresión)']}")
            st.write(f"**RSI (14):** `{fila_sel['RSI 14']}` · **Z-Score:** `{fila_sel['Z-Score']}`")
            st.write(f"**ATR (14):** `${fila_sel['ATR 14 ($)']:.2f}` · **Vol. 20d:** `${liq['volumen_usd_20d'] / 1e6:,.1f}M/día`")

            st.divider()
            st.markdown("**📐 Vista Previa Bracket GTC (1:3)**")
            st.write(f"- **Entrada ref.:** `${cierre_sel:,.2f}`")
            st.write(f"- **Stop Loss:** `${stop_sel:,.2f}` (`-{fila_sel['Dist. Stop (%)']:.2f}%`)")
            st.write(f"- **Take Profit (3R):** `${tp_sel:,.2f}`")
            st.write(f"- **Riesgo/Acción:** `${riesgo_acc:,.2f}`")

            if qty_entera >= 1:
                st.success(
                    f"**Tamaño Sugerido:** `{qty_entera}` acciones enteras\n\n"
                    f"- Inversión aprox.: `${inversion_est:,.2f}`\n"
                    f"- Pérdida planeada: `-${perdida_est:,.2f}`\n"
                    f"- Beneficio 1:3: `+${ganancia_est:,.2f}`"
                )
            else:
                st.warning(
                    f"Con un tope de `${riesgo_usd:,.2f}` y riesgo de `${riesgo_acc:,.2f}`/acción "
                    "no alcanza para 1 acción entera sin exceder tu regla de riesgo."
                )
            st.caption("⏭️ En Fase 3 añadiremos aquí la **Time Machine (10,000 simulaciones)**, el sello `PASS/BLOCK` y el envío a Alpaca Paper.")

with tab_cuenta:
    col_p, col_o = st.columns(2)
    with col_p:
        st.markdown("#### 📂 Posiciones Activas en Alpaca")
        pos = broker.obtener_posiciones()
        if pos:
            df_pos = pd.DataFrame(pos)[
                ["symbol", "qty", "avg_entry_price", "current_price", "unrealized_pl"]
            ]
            st.dataframe(df_pos, use_container_width=True, hide_index=True)
        else:
            st.caption("Sin posiciones abiertas en este momento.")

    with col_o:
        st.markdown("#### 🛡️ Órdenes Bracket / Abiertas")
        ords = broker.obtener_ordenes_abiertas()
        if ords:
            df_ord = pd.DataFrame(ords)[
                ["symbol", "side", "type", "qty", "order_class", "time_in_force", "status"]
            ]
            st.dataframe(df_ord, use_container_width=True, hide_index=True)
        else:
            st.caption("Sin órdenes pendientes en cola.")
