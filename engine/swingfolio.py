from typing import Dict, List, Tuple
import pandas as pd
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
    copia.index = pd.to_datetime(copia.index).tz_localize(None)
    return copia.sort_index()


def descargar_velas_1d(
    tickers: List[str],
    periodo: str = "2y",
) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """Descarga velas diarias (1D) en lote vía Yahoo Finance y separa los tickers válidos."""
    limpios = sorted({tk.strip().upper() for tk in tickers if tk and tk.strip()})
    if not limpios:
        return {}, []

    datos: Dict[str, pd.DataFrame] = {}
    fallidos: List[str] = []

    raw = yf.download(
        tickers=limpios,
        period=periodo,
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=True,
    )

    if raw is None or raw.empty:
        return {}, limpios

    if len(limpios) == 1:
        tk = limpios[0]
        df_tk = _normalizar_df_ohlcv(raw)
        if len(df_tk) >= 60:
            datos[tk] = df_tk
        else:
            fallidos.append(tk)
        return datos, fallidos

    niveles_disponibles = set(raw.columns.get_level_values(0)) if isinstance(raw.columns, pd.MultiIndex) else set()
    for tk in limpios:
        if tk in niveles_disponibles:
            df_tk = _normalizar_df_ohlcv(raw[tk])
            if len(df_tk) >= 60:
                datos[tk] = df_tk
            else:
                fallidos.append(tk)
        else:
            fallidos.append(tk)

    return datos, fallidos


def calcular_liquidez_20d(df_1d: pd.DataFrame) -> Dict[str, float]:
    """Calcula volumen promedio de acciones y volumen en dólares de los últimos 20 días."""
    ventana = df_1d.tail(20)
    vol_prom = float(ventana["Volume"].mean())
    vol_usd_prom = float((ventana["Close"] * ventana["Volume"]).mean())
    return {
        "volumen_prom_20d": round(vol_prom, 0),
        "volumen_usd_20d": round(vol_usd_prom, 2),
    }
