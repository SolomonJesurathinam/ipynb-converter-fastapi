import io
import json
import nbformat
from fastapi.testclient import TestClient

from app import app, MAX_FILE_SIZE_BYTES

client = TestClient(app)


def _sample_notebook_bytes() -> bytes:
    nb = nbformat.v4.new_notebook(
        metadata={
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        cells=[
            nbformat.v4.new_markdown_cell("# Sales Analysis\n\n## Overview\nSummary paragraph."),
            nbformat.v4.new_code_cell(
                source="x = 42\nprint(x)",
                execution_count=1,
                outputs=[nbformat.v4.new_output(output_type="stream", name="stdout", text="42\n")],
            ),
            nbformat.v4.new_markdown_cell("### Deep Dive\nDetails here."),
        ],
    )
    return nbformat.writes(nb).encode("utf-8")


def test_health_endpoint():
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert "/inspect" in body["endpoints"]


def test_convert_html_and_exclude_flags():
    nb_bytes = _sample_notebook_bytes()
    res = client.post(
        "/convert?template=basic",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert res.status_code == 200
    assert "Sales Analysis" in res.text
    assert "42" in res.text
    assert "highlight" in res.text

    res_no_input = client.post(
        "/convert?template=basic&exclude_input=true",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert res_no_input.status_code == 200
    assert "highlight" not in res_no_input.text


def test_convert_reveal_slides():
    nb_bytes = _sample_notebook_bytes()
    res = client.post(
        "/convert?template=reveal&auto_slides=true",
        files={"file": ("slides.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert res.status_code == 200
    assert "reveal" in res.text.lower()


def test_convert_markdown_and_python():
    nb_bytes = _sample_notebook_bytes()
    md_res = client.post(
        "/convert/markdown",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert md_res.status_code == 200
    assert "# Sales Analysis" in md_res.text

    py_res = client.post(
        "/convert/python",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert py_res.status_code == 200
    assert "x = 42" in py_res.text


def test_strip_outputs():
    nb_bytes = _sample_notebook_bytes()
    res = client.post(
        "/strip-outputs",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert res.status_code == 200
    assert res.headers.get("x-stripped-cells") == "1"
    stripped = res.json()
    code_cell = stripped["cells"][1]
    assert code_cell["outputs"] == []
    assert code_cell["execution_count"] is None


def test_inspect_notebook():
    nb_bytes = _sample_notebook_bytes()
    res = client.post(
        "/inspect",
        files={"file": ("demo.ipynb", io.BytesIO(nb_bytes), "application/json")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["language"] == "python"
    assert data["total_cells"] == 3
    assert data["code_cells"] == 1
    assert data["markdown_cells"] == 2
    assert data["code_lines"] == 2
    assert [h["text"] for h in data["headings"]] == ["Sales Analysis", "Overview", "Deep Dive"]


def test_validation_errors():
    bad_ext = client.post(
        "/convert",
        files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert bad_ext.status_code == 400

    bad_template = client.post(
        "/convert?template=invalid",
        files={"file": ("demo.ipynb", io.BytesIO(_sample_notebook_bytes()), "application/json")},
    )
    assert bad_template.status_code == 400

    oversized = client.post(
        "/inspect",
        files={"file": ("big.ipynb", io.BytesIO(b"a" * (MAX_FILE_SIZE_BYTES + 10)), "application/json")},
    )
    assert oversized.status_code == 413


def test_playground_and_batch_zip_export():
    import zipfile

    pg = client.get("/playground")
    assert pg.status_code == 200
    assert "Playground" in pg.text

    nb_bytes = _sample_notebook_bytes()
    res = client.post(
        "/convert/batch?output_format=markdown",
        files=[
            ("files", ("first.ipynb", io.BytesIO(nb_bytes), "application/json")),
            ("files", ("second.ipynb", io.BytesIO(nb_bytes), "application/json")),
        ],
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = set(zf.namelist())
        assert {"first.md", "second.md", "manifest.json"}.issubset(names)
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["count"] == 2
