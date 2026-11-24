"""
PortWatch: Chokepoint-Tagesdaten laden und erste Exploration.

Ausfuehren:  pip install requests pandas matplotlib
             python portwatch_download.py

Ergebnis:    chokepoints_daily_<datum>.csv  (Rohdaten, Download-Datum im Namen!)
             chokepoints_overview.png       (Transits ausgewaehlter Engstellen)
             Konsolenausgabe mit Zeitraum, Luecken und Kennzahlen
"""
import datetime as dt
import time
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import requests

URL = ("https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/"
       "Daily_Chokepoints_Data/FeatureServer/0/query")
PAGE = 1000  # API liefert max. ~1000 Datensaetze pro Abruf -> paginieren

# Pfade relativ zum Projektordner (Script liegt in bachelorarbeit/src/)
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "portwatch"
FIG_DIR = ROOT / "results" / "figures"


def fetch_all() -> pd.DataFrame:
    rows, offset = [], 0
    while True:
        params = {
            "where": "1=1",
            "outFields": "*",
            "orderByFields": "ObjectId",
            "resultOffset": offset,
            "resultRecordCount": PAGE,
            "f": "json",
        }
        r = requests.get(URL, params=params, timeout=60)
        r.raise_for_status()
        feats = r.json().get("features", [])
        if not feats:
            break
        rows.extend(f["attributes"] for f in feats)
        offset += len(feats)
        print(f"  {offset} Datensaetze geladen ...", end="\r")
        time.sleep(0.2)
    print()
    return pd.DataFrame(rows)


def main():
    print("Lade Chokepoint-Daten von PortWatch ...")
    df = fetch_all()

    # Datum: kommt als Epoch-Millisekunden
    df["date"] = pd.to_datetime(df["date"], unit="ms").dt.normalize()
    df = df.sort_values(["portname", "date"])

    stamp = dt.date.today().isoformat()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out = RAW_DIR / f"chokepoints_daily_{stamp}.csv"
    df.to_csv(out, index=False)
    print(f"Gespeichert: {out}  ({len(df):,} Zeilen)\n")

    # --- Machbarkeits-Check -------------------------------------------------
    print("Spalten:", list(df.columns), "\n")
    summary = df.groupby("portname").agg(
        start=("date", "min"),
        ende=("date", "max"),
        tage=("date", "nunique"),
        transits_mittel=("n_total", "mean"),
    )
    full = (summary["ende"] - summary["start"]).dt.days + 1
    summary["fehlende_tage"] = full - summary["tage"]
    print(summary.sort_values("transits_mittel", ascending=False).round(1))

    # --- Plot ausgewaehlter Engstellen (7-Tage-Mittel) ---------------------
    keys = ["Suez", "Bab el-Mandeb", "Cape of Good Hope", "Hormuz", "Panama", "Malacca"]
    fig, ax = plt.subplots(figsize=(12, 6))
    for k in keys:
        sub = df[df["portname"].str.contains(k, case=False)]
        if sub.empty:
            continue
        s = sub.set_index("date")["n_total"].rolling(7).mean()
        ax.plot(s.index, s.values, label=sub["portname"].iloc[0])
    ax.set_title("Taegliche Transits (7-Tage-Mittel), IMF PortWatch")
    ax.set_ylabel("Schiffe pro Tag")
    ax.legend()
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig_path = FIG_DIR / "chokepoints_overview.png"
    fig.savefig(fig_path, dpi=150)
    print(f"\nGrafik gespeichert: {fig_path}")


if __name__ == "__main__":
    main()
