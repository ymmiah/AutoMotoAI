"""Streaming big-data helpers: chunked CSV/XLSX, stats, dedupe, group-by,
join, virtual-grid windows, explicit caps, and a measured 100k-row run."""

import time
import tracemalloc
import zipfile

import pytest

from mewlith import bigdata as bd

CSV = (
    "region,product,units,price\n"
    "North,Widget,10,2.5\n"
    "South,Widget,4,2.5\n"
    "North,Gadget,3,10\n"
    "East,Gadget,,10\n"
    "South,Widget,4,2.5\n"
)


def write(tmp_path, name, content, encoding="utf-8"):
    path = tmp_path / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding=encoding)
    return path


def make_xlsx(path, *, doctype=False):
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<sst xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" "
        'count="9" uniqueCount="6">'
        "<si><t>Name</t></si><si><t>City</t></si><si><t>Amount</t></si>"
        "<si><t>José</t></si><si><t>Oslo</t></si><si><t>Active</t></si></sst>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" "
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Second" sheetId="2" r:id="rId2"/></sheets></workbook>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="worksheet" Target="worksheets/sheet2.xml"/>'
        "</Relationships>"
    )
    decl = '<!DOCTYPE worksheet [<!ENTITY x "boom">]>' if doctype else ""
    sheet1 = (
        '<?xml version="1.0" encoding="UTF-8"?>' + decl +
        "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
        '<dimension ref="A1:D4"/><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
        '<c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>5</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2" t="s"><v>4</v></c>'
        '<c r="C2"><v>10.5</v></c><c r="D2" t="b"><v>1</v></c></row>'
        '<row r="3"><c r="A3" t="inlineStr"><is><t>Ana</t></is></c>'
        '<c r="C3"><v>3</v></c></row>'
        '<row r="4"><c r="A4" t="s"><v>3</v></c>'
        '<c r="B4" t="inlineStr"><is><r><t>Ber</t></r><r><t>gen</t></r></is></c>'
        '<c r="C4"><f>1+6</f><v>7</v></c><c r="D4" t="b"><v>0</v></c></row>'
        "</sheetData></worksheet>"
    )
    sheet2 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
        "<sheetData>"
        '<row r="1"><c r="A1" t="inlineStr"><is><t>X</t></is></c></row>'
        '<row r="2"><c r="A2"><v>42</v></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2)
    return path


# ---------------------------------------------------------------- CSV read

