import hmac
import os
import pandas as pd
import streamlit as st
from engine.alpaca_broker import AlpacaPaperBroker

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


if not verificar_acceso():
    st.stop()

st.title("🎯 InverSync Swing Trading — US Equities (Paper Mode)")
st.caption("Sistema modular en gráficos diarios (1D) · Regla del 0.30% · Ratio 1:3 · Validación Time Machine")

# Lectura segura solo desde Secrets o variables de entorno (sin exponer llaves en pantalla)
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
        c1.metric("Capital Total (Equity)", f"${cuenta['equity']:,.2f}")
        c2.metric("Efectivo Disponible", f"${cuenta['cash']:,.2f}")
        c3.metric(f"Riesgo Máx. ({riesgo_pct:.2f}%)", f"${riesgo_usd:,.2f}")
        c4.metric("Poder de Compra", f"${cuenta['buying_power']:,.2f}")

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
