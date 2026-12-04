import os
import streamlit as st
import pandas as pd
from engine.alpaca_broker import AlpacaPaperBroker

st.set_page_config(page_title="InverSync Swing Trading", page_icon="🎯", layout="wide")

st.title("🎯 InverSync Swing Trading — US Equities (Paper Mode)")
st.caption("Sistema modular en gráficos diarios (1D) · Regla del 0.30% · Ratio 1:3 · Validación Time Machine")

# Lectura segura desde Streamlit Secrets o variables de entorno
default_key = os.environ.get("ALPACA_API_KEY", "")
default_sec = os.environ.get("ALPACA_SECRET_KEY", "")
try:
    if "alpaca" in st.secrets:
        default_key = st.secrets["alpaca"].get("api_key", default_key)
        default_sec = st.secrets["alpaca"].get("secret_key", default_sec)
except Exception:
    pass

with st.sidebar:
    st.markdown("### 🔌 Conexión Alpaca Paper")
    api_k = st.text_input("API Key ID:", value=default_key, type="password")
    sec_k = st.text_input("Secret Key:", value=default_sec, type="password")
    riesgo_pct = st.select_slider(
        "Riesgo por Operación (%):",
        options=[0.25, 0.30, 0.50, 1.00],
        value=0.30,
    )

if not api_k or not sec_k:
    st.info(
        "🔑 Ingresa tus credenciales de **Alpaca Paper Trading** en la barra lateral "
        "o en los **Secrets** de Streamlit Cloud para iniciar."
    )
else:
    try:
        broker = AlpacaPaperBroker(api_key=api_k, secret_key=sec_k, paper_only=True)
        cuenta = broker.obtener_cuenta()
        reloj = broker.obtener_reloj_mercado()
        riesgo_usd = round(cuenta["equity"] * (riesgo_pct / 100.0), 2)

        estado_mkt = (
            "🟢 Mercado Abierto (NY)"
            if reloj.get("is_open")
            else "🌙 Mercado Cerrado (Ideal Revisión 1D)"
        )
        st.success(f"✅ Conectado a Cuenta Paper `#{cuenta['id']}` ({cuenta['status']}) — {estado_mkt}")

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Capital Total (Equity)", f"US${cuenta['equity']:,.2f}")
        c2.metric("Efectivo Disponible", f"US${cuenta['cash']:,.2f}")
        c3.metric(f"Riesgo Máx. por Trade ({riesgo_pct:.2f}%)", f"US${riesgo_usd:,.2f}")
        c4.metric("Poder de Compra", f"US${cuenta['buying_power']:,.2f}")

        st.divider()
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

    except Exception as err:
        st.error(f"❌ No fue posible conectar con Alpaca Paper API: {err}")
