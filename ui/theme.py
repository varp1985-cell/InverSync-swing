from typing import Optional
import plotly.graph_objects as go
import streamlit as st

# Tokens de marca unificados (reutilizables a futuro en app móvil)
TOKENS = {
    "bg_canvas": "#0E1117",
    "bg_surface": "#161B26",
    "bg_elevated": "#1C2230",
    "border": "#2A2E39",
    "border_strong": "#3B4254",
    "brand_teal": "#26A69A",
    "brand_bolt": "#FF5722",
    "action_blue": "#2962FF",
    "action_blue_hover": "#1E4ED8",
    "text_primary": "#E6EDF3",
    "text_muted": "#8B949E",
    "pass_fg": "#34D399",
    "pass_bg": "rgba(16, 185, 129, 0.14)",
    "warn_fg": "#FBBF24",
    "warn_bg": "rgba(245, 158, 11, 0.14)",
    "block_fg": "#F87171",
    "block_bg": "rgba(239, 68, 68, 0.14)",
    "info_fg": "#60A5FA",
    "info_bg": "rgba(59, 130, 246, 0.14)",
}


def aplicar_tema_institucional() -> None:
    """Inyecta el CSS institucional Dark Terminal en Streamlit."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            color: #E6EDF3;
        }

        .block-container {
            padding-top: 1.4rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1420px;
        }

        /* Tipografía tabular para números y métricas */
        .mono, [data-testid="stMetricValue"], table td {
            font-variant-numeric: tabular-nums;
        }

        /* Cabecera ejecutiva fija */
        .inv-header {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 14px;
            background: linear-gradient(135deg, #131823 0%, #171D2B 100%);
            border: 1px solid #2A2E39;
            border-radius: 12px;
            padding: 16px 20px;
            margin-bottom: 18px;
        }
        .inv-brand-group {
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }
        .inv-logo-mark {
            width: 36px;
            height: 36px;
            border-radius: 9px;
            background: rgba(255, 87, 34, 0.14);
            border: 1px solid rgba(255, 87, 34, 0.35);
            display: inline-flex;
            align-items: center;
            justify-content: center;
            color: #FF5722;
            font-weight: 700;
            font-size: 18px;
        }
        .inv-title {
            font-size: 20px;
            font-weight: 700;
            letter-spacing: -0.02em;
            color: #E6EDF3;
            line-height: 1.15;
        }
        .inv-title span {
            color: #26A69A;
        }
        .inv-subtitle {
            font-size: 12px;
            color: #8B949E;
            margin-top: 2px;
        }
        .inv-telemetry {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
        }
        .inv-tele-chip {
            background: #0E1117;
            border: 1px solid #2A2E39;
            border-radius: 8px;
            padding: 7px 12px;
            min-width: 118px;
        }
        .inv-tele-label {
            font-size: 10px;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #8B949E;
        }
        .inv-tele-val {
            font-family: 'JetBrains Mono', monospace;
            font-size: 13px;
            font-weight: 600;
            color: #E6EDF3;
            margin-top: 2px;
        }

        /* Píldoras tipográficas de estado */
        .inv-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 3px 9px;
            border-radius: 999px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            font-weight: 600;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            border: 1px solid transparent;
            white-space: nowrap;
        }
        .inv-pill-pass { color: #34D399; background: rgba(16,185,129,0.14); border-color: rgba(16,185,129,0.35); }
        .inv-pill-warn { color: #FBBF24; background: rgba(245,158,11,0.14); border-color: rgba(245,158,11,0.35); }
        .inv-pill-block { color: #F87171; background: rgba(239,68,68,0.14); border-color: rgba(239,68,68,0.35); }
        .inv-pill-info { color: #60A5FA; background: rgba(59,130,246,0.14); border-color: rgba(59,130,246,0.35); }
        .inv-pill-neutral { color: #9CA3AF; background: rgba(156,163,175,0.12); border-color: rgba(156,163,175,0.28); }

        /* Tarjetas KPI y Spotlight */
        .inv-card {
            background: #161B26;
            border: 1px solid #2A2E39;
            border-radius: 10px;
            padding: 16px 18px;
            margin-bottom: 12px;
        }
        .inv-card-accent {
            border-left: 3px solid #26A69A;
        }
        .inv-kpi-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 12px;
            margin-bottom: 16px;
        }
        .inv-kpi-card {
            background: #161B26;
            border: 1px solid #2A2E39;
            border-radius: 10px;
            padding: 14px 16px;
        }
        .inv-kpi-title {
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #8B949E;
            margin-bottom: 6px;
        }
        .inv-kpi-value {
            font-family: 'JetBrains Mono', monospace;
            font-size: 21px;
            font-weight: 700;
            color: #E6EDF3;
            line-height: 1.2;
        }
        .inv-kpi-sub {
            font-size: 12px;
            color: #8B949E;
            margin-top: 4px;
        }

        /* Tarjeta Spotlight para Señales Activas */
        .inv-spotlight {
            background: linear-gradient(180deg, #17212B 0%, #141923 100%);
            border: 1px solid rgba(38, 166, 154, 0.40);
            border-radius: 10px;
            padding: 14px 16px;
            height: 100%;
        }
        .inv-spot-top {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }
        .inv-spot-ticker {
            font-family: 'JetBrains Mono', monospace;
            font-size: 18px;
            font-weight: 700;
            color: #E6EDF3;
        }
        .inv-spot-price {
            font-family: 'JetBrains Mono', monospace;
            font-size: 15px;
            font-weight: 600;
            color: #26A69A;
        }
        .inv-spot-meta {
            font-size: 12px;
            color: #8B949E;
            line-height: 1.5;
        }

        /* Boleta de Orden (Order Ticket) */
        .inv-ticket {
            background: #131823;
            border: 1px solid #2A2E39;
            border-radius: 12px;
            padding: 18px;
            margin-bottom: 14px;
        }
        .inv-ticket-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 7px 0;
            border-bottom: 1px solid rgba(42, 46, 57, 0.65);
            font-size: 13px;
        }
        .inv-ticket-row:last-child { border-bottom: none; }
        .inv-ticket-key { color: #8B949E; }
        .inv-ticket-val {
            font-family: 'JetBrains Mono', monospace;
            font-weight: 600;
            color: #E6EDF3;
        }

        /* Barra visual 1R vs TP */
        .inv-rr-wrap {
            margin: 12px 0 14px 0;
        }
        .inv-rr-bar {
            display: flex;
            height: 9px;
            border-radius: 999px;
            overflow: hidden;
            background: #0E1117;
            border: 1px solid #2A2E39;
        }
        .inv-rr-risk { background: #EF4444; }
        .inv-rr-reward { background: #10B981; }
        .inv-rr-labels {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            column-gap: 10px;
            row-gap: 2px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 10.5px;
            line-height: 1.35;
            margin-top: 6px;
        }
        .inv-rr-labels > span:first-child {
            flex: 1 1 0;
            min-width: 0;
            text-align: left;
        }
        .inv-rr-labels > span:nth-child(2):not(:last-child) {
            flex: 0 0 auto;
            white-space: nowrap;
            text-align: center;
            padding: 0 2px;
        }
        .inv-rr-labels > span:last-child {
            flex: 1 1 0;
            min-width: 0;
            text-align: right;
        }

        /* Tabs limpias estilo terminal */
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            border-bottom: 1px solid #2A2E39;
            padding-bottom: 0;
        }
        .stTabs [data-baseweb="tab"] {
            background: transparent !important;
            border: none !important;
            color: #8B949E !important;
            font-weight: 500 !important;
            font-size: 14px !important;
            padding: 10px 16px !important;
            border-bottom: 2px solid transparent !important;
        }
        .stTabs [aria-selected="true"] {
            color: #E6EDF3 !important;
            font-weight: 600 !important;
            border-bottom: 2px solid #26A69A !important;
        }

        /* Botones institucionales */
        div[data-testid="stButton"] > button[kind="primary"] {
            background-color: #2962FF !important;
            border: 1px solid #3B82F6 !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
            border-radius: 8px !important;
            padding: 0.55rem 1.1rem !important;
        }
        div[data-testid="stButton"] > button[kind="primary"]:hover {
            background-color: #1E4ED8 !important;
            border-color: #60A5FA !important;
        }
        div[data-testid="stButton"] > button[kind="secondary"] {
            background-color: #1B2230 !important;
            border: 1px solid #2F374A !important;
            color: #E6EDF3 !important;
            font-weight: 500 !important;
            border-radius: 8px !important;
        }
        div[data-testid="stButton"] > button[kind="secondary"]:hover {
            border-color: #26A69A !important;
            color: #FFFFFF !important;
        }

        /* Inputs y Selectboxes consistentes */
        .stSelectbox label p, .stTextInput label p, .stNumberInput label p, .stSlider label p {
            color: #9CA3AF !important;
            font-size: 12px !important;
            font-weight: 600 !important;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        div[data-testid="stMetric"] {
            background: #161B26;
            border: 1px solid #2A2E39;
            border-radius: 10px;
            padding: 12px 14px;
        }
        div[data-testid="stMetricLabel"] p {
            color: #8B949E !important;
            font-size: 12px !important;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        div[data-testid="stExpander"] {
            background: #161B26;
            border: 1px solid #2A2E39;
            border-radius: 10px;
        }

        /* Bloques educativos (Pestaña Metodología) */
        .inv-edu-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
            gap: 14px;
            margin: 12px 0 20px 0;
        }
        .inv-edu-step {
            background: #161B26;
            border: 1px solid #2A2E39;
            border-top: 3px solid #26A69A;
            border-radius: 10px;
            padding: 16px;
        }
        .inv-edu-num {
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            color: #26A69A;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            margin-bottom: 6px;
        }
        .inv-edu-h {
            font-size: 15px;
            font-weight: 600;
            color: #E6EDF3;
            margin-bottom: 6px;
        }
        .inv-edu-p {
            font-size: 13px;
            color: #9CA3AF;
            line-height: 1.55;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def normalizar_estado_radar(estado_raw: str) -> str:
    """Convierte etiquetas técnicas internas al estándar institucional."""
    txt = str(estado_raw or "").upper()
    if "GATILLO" in txt or "SEÑAL" in txt or "SIGNAL" in txt:
        return "SEÑAL ACTIVA"
    if "PREPARAC" in txt or "VIGILANC" in txt or "SETUP" in txt:
        return "EN VIGILANCIA"
    return "NEUTRO"


def badge_html(texto: str, variante: str = "neutral") -> str:
    """Devuelve una píldora tipográfica limpia (pass, warn, block, info, neutral)."""
    clase = {
        "pass": "inv-pill-pass",
        "warn": "inv-pill-warn",
        "block": "inv-pill-block",
        "info": "inv-pill-info",
    }.get(variante, "inv-pill-neutral")
    return f'<span class="inv-pill {clase}">{texto}</span>'


def render_cabecera_ejecutiva(
    equity: float,
    cupo_usado: int,
    cupo_max: int,
    mercado_abierto: bool,
    ultimo_cierre: str = "Pendiente",
    cuenta_id: str = "",
) -> None:
    """Renderiza la barra superior ejecutiva con telemetría fija."""
    pill_mkt = (
        badge_html("NY ABIERTO", "pass")
        if mercado_abierto
        else badge_html("NY CERRADO", "neutral")
    )
    pill_mode = badge_html("PAPER MODE", "warn")
    cta_txt = f" · Cuenta #{cuenta_id}" if cuenta_id else ""

    st.markdown(
        f"""
        <div class="inv-header">
            <div class="inv-brand-group">
                <div class="inv-logo-mark">⚡</div>
                <div>
                    <div class="inv-title">Inver<span>Sync</span> · Swing Engine</div>
                    <div class="inv-subtitle">US Equities 1D · Gestión de Riesgo Cuantitativa{cta_txt}</div>
                </div>
                {pill_mode}
                {pill_mkt}
            </div>
            <div class="inv-telemetry">
                <div class="inv-tele-chip">
                    <div class="inv-tele-label">Capital (Equity)</div>
                    <div class="inv-tele-val">${equity:,.2f}</div>
                </div>
                <div class="inv-tele-chip">
                    <div class="inv-tele-label">Cupo Activo</div>
                    <div class="inv-tele-val">{cupo_usado} / {cupo_max}</div>
                </div>
                <div class="inv-tele-chip">
                    <div class="inv-tele-label">Último Cierre 1D</div>
                    <div class="inv-tele-val">{ultimo_cierre}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_barra_rr(
    entrada: float,
    stop_loss: float,
    take_profit: float,
    riesgo_usd: float,
    beneficio_usd: float,
    ratio_r: float = 3.0,
) -> None:
    """Renderiza una barra proporcional Riesgo (1R) vs Objetivo (TP) estilo bróker."""
    r_abs = abs(float(riesgo_usd))
    b_abs = abs(float(beneficio_usd))
    if (r_abs + b_abs) > 0:
        pct_riesgo = (r_abs / (r_abs + b_abs)) * 100.0
    elif entrada > stop_loss and take_profit > entrada:
        dist_r = float(entrada) - float(stop_loss)
        dist_b = float(take_profit) - float(entrada)
        pct_riesgo = (dist_r / (dist_r + dist_b)) * 100.0
    else:
        pct_riesgo = 100.0 / (1.0 + max(float(ratio_r), 0.1))

    pct_riesgo = round(min(90.0, max(10.0, pct_riesgo)), 1)
    pct_benef = round(100.0 - pct_riesgo, 1)

    html_rr = (
        '<div class="inv-rr-wrap">'
        '<div class="inv-rr-bar">'
        f'<div class="inv-rr-risk" style="width: {pct_riesgo}%;"></div>'
        f'<div class="inv-rr-reward" style="width: {pct_benef}%;"></div>'
        '</div>'
        '<div class="inv-rr-labels">'
        f'<span style="color:#F87171;"><span style="white-space:nowrap;">SL ${stop_loss:,.2f}</span> '
        f'<span style="opacity:0.82;white-space:nowrap;">(-${r_abs:,.2f})</span></span>'
        f'<span style="color:#8B949E;">{ratio_r:.2f}R</span>'
        f'<span style="color:#34D399;"><span style="white-space:nowrap;">TP ${take_profit:,.2f}</span> '
        f'<span style="opacity:0.82;white-space:nowrap;">(+${b_abs:,.2f})</span></span>'
        '</div>'
        '</div>'
    )
    st.markdown(html_rr, unsafe_allow_html=True)


