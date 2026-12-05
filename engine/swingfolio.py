import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd
import requests
import yfinance as yf


# Equipo base de 30 acciones líquidas de EE. UU. (10 sectores x 3 empresas)
SWINGFOLIO_BASE: Dict[str, List[str]] = {
    "Semiconductores y Hardware": ["NVDA", "AAPL", "INTC"],
    "Software y Nube": ["MSFT", "ORCL", "CRM"],
    "Comunicación Digital": ["GOOGL", "META", "NFLX"],
    "Consumo Discrecional": ["AMZN", "TSLA", "MCD"],
    "Consumo Básico": ["WMT", "PG", "KO"],
    "Financiero": ["JPM", "BAC", "V"],
    "Salud": ["UNH", "LLY", "JNJ"],
    "Energía": ["XOM", "CVX", "COP"],
    "Industriales": ["CAT", "GE", "HON"],
    "Materiales e Infraestructura": ["FCX", "NEE", "AMT"],
}


def obtener_catalogo_swingfolio() -> List[Dict[str, str]]:
    """Devuelve la lista plana de los 30 jugadores con su sector asignado."""
    catalogo: List[Dict[str, str]] = []
    for sector, tickers in SWINGFOLIO_BASE.items():
        for tk in tickers:
            catalogo.append({"ticker": tk, "sector": sector})
    return catalogo


def obtener_mapa_sectores() -> Dict[str, str]:
    """Mapea cada ticker a su sector para auditar diversificación."""
    return {item["ticker"]: item["sector"] for item in obtener_catalogo_swingfolio()}


def obtener_tickers_base() -> List[str]:
    """Retorna la lista ordenada de los 30 tickers del Swingfolio."""
    return [item["ticker"] for item in obtener_catalogo_swingfolio()]


def _obtener_credenciales_alpaca(
    api_key: Optional[str] = None,
    secret_key: Optional[str] = None,
) -> Tuple[str, str]:
    """Lee credenciales de Alpaca desde argumentos, entorno o Streamlit Secrets."""
    ak = (api_key or os.environ.get("ALPACA_API_KEY", "")).strip()
    sk = (secret_key or os.environ.get("ALPACA_SECRET_KEY", "")).strip()
    if ak and sk:
        return ak, sk
    try:
        import streamlit as st

        if "alpaca" in st.secrets:
            ak = str(st.secrets["alpaca"].get("api_key", ak)).strip()
            sk = str(st.secrets["alpaca"].get("secret_key", sk)).strip()
    except Exception:
        pass
    return ak, sk


