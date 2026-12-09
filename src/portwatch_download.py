"""
PortWatch: alle drei Datensaetze herunterladen und kurz pruefen.

Ausfuehren (im Projektordner, virtuelles Environment aktiv):
    python src/portwatch_download.py

Ergebnis in data/raw/portwatch/<abrufdatum>/:
    Daily_Chokepoints_Data.csv   Meerengen, taeglich
    Container_Metrics.csv        Containerhaefen, monatlich, breites Format
    Daily_Ports_Data.csv         Haefen, taeglich
    abruf_info.txt               Abrufzeit, Zeilen und Zeitraum je Datensatz
und results/figures/chokepoints_overview.png

Die CSV-Dateien sind die unveraenderten Rohdaten. Jeder Abruf bekommt einen
eigenen Ordner mit Datum. So bleiben alte Datenstaende erhalten und
Revisionen lassen sich spaeter vergleichen.
"""
import datetime as dt
import time
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import requests

BASE = ("https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services/"
        "{}/FeatureServer/0/query")
PAGE = 1000     # API liefert max. 1000 Datensaetze pro Abruf -> seitenweise
PAUSE = 0.2     # Sekunden zwischen zwei Abrufen, die API begrenzt Abrufe pro Minute
VERSUCHE = 3    # bei Netzwerkfehlern so oft neu versuchen

# Datensatz -> Name der Datumsspalte. Reihenfolge: die kleinen zuerst.
DATENSAETZE = {
    "Daily_Chokepoints_Data": "date",
    "Container_Metrics": "date_in",
    "Daily_Ports_Data": "date",
}

# Haefen: None = alle Haefen weltweit. Das sind bis zu rund 6 Mio. Zeilen,
# der Download dauert entsprechend lange (eher Stunden als Minuten).
# Nur Europa, z. B.:
# PORTS_LAENDER = ["NLD", "BEL", "DEU", "FRA", "ESP", "ITA", "GBR", "POL",
#                  "DNK", "SWE", "NOR", "FIN", "PRT", "GRC"]
PORTS_LAENDER = None

# Meerengen fuer die Uebersichtsgrafik (Teil des Namens genuegt)
PLOT_MEERENGEN = ["Suez", "Bab el-Mandeb", "Good Hope", "Gibraltar",
                  "Dover", "Bosporus", "Oresund"]

# Pfade relativ zum Projektordner (Script liegt in bachelorarbeit/src/)
ROOT = Path(__file__).resolve().parent.parent
STAMP = dt.date.today().isoformat()
RAW_DIR = ROOT / "data" / "raw" / "portwatch" / STAMP
FIG_DIR = ROOT / "results" / "figures"


# --- Download ------------------------------------------------------------

def hole_seite(url: str, params: dict) -> list:
    """Eine Seite abrufen, bei Fehlern mit wachsender Wartezeit neu versuchen."""
    for versuch in range(1, VERSUCHE + 1):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            daten = r.json()
            # ArcGIS meldet Fehler oft mit Status 200 und einem "error"-Feld
            if "error" in daten:
                raise RuntimeError(daten["error"])
            return daten.get("features", [])
        except (requests.RequestException, RuntimeError, ValueError) as fehler:
            if versuch == VERSUCHE:
                raise
            warten = 10 * versuch
            print(f"\n  Fehler: {fehler}. Neuer Versuch in {warten} s ...")
            time.sleep(warten)
    return []


def lade_als_csv(datensatz: str, ziel: Path, where: str = "1=1") -> int:
    """Datensatz seitenweise laden und jede Seite sofort an die CSV anhaengen.

    Spart Arbeitsspeicher (Daily_Ports_Data ist gross). Waehrend des Downloads
    heisst die Datei *.csv.part, erst am Ende wird sie umbenannt. Liegt also
    eine .part-Datei herum, ist der Download abgebrochen.
    """
    url = BASE.format(datensatz)
    teil = ziel.with_name(ziel.name + ".part")
    teil.unlink(missing_ok=True)

    offset, spalten = 0, None
    while True:
        params = {
            "where": where,
            "outFields": "*",
            "orderByFields": "ObjectId",
            "resultOffset": offset,
            "resultRecordCount": PAGE,
            "returnGeometry": "false",
            "f": "json",
        }
        feats = hole_seite(url, params)
        if not feats:
            break
        seite = pd.DataFrame([f["attributes"] for f in feats])
        if spalten is None:
            spalten = list(seite.columns)
        seite = seite.reindex(columns=spalten)  # gleiche Spaltenreihenfolge
        seite.to_csv(teil, mode="a", header=(offset == 0), index=False)
        offset += len(feats)
        print(f"  {datensatz}: {offset:,} Zeilen ...", end="\r")
        time.sleep(PAUSE)
    print()

    if offset == 0:
        raise RuntimeError(f"{datensatz}: keine Daten erhalten")
    teil.replace(ziel)
    return offset