def aplicar_layout_plotly_oscuro(
    fig: go.Figure,
    altura: int = 430,
    titulo: Optional[str] = None,
) -> go.Figure:
    """Estandariza cualquier gráfico de Plotly al tema Dark Terminal InverSync."""
    layout_kwargs = dict(
        template="plotly_dark",
        paper_bgcolor="#161B26",
        plot_bgcolor="#111622",
        font=dict(family="Inter, sans-serif", color="#D1D5DB", size=12),
        height=altura,
        margin=dict(l=48, r=24, t=42 if titulo else 24, b=36),
        xaxis=dict(gridcolor="rgba(255,255,255,0.05)", zeroline=False),
        yaxis=dict(gridcolor="rgba(255,255,255,0.06)", zeroline=False),
        legend=dict(
            bgcolor="rgba(14,17,23,0.75)",
            bordercolor="#2A2E39",
            borderwidth=1,
            font=dict(size=11),
        ),
        hoverlabel=dict(bgcolor="#0E1117", bordercolor="#26A69A", font=dict(color="#E6EDF3")),
    )
    if titulo:
        layout_kwargs["title"] = dict(text=titulo, font=dict(size=14, color="#E6EDF3"), x=0.01)
    fig.update_layout(**layout_kwargs)
    return fig


def render_pestana_metodologia() -> None:
    """Pestaña educativa institucional: explica el sistema completo al usuario."""
    st.markdown("### Arquitectura del Sistema InverSync Swing")
    st.caption(
        "Guía operativa sobre cómo se seleccionan oportunidades, se audita el riesgo "
        "y se ejecutan órdenes protegidas en gráficos diarios (1D)."
    )

    st.markdown(
        """
        <div class="inv-edu-grid">
            <div class="inv-edu-step">
                <div class="inv-edu-num">Etapa 01 · Universo</div>
                <div class="inv-edu-h">Swingfolio 30 Diversificado</div>
                <div class="inv-edu-p">
                    El radar analiza 30 empresas líquidas de EE. UU. repartidas en 10 sectores
                    (3 por sector) para evitar iliquidez y concentración excesiva.
                </div>
            </div>
            <div class="inv-edu-step">
                <div class="inv-edu-num">Etapa 02 · Lectura 1D</div>
                <div class="inv-edu-h">Señal Activa vs. Vigilancia</div>
                <div class="inv-edu-p">
                    Con velas diarias cerradas, el motor clasifica cada acción en
                    <b>SEÑAL ACTIVA</b>, <b>EN VIGILANCIA</b> o <b>NEUTRO</b> según tendencia y
                    desviación estadística.
                </div>
            </div>
            <div class="inv-edu-step">
                <div class="inv-edu-num">Etapa 03 · Doble Filtro</div>
                <div class="inv-edu-h">Time Machine + Backtest 2A</div>
                <div class="inv-edu-p">
                    Antes de arriesgar capital, se simulan 10,000 escenarios futuros (Monte Carlo)
                    y se audita el desempeño real de esa misma señal durante los últimos 2 años.
                </div>
            </div>
            <div class="inv-edu-step">
                <div class="inv-edu-num">Etapa 04 · Ejecución</div>
                <div class="inv-edu-h">Orden Bracket GTC (1:3)</div>
                <div class="inv-edu-p">
                    Si supera las 10 reglas del portero, se envía una orden con Entrada Limit,
                    Stop Loss y Take Profit vinculados desde el primer segundo en Alpaca.
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_a, col_b = st.columns(2)

    with col_a:
        st.markdown(
            """
            <div class="inv-card inv-card-accent">
                <div class="inv-edu-h">Por qué funciona la asimetría 1:3 (Riesgo / Beneficio)</div>
                <div class="inv-edu-p">
                    El sistema no busca adivinar el futuro ni acertar el 80% de las operaciones.
                    Su ventaja nace de <b>limitar las pérdidas a 1 unidad de riesgo (1R)</b> y
                    dejar correr las ganadoras hasta <b>3 unidades (+3R)</b>.<br><br>
                    <b>Ejemplo sobre 10 operaciones (riesgo fijo de $30 por trade):</b><br>
- 6 operaciones tocan Stop Loss: 6 × (-$30) = <span style="color:#F87171;">-$180</span><br>
- 4 operaciones alcanzan Take Profit: 4 × (+$90) = <span style="color:#34D399;">+$360</span><br>
- Resultado neto: <span style="color:#34D399;"><b>+$180</b></span> ganando apenas el 40% de las veces.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_b:
        st.markdown(
            """
            <div class="inv-card inv-card-accent">
                <div class="inv-edu-h">Cómo leer el Laboratorio (Monte Carlo vs. Backtest 2A)</div>
                <div class="inv-edu-p">
                    <b>1. Time Machine (10,000 simulaciones):</b> Evalúa si la volatilidad y tendencia
                    actuales ofrecen una esperanza matemática positiva frente a tus niveles de SL y TP.<br><br>
                    <b>2. Backtest Histórico (2 años):</b> Revisa cuántas veces ocurrió esa misma señal
                    en ese activo específico durante los últimos 24 meses y si realmente dejó ganancia.<br><br>
                    <b>Regla de oro:</b> Si cualquiera de los dos muestra esperanza negativa o nula,
                    el portero emite <span class="inv-pill inv-pill-block">BLOCK</span> y deshabilita el envío.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("#### Las 10 Reglas del Portero de Riesgo")
    st.markdown(
        """
        <div class="inv-card">
            <div class="inv-ticket-row"><span class="inv-ticket-key">01 · Estado de Cuenta</span><span class="inv-ticket-val">Verifica conexión activa y capital disponible en Paper Mode</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">02 · Coherencia de Niveles</span><span class="inv-ticket-val">Exige Stop Loss &lt; Entrada &lt; Take Profit sin distancias absurdas</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">03 · Ratio Riesgo / Beneficio</span><span class="inv-ticket-val">Valida la meta estándar asimétrica (1:3)</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">04 · Control de Duplicados</span><span class="inv-ticket-val">Impide abrir dos operaciones simultáneas sobre el mismo ticker</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">05 · Cupo Simultáneo</span><span class="inv-ticket-val">Máximo 6 posiciones u órdenes activas al tiempo</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">06 · Límite Sectorial</span><span class="inv-ticket-val">Máximo 2 activos del mismo sector para evitar riesgo correlacionado</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">07 · Tamaño Bracket GTC</span><span class="inv-ticket-val">Calcula acciones enteras respetando el presupuesto de riesgo (ej. 0.30%)</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">08 · Filtro Time Machine</span><span class="inv-ticket-val">Exige ventaja probabilística positiva en 10,000 trayectorias</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">09 · Backtest Histórico (2A)</span><span class="inv-ticket-val">Bloquea patrones que han perdido dinero en los últimos 2 años</span></div>
            <div class="inv-ticket-row"><span class="inv-ticket-key">10 · Control de Gap y Horario</span><span class="inv-ticket-val">Detecta huecos bajistas extremos y alerta cuando NY está cerrado</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("#### Glosario Rápido")
    with st.expander("R (Unidad de Riesgo) y Esperanza Matemática"):
        st.write(
            "**1R** es la pérdida máxima planeada en una operación (por ejemplo, el 0.30% de tu cuenta). "
            "La **Esperanza en R** mide cuánto ganas o pierdes en promedio por cada unidad arriesgada: "
            "una esperanza de `+0.30R` significa que, en el largo plazo, el sistema proyecta ganar 0.30 veces tu riesgo por trade."
        )
    with st.expander("Orden Bracket GTC (Entrada Limit + Stop Loss + Take Profit)"):
        st.write(
            "Es una orden compuesta de tres piezas. Primero busca comprar al precio **Limit** o mejor. "
            "Apenas se ejecuta, Alpaca activa automáticamente dos salidas vinculadas (OCO): si toca el **Take Profit** se cancela el **Stop Loss**, y viceversa. "
            "**GTC** (*Good-Til-Canceled*) mantiene vigente la protección durante varios días sin tener que reingresarla cada mañana."
        )
    with st.expander("Estados del Radar: SEÑAL ACTIVA · EN VIGILANCIA · NEUTRO"):
        st.write(
            "- **SEÑAL ACTIVA:** El activo cumplió las condiciones técnicas del cierre diario y está listo para auditarse en Time Machine.\n"
            "- **EN VIGILANCIA:** Se aproxima a la zona de interés, pero todavía falta confirmación.\n"
            "- **NEUTRO:** Sin configuración técnica relevante en el cierre actual."
        )
    with st.expander("Alcance y Aviso de Riesgo"):
        st.write(
            "Las simulaciones de Monte Carlo y el backtest histórico de 2 años son herramientas estadísticas de control de riesgo y "
            "no garantizan rendimientos futuros. En mercados reales pueden existir *gaps* de apertura o deslizamiento (*slippage*) "
            "que alteren el precio exacto de ejecución del Stop Loss. Opera siempre en **Paper Mode** hasta validar tu consistencia."
        )
