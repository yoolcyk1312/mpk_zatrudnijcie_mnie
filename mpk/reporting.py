"""Czytelny skoroszyt Excel tworzony z plików jednego uruchomienia."""
import csv
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


NAVY = "17365D"
BLUE = "D9EAF7"
PALE = "F3F6F9"
WHITE = "FFFFFF"
GREEN = "E2F0D9"
RED = "FCE4D6"


def read_csv(path):
    """Wczytuje plik CSV z wynikami i zwraca jego wiersze jako słowniki."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=";"))


def autosize(ws, maximum=42):
    """Dopasowuje szerokość kolumn arkusza do zawartości z limitem maksimum."""
    for column in ws.columns:
        letter = get_column_letter(column[0].column)
        width = min(maximum, max(11, max(len(str(cell.value or "")) for cell in column) + 2))
        ws.column_dimensions[letter].width = width


def style_table(ws, header_row, last_row, last_col):
    """Formatuje nagłówki, wiersze, filtrowanie i zamrożenie tabeli."""
    for cell in ws[header_row][:last_col]:
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.font = Font(color=WHITE, bold=True)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 32
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_col)}{last_row}"
    for row in ws.iter_rows(min_row=header_row + 1, max_row=last_row, max_col=last_col):
        for cell in row:
            if cell.row % 2 == 0:
                cell.fill = PatternFill("solid", fgColor=PALE)
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def create_workbook(directory):
    """Tworzy skoroszyt XLSX wyłącznie na podstawie plików danego przebiegu."""
    directory = Path(directory)
    summary = read_csv(directory / "wydajnosc_podsumowanie.csv")
    raw = read_csv(directory / "wydajnosc_surowe.csv")
    transactions = read_csv(directory / "transakcje.csv")
    replication = read_csv(directory / "replikacja.csv")
    method_path = directory / "metodyka.txt"
    plans_path = directory / "plany.txt"

    wb = Workbook()
    ws = wb.active
    ws.title = "Podsumowanie"
    ws.append(["Pomiary wydajności MPK — podsumowanie"])
    ws.merge_cells("A1:L1")
    ws["A1"].font = Font(size=16, bold=True, color=WHITE)
    ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
    ws["A1"].alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 30
    ws.append(["Mediany i statystyki pochodzą z pliku wydajnosc_podsumowanie.csv. B/A porównuje czas B z czasem A dla tego samego testu."])
    ws.merge_cells("A2:L2")
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[2].height = 32

    headings = ["Test", "Węzeł", "Limit", "Wiersze", "Liczba prób", "Mediana [ms]", "Średnia [ms]", "Min [ms]", "Max [ms]", "Odchylenie standardowe [ms]", "B/A", "Opis porównania"]
    ws.append(headings)
    pairs = {}
    pair_counts = {}
    for row in summary:
        if row["Węzeł"] in ("A", "B"):
            pairs[(row["Test"], row["Limit"], row["Węzeł"])] = float(row["Mediana [ms]"])
            pair_counts[(row["Test"], row["Limit"], row["Węzeł"])] = int(row["Wiersze"])
    for row in summary:
        key = (row["Test"], row["Limit"])
        ratio = ""
        note = "Tylko jedna ścieżka pomiaru"
        if (key[0], key[1], "A") in pairs and (key[0], key[1], "B") in pairs:
            if pair_counts[(key[0], key[1], "A")] == pair_counts[(key[0], key[1], "B")]:
                if row["Węzeł"] == "B":
                    ratio = pairs[(key[0], key[1], "B")] / pairs[(key[0], key[1], "A")]
                note = "B przez database link / A lokalnie; liczba rekordów taka sama"
            else:
                note = "Różne rozmiary fragmentów; czasów nie należy dzielić bez normalizacji"
        ws.append([row["Test"], row["Węzeł"], row["Limit"], int(row["Wiersze"]), int(row["Liczba prób"]), float(row["Mediana [ms]"]), float(row["Średnia [ms]"]), float(row["Min [ms]"]), float(row["Max [ms]"]), float(row["Odchylenie standardowe [ms]"],), ratio, note])
    summary_end = ws.max_row
    style_table(ws, 3, summary_end, len(headings))
    for row in ws.iter_rows(min_row=4, max_row=summary_end):
        for idx in range(6, 11):
            row[idx - 1].number_format = "0.000"
        row[10].number_format = "0.0x" if row[10].value != "" else "General"

    chart = BarChart()
    chart.type = "bar"
    chart.style = 10
    chart.title = "Mediana czasu zapytania: A lokalnie i B przez łącze"
    chart.y_axis.title = "Wzorzec zapytania"
    chart.x_axis.title = "Czas [ms], skala logarytmiczna"
    chart.x_axis.scaling.logBase = 10
    chart.height = 7.5
    chart.width = 16
    chart.legend.position = "b"
    data_rows = []
    for row in summary:
        key = (row["Test"], row["Limit"])
        if (row["Węzeł"] == "A" and (key[0], key[1], "B") in pairs
                and pair_counts[(key[0], key[1], "A")] == pair_counts[(key[0], key[1], "B")]):
            data_rows.append((row["Test"], row["Limit"]))
    if data_rows:
        # Ukryta tabela pomocnicza utrzymuje kategorie A i B w tym samym wierszu.
        chart_data = wb.create_sheet("Dane wykresu")
        chart_data.append(["Test", "A lokalnie [ms]", "B przez łącze [ms]"])
        for test, limit in data_rows:
            chart_data.append([f"{test} — {limit}", pairs[(test, limit, "A")], pairs[(test, limit, "B")]])
        data = Reference(chart_data, min_col=2, max_col=3, min_row=1, max_row=chart_data.max_row)
        cats = Reference(chart_data, min_col=1, min_row=2, max_row=chart_data.max_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        for series, color in zip(chart.series, ("4472C4", "ED7D31")):
            series.graphicalProperties.solidFill = color
            series.graphicalProperties.line.solidFill = color
        ws.add_chart(chart, "A14")
        chart_data.sheet_state = "hidden"
    ws.freeze_panes = "A4"
    autosize(ws)

    raw_ws = wb.create_sheet("Próby surowe")
    raw_headers = list(raw[0].keys()) if raw else []
    raw_ws.append(raw_headers)
    for row in raw:
        raw_ws.append([row[k] for k in raw_headers])
    if raw_headers:
        style_table(raw_ws, 1, raw_ws.max_row, len(raw_headers))
        time_col = raw_headers.index("Czas [ms]") + 1
        raw_ws.conditional_formatting.add(f"{get_column_letter(time_col)}2:{get_column_letter(time_col)}{raw_ws.max_row}", DataBarRule(start_type="min", end_type="max", color="5B9BD5", showValue=True))
        warm_col = raw_headers.index("Rozgrzewka") + 1
        for cell in raw_ws.iter_cols(min_col=warm_col, max_col=warm_col, min_row=2, max_row=raw_ws.max_row):
            for value in cell:
                value.value = "TAK" if str(value.value) == "1" else "NIE"
        autosize(raw_ws)

    check_ws = wb.create_sheet("Kontrole")
    check_ws.append(["Kontrola transakcji"])
    check_ws.append(["Operacja", "Węzeł", "Oczekiwane", "Zmierzono", "Wynik"])
    for row in transactions:
        expected = int(row["Oczekiwane"])
        actual = int(row["Zmierzono"])
        check_ws.append([row["Operacja"], row["Węzeł"], expected, actual, "ZGODNE" if expected == actual else "BŁĄD"])
    tx_end = check_ws.max_row
    check_ws.append([])
    check_ws.append(["Kontrola replikacji"])
    rep_head = list(replication[0].keys()) if replication else []
    check_ws.append(rep_head + ["Wynik"])
    for row in replication:
        expected = int(row["Oczekiwane różnice"])
        actual = int(row["Zmierzono"])
        check_ws.append([row[k] for k in rep_head] + ["ZGODNE" if expected == actual else "BŁĄD"])
    for r in (1, 2, tx_end + 2, tx_end + 3):
        for c in check_ws[r]:
            c.fill = PatternFill("solid", fgColor=NAVY if r in (1, tx_end + 2) else BLUE)
            c.font = Font(color=WHITE if r in (1, tx_end + 2) else NAVY, bold=True)
    for row in check_ws.iter_rows(min_row=3):
        for cell in row:
            if cell.value == "ZGODNE":
                cell.fill = PatternFill("solid", fgColor=GREEN)
            elif cell.value == "BŁĄD":
                cell.fill = PatternFill("solid", fgColor=RED)
    autosize(check_ws)

    method_ws = wb.create_sheet("Metodyka")
    method_ws.append(["Metodyka uruchomienia"])
    method_ws["A1"].font = Font(bold=True, color=WHITE, size=14)
    method_ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
    if method_path.exists():
        for line in method_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                method_ws.append([line])
    method_ws.column_dimensions["A"].width = 115
    for row in method_ws.iter_rows():
        row[0].alignment = Alignment(wrap_text=True, vertical="top")
    method_ws.freeze_panes = "A2"

    if plans_path.exists():
        plan_ws = wb.create_sheet("Plany wykonania")
        plan_ws.append(["Plany wykonania zapytań"])
        plan_ws["A1"].font = Font(bold=True, color=WHITE, size=14)
        plan_ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
        for line in plans_path.read_text(encoding="utf-8").splitlines():
            plan_ws.append([line])
        plan_ws.column_dimensions["A"].width = 115
        for row in plan_ws.iter_rows():
            row[0].alignment = Alignment(wrap_text=False, vertical="top")
            row[0].font = Font(name="Consolas", size=9)

    target = directory / "wyniki.xlsx"
    wb.save(target)
    # Sprawdź, czy plik po zapisie otwiera się jako skoroszyt i zachował arkusze.
    reopened = load_workbook(target, read_only=True)
    if "Podsumowanie" not in reopened.sheetnames or "Próby surowe" not in reopened.sheetnames:
        raise RuntimeError("Nie udało się zweryfikować arkuszy skoroszytu wynikowego.")
    reopened.close()
    return target


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Tworzy skoroszyt Excel z katalogu wyników MPK")
    parser.add_argument("directory", type=Path, help="Katalog zawierający CSV i metodyka.txt")
    print(create_workbook(parser.parse_args().directory))
