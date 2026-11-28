"""A better edition stands in for a poorer copy of the same thing.

What must hold:
  * a copy named in ``<library>/replaced.tsv`` is left off the shelves and out
    of searches while its better edition is in the library — and only then;
  * nothing is deleted or moved: the old copy still opens, says where the
    better edition is, and is back the moment the line (or the edition) goes;
  * it is not "below the owner's cut" and is never counted as that;
  * the edition that stands in is on the shelf whatever the cut says.

Everything here is made up; no test touches the real library folder.
"""
import json
import os
import time
import zipfile

import pytest

fitz = pytest.importorskip("fitz")        # PyMuPDF: the library's document reader

SCAN = "stuff/Packs/fm-99-1-field-water.pdf"
EBOOK = "vault/Doctrine/FM 99-1 Field Water.epub"
OTHER = "stuff/Packs/Camp Cookery.pdf"
WATER = ("A solar still draws drinkable water out of damp ground with a sheet of clear plastic. "
         "Dig the pit in a sunny hollow, set the cup in the middle and weigh the sheet with a pebble. ") * 6


@pytest.fixture
def lib(tmp_path, monkeypatch):
    from services.library import catalogue, config, files, manuals, shelves

    monkeypatch.setattr(config, "library_dir", lambda: tmp_path)
    monkeypatch.setattr(config, "enabled", lambda: True)
    monkeypatch.setattr(config, "kiwix_public_url", lambda: "https://library.example:8443")
    monkeypatch.setattr("services.library.kiwix.available", lambda force=False: False)
    monkeypatch.setattr("services.library.kiwix.book_titles", lambda: {})
    monkeypatch.setattr("services.library.kiwix.list_books", lambda force=False: [])
    shelves.reset_cache()
    yield type("Lib", (), {"root": tmp_path, "shelves": shelves, "catalogue": catalogue, "files": files, "manuals": manuals,
                           "config": config})
    shelves.reset_cache()


def _age(path, seconds=3600):
    then = time.time() - seconds
    os.utime(path, (then, then))


def _pdf(path, pages, title=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(72, 72, 520, 760), text, fontsize=11)
    doc.set_metadata({"title": title})
    doc.save(str(path))
    doc.close()
    _age(path)


