"""data/ klasöründeki CSV dosyalarından data.js üretir. Çalıştırma: python csv_to_js.py"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
TABLES = ["cpu", "gpu", "motherboard", "ram", "storage", "psu"]
NUMBERS = {"score", "power", "watt", "speed", "core_count", "thread_count", "vram",
           "ram_slots", "max_ram_speed_mhz", "m2_slots", "space", "size",
           "modules", "module_gb"}
# cpu.csv içinde supported_ram yoksa soketten çıkarılır
SOCKET_RAM = {
    "AM5": "DDR5", "LGA 1851": "DDR5",
    "LGA 1700": "DDR4,DDR5",
    "LGA 1151": "DDR3,DDR4",
    "LGA 1200": "DDR4", "AM4": "DDR4", "TRX40": "DDR4", "X399": "DDR4",
    "AM3": "DDR2,DDR3",
}


def convert(column, value):
    value = (value or "").strip()
    if value in ("", "N/A"):
        return None
    if column in NUMBERS:
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if number.is_integer() else number
    return value


def read_table(name):
    with open(DATA / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        return [{k: convert(k, v) for k, v in row.items()} for row in csv.DictReader(f)]


def main():
    dataset = {name: read_table(name) for name in TABLES}
    for cpu in dataset["cpu"]:
        if not cpu.get("supported_ram"):
            cpu["supported_ram"] = SOCKET_RAM.get(cpu["socket"])
            if cpu["supported_ram"] is None:
                print(f"Uyarı: bilinmeyen soket {cpu['socket']} ({cpu['name']})")
    text = json.dumps(dataset, ensure_ascii=False, separators=(",", ":"))
    (ROOT / "data.js").write_text(f"const dataset = {text};\n", encoding="utf-8")
    print(", ".join(f"{k}: {len(v)}" for k, v in dataset.items()))


if __name__ == "__main__":
    main()
