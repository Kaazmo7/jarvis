"""Create chart workbooks from bounded data in approved desktop tasks."""
from pathlib import Path
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrRef
from openpyxl.styles import Font, PatternFill


def path_for(home: Path, identifier: UUID) -> Path:
    return home / "computer-workbooks" / f"{identifier}.xlsx"


def create(path: Path, args, sources=()) -> None:
    charts = {"bar": BarChart, "line": LineChart, "pie": PieChart}
    chart = charts[args.chart]()
    if args.chart == "pie" and (any(row.value < 0 for row in args.rows) or not any(row.value for row in args.rows)):
        raise ValueError("A pie chart needs nonnegative values and at least one positive value.")

    book = Workbook()
    sheet = book.active
    sheet.title = "Chart data"
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["A"].width = 36
    sheet.column_dimensions["B"].width = 22
    sheet.append([args.category_label, args.value_label])
    for cell in sheet[1]:
        cell.data_type = "s"
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="234D5A")
    for row in args.rows:
        sheet.append([row.label, row.value])
        sheet.cell(sheet.max_row, 1).data_type = "s"
        if args.percent:
            sheet.cell(sheet.max_row, 2).number_format = "0.0%"
    last = sheet.max_row
    if args.source:
        sheet.cell(last + 2, 1, "Source")
        sheet.cell(last + 3, 1, args.source).data_type = "s"
    for offset, source in enumerate(sources, last + 5):
        sheet.cell(offset, 1, f"[{source['source_id']}] {source['title']}").data_type = "s"
        sheet.cell(offset, 2, source["url"]).data_type = "s"

    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=last), titles_from_data=True)
    categories = Reference(sheet, min_col=1, min_row=2, max_row=last)
    chart.series[0].cat = AxDataSource(strRef=StrRef(f=str(categories)))
    chart.title = args.title
    chart.width, chart.height = 23, 14
    if args.chart != "pie":
        chart.legend = None
        chart.y_axis.title = args.value_label
        if args.percent:
            chart.y_axis.numFmt = "0%"
    if args.chart == "bar":
        chart.type = "bar"
    sheet.add_chart(chart, "D2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        book.save(output)


def verify(path: Path, args, sources=()) -> dict:
    book = load_workbook(path)
    try:
        sheet = book["Chart data"]
        last = len(args.rows) + 1
        values = list(sheet.iter_rows(min_row=2, max_row=last, max_col=2, values_only=True))
        if values != [(row.label, row.value) for row in args.rows] or any(
            sheet.cell(row, 1).data_type != "s" for row in range(2, last + 1)
        ):
            raise ValueError("The saved workbook data differs from the requested chart data.")
        if args.percent and any(sheet.cell(row, 2).number_format != "0.0%" for row in range(2, last + 1)):
            raise ValueError("The numeric values are missing their percentage format.")
        headers = [sheet["A1"].value, sheet["B1"].value]
        if headers != [args.category_label, args.value_label]:
            raise ValueError("The saved worksheet is missing the requested labels.")
        if len(sheet._charts) != 1 or len(sheet._charts[0].series) != 1:
            raise ValueError("The saved workbook is missing the expected chart or data series.")
        chart = sheet._charts[0]
        title = "".join(run.t for paragraph in chart.title.tx.rich.p for run in paragraph.r)
        expected = {"bar": BarChart, "line": LineChart, "pie": PieChart}[args.chart]
        if not isinstance(chart, expected) or title != args.title:
            raise ValueError("The saved chart title or type differs from the requested chart.")
        series = chart.series[0]
        if (series.cat.strRef.f != str(Reference(sheet, min_col=1, min_row=2, max_row=last))
                or series.val.numRef.f != str(Reference(sheet, min_col=2, min_row=2, max_row=last))):
            raise ValueError("The saved chart ranges do not match the worksheet data.")
        if args.source and sheet.cell(last + 3, 1).value != args.source:
            raise ValueError("The source note is missing from the workbook.")
        if any(sheet.cell(offset, 2).value != source["url"] for offset, source in enumerate(sources, last + 5)):
            raise ValueError("The saved workbook is missing an opened source link.")
        return {"title": title, "headers": headers, "rows": values,
                "percent": args.percent, "chart": args.chart, "source_note": args.source}
    finally:
        book.close()