def _epub(path, title, chapters):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:'
                   'opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(chapters)))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        z.writestr("content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
                   'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f"<dc:title>{title}</dc:title><dc:identifier id=\"id\">x-1</dc:identifier><dc:language>en</dc:language>"
                   f"</metadata><manifest>{items}</manifest><spine>{spine}</spine></package>")
        for i, (heading, text) in enumerate(chapters):
            z.writestr(f"c{i}.xhtml", '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                       f"<head><title>{heading}</title></head><body><h1>{heading}</h1><p>{text}</p></body></html>")
    _age(path)


def _library(lib):
    """A scanned manual, its clean e-book, and a book that has nothing to do with either."""
    _pdf(lib.root / SCAN, [WATER, WATER], title="FM 99-1 Field Water (scan)")
    _epub(lib.root / EBOOK, "FM 99-1 Field Water", [("Water", WATER), ("More water", WATER)])
    _pdf(lib.root / OTHER, ["Bannock is flour, fat and water baked on a hot stone beside the fire. " * 12], title="Camp Cookery")
    summary = lib.files.scan(workers=1)
    assert summary["new"] == 3 and summary["failed"] == 0
    lib.catalogue.build()


def _list(lib, *lines):
    path = lib.root / "replaced.tsv"
    if lines:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif path.exists():
        path.unlink()
    return lib.catalogue.build()


def _found(lib, query="solar still plastic"):
    return sorted({hit["entry"] for hit in lib.manuals.search(query, count=8)})


def _on_shelves(lib, everything=False):
    return sorted(item["key"] for item in lib.catalogue.items(everything=everything, limit=200)["items"])


def test_a_scan_gives_way_to_its_clean_ebook(lib):
    _library(lib)
    assert _found(lib) == sorted([SCAN, EBOOK]) and _on_shelves(lib) == sorted([SCAN, EBOOK, OTHER])

    summary = _list(lib, f"aegis-files\t{SCAN}\taegis-files\t{EBOOK}\tthe same manual as an e-book")
    assert summary["replaced"] == 1
    assert _found(lib) == [EBOOK]                                              # searched once, as the e-book
    assert _on_shelves(lib) == sorted([EBOOK, OTHER])                          # listed once
    assert [item["key"] for item in lib.catalogue.find("field water")] == [EBOOK]
    assert lib.catalogue.place_for("aegis-files", SCAN)["kept"] is False       # a hit inside it is dropped by library_search
    assert lib.catalogue.place_for("aegis-files", EBOOK)["kept"] is True
    # it is not "below the cut", and asking for everything does not list the same manual twice
    assert lib.catalogue.hidden_under() == 0 and _on_shelves(lib, everything=True) == sorted([EBOOK, OTHER])
    assert sum(lib.catalogue.counts().values()) == 2 == sum(lib.catalogue.counts(everything=True).values())

    # nothing is gone: the scan is still in the index and on disk, and each knows about the other
    assert (lib.root / SCAN).is_file() and lib.manuals.document("aegis-files", SCAN)["pages"] == 2
    better = lib.catalogue.better_edition("aegis-files", SCAN)
    assert better["key"] == EBOOK and better["title"] == "FM 99-1 Field Water" and better["why"] == "the same manual as an e-book"
    assert better["url"].startswith("/api/reference/files/vault/Doctrine/FM%2099-1")
    assert [copy["key"] for copy in lib.catalogue.stands_in_for("aegis-files", EBOOK)] == [SCAN]
    assert lib.catalogue.better_edition("aegis-files", EBOOK) is None and lib.catalogue.stands_in_for("aegis-files", OTHER) == []
    listed = lib.catalogue.replaced_list()
    assert (listed["total"], listed["waiting"]) == (1, 0)
    assert listed["items"][0]["copy"]["key"] == SCAN and listed["items"][0]["edition"]["key"] == EBOOK
    assert lib.catalogue.replaced_list(query="cookery")["items"] == []


def test_the_old_copy_is_back_when_the_line_or_the_edition_goes(lib):
    _library(lib)
    line = f"aegis-files\t{SCAN}\taegis-files\t{EBOOK}\tthe same manual as an e-book"
    _list(lib, line)
    assert _found(lib) == [EBOOK]

    _list(lib)                                                                 # the file is deleted: everything as before
    assert _found(lib) == sorted([SCAN, EBOOK]) and _on_shelves(lib) == sorted([SCAN, EBOOK, OTHER])
    assert lib.catalogue.better_edition("aegis-files", SCAN) is None

    _list(lib, line)
    (lib.root / EBOOK).unlink()                                                # the e-book is taken away
    assert lib.files.scan(workers=1)["removed"] == 1
    summary = lib.catalogue.build()
    assert summary["replaced"] == 0 and lib.catalogue.replaced_list()["waiting"] == 1
    assert _found(lib) == [SCAN] and _on_shelves(lib) == sorted([SCAN, OTHER])
    assert lib.catalogue.place_for("aegis-files", SCAN)["kept"] is True


def test_the_list_is_forgiving_and_a_copy_never_stands_in_for_itself(lib):
    _library(lib)
    summary = _list(
        lib,
        "# a note",
        "",
        "only\tthree\tcolumns",
        f"aegis-files\t{SCAN}\taegis-files\t{SCAN}\titself",                       # dropped
        f"aegis-files\t{OTHER}\taegis-files\tnot/in/the/library.epub\tnothing there",   # waits: its edition is not here
        f"aegis-files\t{SCAN}\taegis-files\t{EBOOK}",                              # no reason given: fine
    )
    assert summary["replaced"] == 1 and lib.catalogue.replaced_list()["waiting"] == 1
    assert _on_shelves(lib) == sorted([EBOOK, OTHER])
    rows = lib.catalogue.read_replaced()
    assert [(row["key"], row["by_key"], row["why"]) for row in rows] == [(OTHER, "not/in/the/library.epub", "nothing there"), (SCAN, EBOOK, "")]

    # written back sorted, whole, and without what could not be a line
    assert lib.catalogue.write_replaced(rows + [{"book": "aegis-files", "key": "a\tb", "by_book": "x", "by_key": "y"},
                                                {"book": "", "key": "k", "by_book": "x", "by_key": "y"}]) == 2
    assert lib.catalogue.read_replaced() == rows
    assert (lib.root / "replaced.tsv").read_text(encoding="utf-8").startswith("# Copies a better edition stands in for.")

    # an edition that itself gives way stands in for nothing
    _list(lib, f"aegis-files\t{SCAN}\taegis-files\t{EBOOK}", f"aegis-files\t{EBOOK}\taegis-files\t{OTHER}")
    assert _on_shelves(lib) == sorted([SCAN, OTHER])


def test_the_edition_that_stands_in_is_on_the_shelf_whatever_the_cut_says(lib):
    _library(lib)
    conn = lib.manuals.connect()
    book = "gutenberg_en_lcc-t_2026-11a"
    lib.catalogue.put(conn, book, "4242", "Field Water, a Treatise", "History/Modern (1750-1914)", source="catalogue", rating=12)
    conn.commit()
    conn.close()
    (lib.root / "shelves.json").write_text(json.dumps({"min_rating": 880, "keep_per_shelf": 0}))
    lib.shelves.reset_cache()

    conn = lib.manuals.connect()
    assert lib.catalogue.apply_cut(conn) == {"min_rating": 880.0, "kept": 3, "hidden": 1}     # the little-read book is below the cut
    conn.close()
    (lib.root / "replaced.tsv").write_text(f"aegis-files\t{SCAN}\t{book}\t4242\tProject Gutenberg's proof-read text\n", encoding="utf-8")
    conn = lib.manuals.connect()
    assert lib.catalogue.apply_cut(conn) == {"min_rating": 880.0, "kept": 3, "hidden": 0}     # it stands in: on the shelf; the scan gives way
    conn.close()
    assert lib.catalogue.place_for(book, "index/book_4242")["kept"] is True
    better = lib.catalogue.better_edition("aegis-files", SCAN)
    assert better["title"] == "Field Water, a Treatise" and better["url"].endswith(f"/content/{book}/index/book_4242")
    assert [copy["key"] for copy in lib.catalogue.stands_in_for(book, "index/book_4242")] == [SCAN]

    # filing the scan somewhere else by hand does not bring it back on the shelves
    lib.catalogue.refile("aegis-files", SCAN, "Survival/Water")
    assert lib.catalogue.place_for("aegis-files", SCAN)["kept"] is False


def test_the_reader_points_each_way(lib):
    from services.reader import shelf

    _library(lib)
    _list(lib, f"aegis-files\t{SCAN}\taegis-files\t{EBOOK}\tthe same manual as an e-book")
    old = shelf._editions("aegis-files", SCAN)
    assert old["copies"] == [] and old["better"] == {
        "title": "FM 99-1 Field Water", "link": "/read?b=aegis-files&p=vault/Doctrine/FM%2099-1%20Field%20Water.epub"}
    new = shelf._editions("aegis-files", EBOOK)
    assert new["better"] is None and [copy["link"] for copy in new["copies"]] == ["/read?b=aegis-files&p=stuff/Packs/fm-99-1-field-water.pdf"]
    assert shelf._editions("aegis-files", OTHER) == {"better": None, "copies": []}


def test_an_index_from_before_this_still_searches(lib):
    _library(lib)
    conn = lib.manuals.connect()
    conn.execute("DROP TABLE replaced")
    conn.commit()
    conn.close()
    assert _found(lib) == sorted([SCAN, EBOOK])                                # read-only: no table, no filter, no error
    assert lib.catalogue.better_edition("aegis-files", SCAN) is None and lib.catalogue.replaced_list()["total"] == 0


# ── what came with it: titles, and a collection kept for browsing ──────────

@pytest.mark.parametrize("given, title", [
    ("A Study of Assassination (scan) — A Study of Assassination (scan)", "A Study of Assassination (scan)"),
    ("AIR FORCE INTEREST IN GUERRILLA WARFARE DOCTRINE, TECHNIQUES, CAPABILITIES AND L — Air Force Interest in Guerrilla "
     "Warfare Doctrine, Techniques, Capabilities and Limitations",
     "Air Force Interest in Guerrilla Warfare Doctrine, Techniques, Capabilities and Limitations"),
    ("ATP 3-50.21 — Survival", "ATP 3-50.21 — Survival"),                       # a number and a name: both stay
    ("Survival — A Field Guide", "Survival — A Field Guide"),
    ("&lt;SANITIZED&gt; REPORT ON THE RIVER CROSSING", "<SANITIZED> REPORT ON THE RIVER CROSSING"),
    ("Knots &amp; Splices", "Knots & Splices"),
    ("FM 3-05.70 — FM 3-05.70 Survival 2002", "FM 3-05.70 Survival 2002"),
    ("FM 3-05.70", "whatever"),                                                 # a number alone is not a title: the name is
    ("CIA-RDP96-00788R001700340002-6", "whatever"),
])
def test_a_title_is_said_once_and_without_entities(lib, given, title):
    assert lib.files.tidy_title(given, "", "whatever.epub") == title


def test_a_collection_kept_for_browsing_is_not_searched_as_articles(lib, monkeypatch):
    from services.library import search

    assert lib.shelves.browse_only("field-manual-vault_eng_2026-11") is False
    (lib.root / "shelves.json").write_text(json.dumps({"browse_only": ["field-manual-vault_eng"]}))
    lib.shelves.reset_cache()
    assert lib.shelves.browse_only("field-manual-vault_eng_2026-11") and lib.shelves.browse_only("field-manual-vault_eng")
    assert not lib.shelves.browse_only("wikipedia_en_all_maxi_2026-08") and not lib.shelves.browse_only("")

    asked = []
    books = [{"id": "field-manual-vault_eng_2026-11", "title": "Field Manual Vault"}, {"id": "wikipedia_en_all_maxi_2026-08", "title": "Wikipedia"}]
    monkeypatch.setattr("services.library.kiwix.list_books", lambda force=False: books)
    monkeypatch.setattr("services.library.kiwix.search", lambda pattern, count=8, books=None: asked.append(books) or [])
    search._article_hits("solar still", 4)
    assert asked and all(listed == ["wikipedia_en_all_maxi_2026-08"] for listed in asked)


def test_a_name_with_a_number_and_a_word_is_a_title_not_a_code(lib):
    assert not lib.files.is_code_name("ATP 3-50.21 (2018-09) SURVIVAL.epub") and not lib.files.is_code("FM 3-05.70 (2002-05) Survival")
    assert not lib.files.is_code_name("TM 11-2019 (1944-08) Test Set I-49.epub") and not lib.files.is_code_name("FM 100-1 (1981-08) The Army.epub")
    assert lib.files.is_code_name("2410.18089v1.pdf") and lib.files.is_code_name("cia-rdp96-00788r001700340002-6.pdf")
    assert lib.files.is_code_name("DOC-0041988-A.pdf") and lib.files.is_code("104-10332-10023")
    # so its own title is kept as it is, without the name tacked on
    assert lib.files.tidy_title("ATP 3-50.21 — Survival", "", "x/ATP 3-50.21 (2018-09) SURVIVAL.epub") == "ATP 3-50.21 — Survival"
    assert lib.files.tidy_title("Interim Report", "", "x/104-10332-10023.pdf") == "Interim Report (104-10332-10023)"


def test_a_second_copy_takes_over_when_the_first_is_deleted(lib):
    """Two files with the same bytes are kept once. Delete the one that was kept and the other is in the library."""
    words = ["A tarp shelter needs a ridge line, four pegs and a slope for the rain to run off. " * 10]
    _pdf(lib.root / "stuff/Shelters.pdf", words, title="Tarp Shelters")
    (lib.root / "stuff/Copies").mkdir(parents=True)
    (lib.root / "stuff/Copies/Shelters again.pdf").write_bytes((lib.root / "stuff/Shelters.pdf").read_bytes())
    (lib.root / "stuff/Copies/Shelters a third time.pdf").write_bytes((lib.root / "stuff/Shelters.pdf").read_bytes())
    for name in ("Shelters again.pdf", "Shelters a third time.pdf"):
        _age(lib.root / "stuff/Copies" / name)
    first = lib.files.scan(workers=1)
    kept = _found(lib, "tarp ridge line pegs")
    assert (first["new"], first["same"]) == (1, 2) and len(kept) == 1               # three files, one in the library

    (lib.root / kept[0]).unlink()
    again = lib.files.scan(workers=1)
    assert (again["removed"], again["new"], again["same"]) == (1, 1, 1)             # one copy takes its place, the other is its second copy
    now = _found(lib, "tarp ridge line pegs")
    assert len(now) == 1 and now[0] != kept[0] and (lib.root / now[0]).is_file()
    settled = lib.files.scan(workers=1)
    assert (settled["new"], settled["same"], settled["removed"], settled["unchanged"]) == (0, 0, 0, 2)
