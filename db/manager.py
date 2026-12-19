import os
from pathlib import Path

import pandas as pd
import yaml
from sqlalchemy import create_engine, text


BASE_DIR = Path(__file__).resolve().parent.parent  
CONFIG_PATH = BASE_DIR / "config" / "config.yaml"

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f)

DB_CONF = CONFIG["database"]["sqlite"]


def get_engine():
    """
    Membuat koneksi engine SQLAlchemy ke SQLite.
    Konfigurasi diambil dari config/config.yaml.
    """
    db_file = BASE_DIR / "data" / DB_CONF["file_name"]
    db_file.parent.mkdir(parents=True, exist_ok=True)
    connection_str = f"sqlite:///{db_file}"
    engine = create_engine(connection_str)
    print(f"Menggunakan SQLite: {db_file}")
    return engine


def create_table_if_not_exists(table_name: str | None = None) -> None:
    """
    Membuat tabel fact_sampah_harian jika belum ada di database SQLite.
    Nama tabel default diambil dari config.yaml (database.sqlite.table_name).
    """
    if table_name is None:
        table_name = DB_CONF["table_name"]

    engine = get_engine()

    create_query = text(
        f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tanggal DATE,
            kecamatan VARCHAR(100),
            volume FLOAT,
            jumlah_trip INT,
            sumber_data VARCHAR(50),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    with engine.begin() as conn:
        conn.execute(create_query)
        print(f"Tabel '{table_name}' siap digunakan.")


def load_to_database(df: pd.DataFrame, table_name: str | None = None) -> None:
    """
    Fungsi utama LOAD: Memasukkan DataFrame ke database SQLite.

    Idempoten: baris lama dari sumber_data yang sama dihapus dulu dalam satu
    transaksi, sehingga menjalankan ETL berkali-kali tidak menggandakan data.
    """
    if df.empty:
        print("Data kosong, tidak ada yang disimpan.")
        return

    if table_name is None:
        table_name = DB_CONF["table_name"]

    engine = get_engine()

    try:
        print(f"Menyimpan {len(df)} baris ke tabel '{table_name}'...")

        with engine.begin() as conn:
            if "sumber_data" in df.columns:
                for source in df["sumber_data"].dropna().unique():
                    conn.execute(
                        text(f"DELETE FROM {table_name} WHERE sumber_data = :src"),
                        {"src": source},
                    )
            df.to_sql(table_name, conn, if_exists="append", index=False)

        print(f"SUKSES: Data berhasil masuk ke SQLite.")

    except Exception as e:
        print(f"ERROR Database: {e}")


def build_monthly_trend(
    source: str = "DKI Jakarta",
    fact_table: str | None = None,
    trend_table: str | None = None,
    csv_path: Path | None = None,
) -> pd.DataFrame:
    """
    Membangun tabel agregat bulanan per wilayah dari tabel fakta, untuk dashboard.
    Ditulis ulang (replace) setiap kali ETL berjalan, dan opsional diekspor ke CSV.
    """
    fact_table = fact_table or DB_CONF["table_name"]
    trend_table = trend_table or DB_CONF.get("trend_table", "v_jakarta_trend_bulanan")
    engine = get_engine()

    df = pd.read_sql(
        text(f"SELECT tanggal, kecamatan, volume, jumlah_trip FROM {fact_table} WHERE sumber_data = :src"),
        engine,
        params={"src": source},
    )
    if df.empty:
        print(f"Tidak ada data '{source}' untuk diagregasi.")
        return df

    df["bulan_tahun"] = pd.to_datetime(df["tanggal"]).dt.to_period("M").dt.to_timestamp()
    trend = (
        df.groupby(["bulan_tahun", "kecamatan"], as_index=False)
        .agg(total_volume_bulanan=("volume", "sum"), total_trip_bulanan=("jumlah_trip", "sum"))
        .sort_values(["bulan_tahun", "kecamatan"])
    )
    trend["total_volume_bulanan"] = trend["total_volume_bulanan"].round(2)
    trend["bulan_tahun"] = trend["bulan_tahun"].dt.strftime("%Y-%m-%d %H:%M:%S")

    trend.to_sql(trend_table, engine, if_exists="replace", index=False)
    print(f"Tabel tren bulanan '{trend_table}' dibangun ulang: {len(trend)} baris.")

    if csv_path is not None:
        trend.to_csv(csv_path, index=False)
        print(f"Ekspor CSV: {csv_path}")
    return trend


# Alias untuk backward compatibility
load_to_postgres = load_to_database