def test_csv_rows_chunks_and_header(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    assert bd.csv_header(path) == ["region", "product", "units", "price"]
    rows = list(bd.iter_csv_rows(path))
    assert len(rows) == 5
    assert rows[0] == {"region": "North", "product": "Widget", "units": "10", "price": "2.5"}
    assert rows[3]["units"] == ""
    chunks = list(bd.iter_csv_chunks(path, chunk_size=2))
    assert [len(c) for c in chunks] == [2, 2, 1]
    assert [r for c in chunks for r in c] == rows


def test_csv_sniff_delimiter_and_encodings(tmp_path):
    semi = write(tmp_path, "s.csv", "a;b\n1;2\n")
    assert list(bd.iter_csv_rows(semi)) == [{"a": "1", "b": "2"}]
    tab = write(tmp_path, "t.tsv", "a\tb\n1\t2\n")
    assert list(bd.iter_csv_rows(tab)) == [{"a": "1", "b": "2"}]
    cp = write(tmp_path, "w.csv", "name,city\nJosé,Málaga\n".encode("cp1252"))
    assert bd.sniff_encoding(cp.read_bytes()) == "cp1252"
    assert list(bd.iter_csv_rows(cp))[0]["name"] == "José"
    bom = write(tmp_path, "b.csv", b"\xef\xbb\xbfa,b\n1,2\n")
    assert bd.csv_header(bom) == ["a", "b"]
    utf16 = write(tmp_path, "u.csv", "a,b\n1,2\n".encode("utf-16"))
    assert list(bd.iter_csv_rows(utf16)) == [{"a": "1", "b": "2"}]
    assert bd.sniff_encoding("héllo".encode()) == "utf-8"
    assert bd.sniff_delimiter("a|b|c\n1|2|3\n") == "|"


def test_csv_header_normalisation_and_no_header(tmp_path):
    path = write(tmp_path, "d.csv", "a,,a\n1,2,3\n")
    assert bd.csv_header(path) == ["a", "col_2", "a_2"]
    bare = write(tmp_path, "n.csv", "1,2\n3,4\n")
    rows = list(bd.iter_csv_rows(bare, has_header=False))
    assert rows == [{"col_1": "1", "col_2": "2"}, {"col_1": "3", "col_2": "4"}]
    empty = write(tmp_path, "e.csv", "")
    assert bd.csv_header(empty) == [] and list(bd.iter_csv_rows(empty)) == []


def test_csv_ragged_rows(tmp_path):
    short = write(tmp_path, "short.csv", "a,b,c\n1,2\n")
    assert list(bd.iter_csv_rows(short)) == [{"a": "1", "b": "2", "c": None}]
    wide = write(tmp_path, "wide.csv", "a,b\n1,2,3\n")
    with pytest.raises(bd.BigDataError, match="3 fields"):
        list(bd.iter_csv_rows(wide))


def test_csv_caps_are_explicit(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    with pytest.raises(bd.CapExceededError) as exc:
        list(bd.iter_csv_rows(path, limits=bd.Limits(max_rows=3)))
    assert exc.value.limit == "max_rows" and exc.value.maximum == 3
    with pytest.raises(bd.CapExceededError, match="max_bytes"):
        list(bd.iter_csv_rows(path, limits=bd.Limits(max_bytes=10)))
    with pytest.raises(bd.CapExceededError, match="max_columns"):
        list(bd.iter_csv_rows(path, limits=bd.Limits(max_columns=2)))
    with pytest.raises(bd.CapExceededError, match="max_cell_chars"):
        list(bd.iter_csv_rows(path, limits=bd.Limits(max_cell_chars=3)))
    with pytest.raises(bd.BigDataError, match="no such file"):
        list(bd.iter_csv_rows(tmp_path / "missing.csv"))
    with pytest.raises(bd.BigDataError):
        bd.Limits(max_rows=0)
    with pytest.raises(bd.BigDataError):
        list(bd.iter_csv_chunks(path, chunk_size=0))


# ---------------------------------------------------------------- XLSX read

def test_xlsx_streaming_rows_chunks_sheets(tmp_path):
    path = make_xlsx(tmp_path / "book.xlsx")
    assert bd.xlsx_sheet_names(path) == ["Data", "Second"]
    assert bd.xlsx_header(path) == ["Name", "City", "Amount", "Active"]
    rows = list(bd.iter_xlsx_rows(path))
    assert rows == [
        {"Name": "José", "City": "Oslo", "Amount": "10.5", "Active": "TRUE"},
        {"Name": "Ana", "City": None, "Amount": "3", "Active": None},
        {"Name": "José", "City": "Bergen", "Amount": "7", "Active": "FALSE"},
    ]
    assert [len(c) for c in bd.iter_xlsx_chunks(path, chunk_size=2)] == [2, 1]
    assert list(bd.iter_xlsx_rows(path, sheet="Second")) == [{"X": "42"}]
    assert list(bd.iter_xlsx_rows(path, sheet=1)) == [{"X": "42"}]
    with pytest.raises(bd.BigDataError, match="no sheet named"):
        list(bd.iter_xlsx_rows(path, sheet="Nope"))


@pytest.mark.parametrize("part,root", [
    ("xl/workbook.xml", "workbook"),
    ("xl/sharedStrings.xml", "sst"),
    ("xl/worksheets/sheet1.xml", "worksheet"),
])
def test_utf16_doctype_rejected_in_all_xlsx_parsers(tmp_path, part, root):
    original = make_xlsx(tmp_path / "original.xlsx")
    changed = tmp_path / "utf16-declaration.xlsx"
    # UTF-16 is valid XML, but the legacy ASCII byte guard cannot recognise
    # declarations encoded this way. The parser itself must reject them.
    declaration = f'<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE {root}><{root}/>'.encode("utf-16")
    with zipfile.ZipFile(original) as src, zipfile.ZipFile(changed, "w") as dst:
        for name in src.namelist():
            dst.writestr(name, declaration if name == part else src.read(name))
    with pytest.raises(bd.BigDataError, match="DOCTYPE"):
        list(bd.iter_xlsx_rows(changed))


def test_xlsx_caps_and_hostile_input(tmp_path):
    path = make_xlsx(tmp_path / "book.xlsx")
    with pytest.raises(bd.CapExceededError, match="max_rows"):
        list(bd.iter_xlsx_rows(path, limits=bd.Limits(max_rows=2)))
    with pytest.raises(bd.CapExceededError, match="max_shared_strings"):
        list(bd.iter_xlsx_rows(path, limits=bd.Limits(max_shared_strings=3)))
    with pytest.raises(bd.CapExceededError, match="max_bytes"):
        list(bd.iter_xlsx_rows(path, limits=bd.Limits(max_bytes=100)))
    evil = make_xlsx(tmp_path / "evil.xlsx", doctype=True)
    with pytest.raises(bd.BigDataError, match="DOCTYPE"):
        list(bd.iter_xlsx_rows(evil))
    not_zip = write(tmp_path, "fake.xlsx", "not a zip")
    with pytest.raises(bd.BigDataError, match="not a valid XLSX"):
        list(bd.iter_xlsx_rows(not_zip))


# ---------------------------------------------------------------- stats

def test_column_stats_csv(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    stats = bd.stats_csv(path, top_k=2)
    assert stats["rows"] == 5
    units = stats["columns"]["units"]
    assert units["count"] == 4 and units["null_count"] == 1
    assert units["distinct"] == 3  # 10, 4, 3
    assert units["min"] == 3.0 and units["max"] == 10.0
    assert units["sum"] == 21.0 and units["mean"] == pytest.approx(5.25)
    assert units["top"][0] == {"value": "4", "count": 2}
    region = stats["columns"]["region"]
    assert region["min"] == "East" and region["max"] == "South"  # lexical
    assert region["mean"] is None and region["numeric_count"] == 0
    assert region["top"] == [{"value": "North", "count": 2},
                              {"value": "South", "count": 2}]


def test_column_stats_null_spellings_and_xlsx(tmp_path):
    rows = [{"v": "1"}, {"v": "NULL"}, {"v": "n/a"}, {"v": "3"}, {"v": "nan"}]
    stats = bd.column_stats(iter(rows), null_values=("", "NULL", "N/A"))
    col = stats["columns"]["v"]
    assert col["null_count"] == 2 and col["count"] == 3
    assert col["numeric_count"] == 2 and col["non_numeric_count"] == 1  # 'nan' is text
    assert col["mean"] == 2.0 and col["numeric_min"] == 1.0
    book = make_xlsx(tmp_path / "book.xlsx")
    xstats = bd.stats_xlsx(book)
    assert xstats["rows"] == 3
    assert xstats["columns"]["Amount"]["mean"] == pytest.approx((10.5 + 3 + 7) / 3)
    assert xstats["columns"]["City"]["null_count"] == 1


def test_column_stats_caps(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    with pytest.raises(bd.CapExceededError, match="max_distinct"):
        bd.stats_csv(path, limits=bd.Limits(max_distinct=2))
    with pytest.raises(bd.CapExceededError, match="max_memory_bytes"):
        bd.stats_csv(path, limits=bd.Limits(max_memory_bytes=100))


# ---------------------------------------------------------------- dedupe

def test_dedupe_rows_and_csv(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    unique = list(bd.dedupe_rows(bd.iter_csv_rows(path)))
    assert len(unique) == 4  # the repeated South/Widget row drops out
    by_product = list(bd.dedupe_rows(bd.iter_csv_rows(path), key_columns=["product"]))
    assert [r["region"] for r in by_product] == ["North", "North"]  # Widget, Gadget
    with pytest.raises(bd.BigDataError, match="not in row"):
        list(bd.dedupe_rows(iter([{"a": "1"}]), key_columns=["b"]))
    with pytest.raises(bd.CapExceededError, match="max_hash_entries"):
        list(bd.dedupe_rows(bd.iter_csv_rows(path), limits=bd.Limits(max_hash_entries=2)))

    out = tmp_path / "out.csv"
    summary = bd.dedupe_csv(path, out)
    assert summary == {"rows_in": 5, "rows_out": 4, "duplicates_removed": 1}
    assert len(list(bd.iter_csv_rows(out))) == 4
    with pytest.raises(bd.BigDataError, match="differ"):
        bd.dedupe_csv(path, path)


# ---------------------------------------------------------------- group-by

def test_groupby_summary(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    result = bd.groupby_csv(path, ["product"],
                            {"units": ["count", "sum", "mean", "min", "max"]})
    assert result == [
        {"product": "Gadget", "count": 2, "units_count": 1, "units_sum": 3.0,
         "units_mean": 3.0, "units_min": 3.0, "units_max": 3.0},
        {"product": "Widget", "count": 3, "units_count": 3, "units_sum": 18.0,
         "units_mean": 6.0, "units_min": 4.0, "units_max": 10.0},
    ]
    with pytest.raises(bd.BigDataError, match="unknown aggregate"):
        bd.groupby_summary(iter([]), ["x"], {"y": ["median"]})
    with pytest.raises(bd.CapExceededError, match="max_groups"):
        bd.groupby_csv(path, ["region"], limits=bd.Limits(max_groups=2))


# ---------------------------------------------------------------- join

def test_join_inner_left_and_many_to_many(tmp_path):
    left = write(tmp_path, "left.csv",
                 "id,name,dept\n1,Ana,Eng\n2,Ben,Ops\n3,Cid,Eng\n,Dee,Ops\n")
    right = write(tmp_path, "right.csv",
                  "id,city,name\n2,Oslo,x\n2,Bergen,y\n4,Rome,z\n,Nowhere,w\n")
    inner = bd.join_csvs(left, right, on="id")
    assert inner["output_rows"] == 2  # id=2 twice; null keys never match
    assert inner["left_rows"] == 4 and inner["right_rows"] == 4
    assert inner["hash_side"] in ("left", "right")
    assert [r["city"] for r in inner["rows"]] == ["Oslo", "Bergen"]
    assert inner["rows"][0]["name"] == "Ben"
    assert inner["rows"][0]["name_right"] == "x"  # collision suffixed

    left_join = list(bd.iter_join_csvs(left, right, on="id", how="left"))
    assert len(left_join) == 5  # Ana, Ben x2, Cid, Dee
    unmatched = [r for r in left_join if r["city"] is None]
    assert [r["name"] for r in unmatched] == ["Ana", "Cid", "Dee"]

    out = tmp_path / "joined.csv"
    summary = bd.join_csvs(left, right, out, on="id", how="left")
    assert summary["output_rows"] == 5 and "rows" not in summary
    assert bd.csv_header(out) == ["id", "name", "dept", "city", "name_right"]
    assert len(list(bd.iter_csv_rows(out))) == 5


def test_join_hashes_smaller_side_and_caps(tmp_path):
    big = write(tmp_path, "big.csv",
                "id,v\n" + "".join(f"{i},value-{i}-padding-padding\n" for i in range(200)))
    small = write(tmp_path, "small.csv", "id,w\n7,seven\n")
    summary = bd.join_csvs(big, small, on="id")
    assert summary["hash_side"] == "right" and summary["hash_rows"] == 1
    assert summary["rows"] == [{"id": "7", "v": "value-7-padding-padding", "w": "seven"}]
    flipped = bd.join_csvs(small, big, on="id")
    assert flipped["hash_side"] == "left"
    assert flipped["rows"][0]["v"] == "value-7-padding-padding"

    # A left join hashes the right file even when it is the big one;
    # the hash-side cap then fails loudly instead of loading it.
    with pytest.raises(bd.CapExceededError, match="max_join_rows"):
        list(bd.iter_join_csvs(small, big, on="id", how="left",
                               limits=bd.Limits(max_join_rows=10)))
    with pytest.raises(bd.BigDataError, match="not in left header"):
        bd.join_csvs(big, small, on="nope")
    with pytest.raises(bd.BigDataError, match="how must be"):
        bd.join_csvs(big, small, on="id", how="outer")


def test_join_different_key_names(tmp_path):
    left = write(tmp_path, "l.csv", "user_id,name\n1,Ana\n")
    right = write(tmp_path, "r.csv", "uid,city\n1,Oslo\n")
    summary = bd.join_csvs(left, right, left_on="user_id", right_on="uid")
    assert summary["rows"] == [
        {"user_id": "1", "name": "Ana", "uid": "1", "city": "Oslo"}]


# ---------------------------------------------------------------- windows

def test_virtual_grid_windows(tmp_path):
    path = write(tmp_path, "a.csv", CSV)
    page = bd.csv_window(path, offset=1, limit=2)
    assert page["header"] == ["region", "product", "units", "price"]
    assert [r["region"] for r in page["rows"]] == ["South", "North"]
    assert page["has_more"] is True and page["total_rows"] is None
    last = bd.csv_window(path, offset=4, limit=2)
    assert last["returned"] == 1 and last["has_more"] is False
    assert last["total_rows"] == 5
    beyond = bd.csv_window(path, offset=99, limit=2)
    assert beyond["rows"] == [] and beyond["total_rows"] == 5
    counted = bd.csv_window(path, offset=0, limit=2, count_total=True)
    assert counted["total_rows"] == 5 and counted["has_more"] is True

    book = make_xlsx(tmp_path / "book.xlsx")
    xpage = bd.xlsx_window(book, offset=1, limit=1)
    assert xpage["rows"][0]["Name"] == "Ana" and xpage["has_more"] is True

    generic = bd.window_rows(iter([{"a": str(i)} for i in range(10)]), offset=8, limit=5)
    assert generic["returned"] == 2 and generic["total_rows"] == 10
    with pytest.raises(bd.CapExceededError, match="max_window"):
        bd.csv_window(path, limit=bd.Limits().max_window + 1)
    with pytest.raises(bd.BigDataError):
        bd.csv_window(path, offset=-1)


# ---------------------------------------------------------------- measured

def test_measured_100k_rows_stats_and_dedupe(tmp_path):
    """100k rows: stats + dedupe must stream (bounded memory, sane time).

    Every 10th row repeats its predecessor, so 90k rows are unique.
    """
    path = tmp_path / "big.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("id,category,value\n")
        for i in range(100_000):
            j = i - 1 if i % 10 == 9 else i
            fh.write(f"{j},cat{(j // 10) % 10},{j % 997}\n")

    # Time untraced (tracemalloc inflates wall time several-fold), then
    # repeat under tracemalloc for an honest peak-memory figure.
    started = time.perf_counter()
    stats = bd.stats_csv(path)
    summary = bd.dedupe_csv(path, tmp_path / "big_unique.csv")
    elapsed = time.perf_counter() - started
    tracemalloc.start()
    bd.stats_csv(path)
    bd.dedupe_csv(path, tmp_path / "big_unique2.csv")
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"\n100k rows stats+dedupe: {elapsed:.2f}s untraced, "
          f"peak traced memory {peak / 2**20:.1f} MiB")

    assert stats["rows"] == 100_000
    assert stats["columns"]["id"]["distinct"] == 90_000
    assert stats["columns"]["category"]["distinct"] == 10
    assert stats["columns"]["value"]["null_count"] == 0
    assert summary == {"rows_in": 100_000, "rows_out": 90_000,
                       "duplicates_removed": 10_000}
    # Streaming proof: peak stays far below holding 100k dict rows, and
    # the whole pass is comfortably interactive-scale. Bounds are loose
    # so slow CI machines do not flake.
    assert peak < 128 * 2**20
    assert elapsed < 15