def _normalizar_df_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Limpia y estandariza un DataFrame diario a columnas OHLCV numéricas."""
    if df is None or df.empty:
        return pd.DataFrame()

    copia = df.copy()
    if isinstance(copia.columns, pd.MultiIndex):
        copia.columns = [col[0] for col in copia.columns]

    requeridas = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in copia.columns for col in requeridas):
        return pd.DataFrame()

    copia = copia[requeridas].dropna(subset=["Open", "High", "Low", "Close"])
    copia = copia[copia["Close"] > 0]
    copia.index = pd.to_datetime(copia.index).tz_localize(None).normalize()
    copia = copia[~copia.index.duplicated(keep="last")]
    return copia.sort_index()


def _descargar_alpaca_1d(
    limpios: List[str],
    dias_hist: int,
    api_key: str,
    secret_key: str,
) -> Tuple[Dict[str, pd.DataFrame], str]:
    """Descarga velas 1D ajustadas desde Alpaca Market Data v2 con paginación."""
    if not api_key or not secret_key or not limpios:
        return {}, "none"

    ahora_utc = datetime.now(timezone.utc)
    start_iso = (ahora_utc - timedelta(days=dias_hist)).strftime("%Y-%m-%dT00:00:00Z")
    # Margen de 20 min para habilitar datos históricos SIP en cuentas Paper gratuitas
    end_iso = (ahora_utc - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")

    url = "https://data.alpaca.markets/v2/stocks/bars"
    headers = {
        "APCA-API-KEY-ID": api_key,
        "APCA-API-SECRET-KEY": secret_key,
        "Accept": "application/json",
    }

    for feed in ("sip", "iex"):
        acumulado: Dict[str, List[Dict[str, Any]]] = {}
        page_token: Optional[str] = None
        exito_feed = True

        for _ in range(15):
            params: Dict[str, Any] = {
                "symbols": ",".join(limpios),
                "timeframe": "1Day",
                "start": start_iso,
                "end": end_iso,
                "adjustment": "all",
                "feed": feed,
                "limit": 10000,
            }
            if page_token:
                params["page_token"] = page_token

            try:
                resp = requests.get(url, headers=headers, params=params, timeout=15)
                if resp.status_code in (401, 403):
                    exito_feed = False
                    break
                resp.raise_for_status()
                payload = resp.json()
            except Exception:
                exito_feed = False
                break

            bars_map = payload.get("bars") or {}
            for tk, lista in bars_map.items():
                if lista:
                    acumulado.setdefault(tk.upper(), []).extend(lista)

            page_token = payload.get("next_page_token")
            if not page_token:
                break

        if exito_feed and acumulado:
            datos_alp: Dict[str, pd.DataFrame] = {}
            for tk, barras in acumulado.items():
                df_tk = pd.DataFrame(
                    {
                        "Open": [float(b["o"]) for b in barras],
                        "High": [float(b["h"]) for b in barras],
                        "Low": [float(b["l"]) for b in barras],
                        "Close": [float(b["c"]) for b in barras],
                        "Volume": [float(b["v"]) for b in barras],
                    },
                    index=pd.to_datetime([str(b["t"])[:10] for b in barras]),
                )
                df_tk = df_tk[~df_tk.index.duplicated(keep="last")].sort_index()
                df_tk = df_tk[df_tk["Close"] > 0]
                if len(df_tk) >= 60:
                    datos_alp[tk] = df_tk
            if datos_alp:
                return datos_alp, feed

    return {}, "none"


def _descargar_yfinance_1d(limpios: List[str], dias_hist: int) -> Dict[str, pd.DataFrame]:
    """Descarga velas 1D vía Yahoo Finance usando fechas explícitas de inicio y fin."""
    ahora_utc = datetime.now(timezone.utc)
    start_str = (ahora_utc - timedelta(days=dias_hist)).strftime("%Y-%m-%d")
    end_str = (ahora_utc + timedelta(days=2)).strftime("%Y-%m-%d")

    datos_yf: Dict[str, pd.DataFrame] = {}
    try:
        raw = yf.download(
            tickers=limpios,
            start=start_str,
            end=end_str,
            interval="1d",
            group_by="ticker",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception:
        return {}

    if raw is None or raw.empty:
        return {}

    if len(limpios) == 1:
        tk = limpios[0]
        df_tk = _normalizar_df_ohlcv(raw)
        if len(df_tk) >= 60:
            datos_yf[tk] = df_tk
        return datos_yf

    niveles = (
        set(raw.columns.get_level_values(0))
        if isinstance(raw.columns, pd.MultiIndex)
        else set()
    )
    for tk in limpios:
        if tk in niveles:
            df_tk = _normalizar_df_ohlcv(raw[tk])
            if len(df_tk) >= 60:
                datos_yf[tk] = df_tk
    return datos_yf


def descargar_velas_1d(
    tickers: List[str],
    periodo: str = "2y",
    api_key: Optional[str] = None,
    secret_key: Optional[str] = None,
) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """
    Combina Alpaca Market Data v2 y Yahoo Finance, conservando por cada ticker
    la serie válida que tenga la vela diaria más reciente.
    """
    limpios = sorted({tk.strip().upper() for tk in tickers if tk and tk.strip()})
    if not limpios:
        return {}, []

    dias_hist = 750 if periodo == "2y" else 400
    ak, sk = _obtener_credenciales_alpaca(api_key, secret_key)

    datos_alp, feed_alp = _descargar_alpaca_1d(limpios, dias_hist, ak, sk)
    datos_yf = _descargar_yfinance_1d(limpios, dias_hist)

    datos_finales: Dict[str, pd.DataFrame] = {}
    fallidos: List[str] = []

    for tk in limpios:
        df_a = datos_alp.get(tk)
        df_y = datos_yf.get(tk)

        if df_a is not None and df_y is not None:
            fecha_a = df_a.index[-1]
            fecha_y = df_y.index[-1]
            if fecha_a > fecha_y:
                datos_finales[tk] = df_a
            elif fecha_y > fecha_a:
                datos_finales[tk] = df_y
            else:
                datos_finales[tk] = df_a if feed_alp == "sip" else df_y
        elif df_a is not None:
            datos_finales[tk] = df_a
        elif df_y is not None:
            datos_finales[tk] = df_y
        else:
            fallidos.append(tk)

    return datos_finales, fallidos


def calcular_liquidez_20d(df_1d: pd.DataFrame) -> Dict[str, float]:
    """Calcula volumen promedio de acciones y volumen en dólares de los últimos 20 días."""
    ventana = df_1d.tail(20)
    vol_prom = float(ventana["Volume"].mean())
    vol_usd_prom = float((ventana["Close"] * ventana["Volume"]).mean())
    return {
        "volumen_prom_20d": round(vol_prom, 0),
        "volumen_usd_20d": round(vol_usd_prom, 2),
    }