# --- Pruefung ------------------------------------------------------------

def parse_datum(spalte: pd.Series) -> pd.Series:
    """Datum einlesen, egal in welchem Format PortWatch es liefert.

    Bis Ende November 2026 kam das Datum als Epoch-Millisekunden
    (z. B. 1546300800000), seit Anfang Dezember als Text ("2019-01-01").
    """
    if pd.api.types.is_numeric_dtype(spalte):
        return pd.to_datetime(spalte, unit="ms").dt.normalize()
    return pd.to_datetime(spalte)


def pruefe_tagesdaten(df: pd.DataFrame, menge: str, titel: str) -> None:
    """Zeitraum, Luecken und Mittelwert je Hafen bzw. Meerenge ausgeben."""
    summary = df.groupby(["portid", "portname"]).agg(
        start=("date", "min"),
        ende=("date", "max"),
        tage=("date", "nunique"),
        mittel=(menge, "mean"),
    )
    voll = (summary["ende"] - summary["start"]).dt.days + 1
    summary["fehlende_tage"] = voll - summary["tage"]

    print(f"\n--- {titel} ---")
    print(f"{len(summary):,} Eintraege, davon {(summary['fehlende_tage'] > 0).sum():,} "
          f"mit fehlenden Tagen")
    print(summary.sort_values("mittel", ascending=False).head(30).round(1))


def plot_meerengen(df: pd.DataFrame) -> Path:
    fig, ax = plt.subplots(figsize=(12, 6))
    for teilname in PLOT_MEERENGEN:
        sub = df[df["portname"].str.contains(teilname, case=False)]
        if sub.empty:
            print(f"  Hinweis: keine Meerenge mit '{teilname}' im Namen gefunden")
            continue
        s = sub.set_index("date").sort_index()["n_total"].rolling("7D").mean()
        ax.plot(s.index, s.values, label=sub["portname"].iloc[0])
    ax.set_title("Taegliche Durchfahrten (7-Tage-Mittel), IMF PortWatch")
    ax.set_ylabel("Schiffe pro Tag")
    ax.legend()
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    pfad = FIG_DIR / "chokepoints_overview.png"
    fig.savefig(pfad, dpi=150)
    plt.close(fig)
    return pfad


# --- Ablauf --------------------------------------------------------------

def main():
    pd.set_option("display.max_columns", None)  # alle Spalten zeigen
    pd.set_option("display.width", 200)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    info = [f"Abruf: {dt.datetime.now():%Y-%m-%d %H:%M}",
            f"Haefen-Filter: {PORTS_LAENDER or 'alle'}"]

    # 1. Herunterladen. Rohdaten unveraendert speichern, bevor irgendetwas
    #    umgerechnet wird.
    for name, datumsspalte in DATENSAETZE.items():
        where = "1=1"
        if name == "Daily_Ports_Data" and PORTS_LAENDER:
            liste = ",".join(f"'{land}'" for land in PORTS_LAENDER)
            where = f"ISO3 IN ({liste})"

        print(f"\nLade {name} ...")
        ziel = RAW_DIR / f"{name}.csv"
        zeilen = lade_als_csv(name, ziel, where)

        # Zeitraum nur aus der Datumsspalte bestimmen (spart Speicher)
        datum = parse_datum(pd.read_csv(ziel, usecols=[datumsspalte])[datumsspalte])
        zeile = (f"{name}: {zeilen:,} Zeilen, "
                 f"{datum.min():%Y-%m-%d} bis {datum.max():%Y-%m-%d}")
        print("  " + zeile)
        info.append(zeile)

    (RAW_DIR / "abruf_info.txt").write_text("\n".join(info) + "\n", encoding="utf-8")
    print(f"\nGespeichert in: {RAW_DIR}")

    # 2. Kurz pruefen
    choke = pd.read_csv(RAW_DIR / "Daily_Chokepoints_Data.csv")
    choke["date"] = parse_datum(choke["date"])
    pruefe_tagesdaten(choke, "n_total", "Meerengen (Mittel = Durchfahrten pro Tag)")

    ports = pd.read_csv(RAW_DIR / "Daily_Ports_Data.csv",
                        usecols=["portid", "portname", "date", "portcalls"])
    ports["date"] = parse_datum(ports["date"])
    pruefe_tagesdaten(ports, "portcalls", "Haefen, Top 30 (Mittel = Anlaeufe pro Tag)")

    container = pd.read_csv(RAW_DIR / "Container_Metrics.csv")
    hafen_spalten = [s for s in container.columns if s.startswith("port")]
    print("\n--- Container_Metrics ---")
    print(f"{len(hafen_spalten)} Containerhaefen, Kennzahlen: "
          f"{sorted(container['metric'].unique())}")

    pfad = plot_meerengen(choke)
    print(f"\nGrafik gespeichert: {pfad}")


if __name__ == "__main__":
    main()
