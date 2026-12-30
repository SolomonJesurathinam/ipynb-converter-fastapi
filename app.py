from fastapi import FastAPI, UploadFile, File, HTTPException, Query
from fastapi.responses import HTMLResponse, PlainTextResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
import io
import json
import zipfile
from typing import List
import nbformat
from nbconvert import HTMLExporter, SlidesExporter, MarkdownExporter, PythonExporter
import logging
import os

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

MAX_FILE_SIZE_MB = int(os.environ.get("MAX_FILE_SIZE_MB", "25"))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

VALID_TEMPLATES = {"lab", "classic", "basic", "reveal"}

# Initialize FastAPI App
app = FastAPI(
    title="Jupyter Notebook Converter & Inspector API",
    description=(
        "High-performance, pure-Python API to convert Jupyter Notebooks (.ipynb) "
        "to HTML, Reveal.js slides, Markdown, Python scripts, or stripped notebooks completely in-memory."
    ),
    version="2.5.0",
)

# Enable CORS (Allows cross-origin access from any mobile app, web app, or frontend client)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Health"])
@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint for monitoring and cloud hosting platforms."""
    return {
        "status": "healthy",
        "version": app.version,
        "service": "Jupyter Notebook Converter & Inspector API (Pure Python)",
        "max_file_size_mb": MAX_FILE_SIZE_MB,
        "endpoints": [
            "/playground",
            "/convert",
            "/convert/markdown",
            "/convert/python",
            "/convert/batch",
            "/strip-outputs",
            "/inspect",
        ],
        "docs_url": "/docs",
    }


def _read_and_parse_notebook(file: UploadFile) -> nbformat.NotebookNode:
    """Validate filename, enforce size limit, and parse uploaded .ipynb in-memory."""
    filename = file.filename or ""
    if not filename.lower().endswith(".ipynb"):
        logger.warning(f"Rejected upload with invalid extension: {filename!r}")
        raise HTTPException(
            status_code=400,
            detail="Invalid file extension. Only '.ipynb' files are supported.",
        )

    file_bytes = file.file.read(MAX_FILE_SIZE_BYTES + 1)
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        logger.warning(f"Rejected oversized upload ({filename}): > {MAX_FILE_SIZE_MB} MB")
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size of {MAX_FILE_SIZE_MB} MB.",
        )

    try:
        notebook_content = file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        logger.exception("Encoding error while reading notebook file.")
        raise HTTPException(
            status_code=400,
            detail="Could not decode file as UTF-8. Please verify it is a valid text file.",
        )

    try:
        return nbformat.reads(notebook_content, as_version=4)
    except Exception as e:
        logger.exception("Jupyter Notebook parsing error.")
        raise HTTPException(
            status_code=400,
            detail=f"Failed to parse notebook JSON: {str(e)}",
        )


def auto_assign_slide_types(notebook, log=logger):
    """Automatically assign Reveal.js slide boundaries when notebook lacks slideshow metadata."""
    has_slide_metadata = False
    for cell in notebook.cells:
        if "slideshow" in cell.metadata and cell.metadata.slideshow.get("slide_type"):
            if cell.metadata.slideshow["slide_type"] not in ("-", ""):
                has_slide_metadata = True
                break

    if has_slide_metadata:
        log.info("Notebook already contains slideshow metadata. Respecting existing slide settings.")
        return notebook

    log.info("Notebook lacks slideshow metadata. Dynamically assigning slide structure...")

    new_cells = []
    first_slide_created = False
    current_slide_weight = 0
    WEIGHT_LIMIT = 20
    last_header_text = "Continuation"

    for cell in notebook.cells:
        if cell.cell_type == "markdown":
            lines = cell.source.strip().splitlines()
            first_line = lines[0].strip() if lines else ""
            if first_line.startswith(("# ", "## ", "### ")):
                last_header_text = first_line.lstrip("#").strip()

        if first_slide_created and current_slide_weight >= WEIGHT_LIMIT:
            continuation_cell = nbformat.v4.new_markdown_cell(
                source=f"### {last_header_text} (Continued)"
            )
            continuation_cell.metadata.slideshow = {"slide_type": "slide"}
            new_cells.append(continuation_cell)
            current_slide_weight = 0

        slide_type = "-"
        if cell.cell_type == "markdown":
            lines = cell.source.strip().splitlines()
            first_line = lines[0].strip() if lines else ""

            if first_line.startswith(("# ", "## ")):
                slide_type = "slide"
            elif first_line.startswith("### "):
                slide_type = "subslide" if first_slide_created else "slide"
            else:
                slide_type = "slide" if not first_slide_created else "fragment"
        elif cell.cell_type == "code":
            slide_type = "slide" if not first_slide_created else "-"

        cell.metadata.slideshow = {"slide_type": slide_type}

        if slide_type in ("slide", "subslide"):
            first_slide_created = True
            current_slide_weight = 0

        new_cells.append(cell)

        cell_weight = 0
        if cell.cell_type == "markdown":
            cell_weight += sum(1 for line in cell.source.splitlines() if line.strip())
        elif cell.cell_type == "code":
            cell_weight += sum(1 for line in cell.source.splitlines() if line.strip()) + 2
            for output in cell.get("outputs", []):
                if output.get("output_type") == "stream" and "text" in output:
                    cell_weight += sum(1 for line in output["text"].splitlines() if line.strip())
                elif output.get("output_type") in ("display_data", "execute_result"):
                    data = output.get("data", {})
                    if any(mime.startswith("image/") for mime in data.keys()):
                        cell_weight += 15
                    elif "text/plain" in data:
                        cell_weight += sum(
                            1 for line in str(data["text/plain"]).splitlines() if line.strip()
                        )

        current_slide_weight += cell_weight

    notebook.cells = new_cells
    return notebook


@app.post("/convert", response_class=HTMLResponse, tags=["Conversion"])
def convert_notebook(
    file: UploadFile = File(..., description="The .ipynb file to convert to HTML"),
    template: str = Query("lab", description="Template: 'lab', 'classic', 'basic', or 'reveal'"),
    theme: str = Query("simple", description="Reveal.js theme (e.g., simple, black, blood)"),
    transition: str = Query("slide", description="Reveal.js transition (e.g., slide, fade, zoom)"),
    auto_slides: bool = Query(True, description="Auto-structure slides when notebook lacks slide metadata"),
    exclude_input: bool = Query(False, description="Hide code input cells in the rendered output"),
    exclude_output: bool = Query(False, description="Hide code cell outputs in the rendered output"),
):
    """Convert an uploaded Jupyter Notebook (.ipynb) to standalone HTML or Reveal.js slides in-memory."""
    if template not in VALID_TEMPLATES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid template style. Must be one of: {', '.join(sorted(VALID_TEMPLATES))}",
        )

    notebook = _read_and_parse_notebook(file)
    if template == "reveal" and auto_slides:
        notebook = auto_assign_slide_types(notebook, logger)

    try:
        if template == "reveal":
            exporter = SlidesExporter(
                reveal_theme=theme,
                reveal_transition=transition,
                reveal_scroll=False,
                exclude_input=exclude_input,
                exclude_output=exclude_output,
            )
        else:
            exporter = HTMLExporter(
                template_name=template,
                exclude_input=exclude_input,
                exclude_output=exclude_output,
            )

        html_data, _ = exporter.from_notebook_node(notebook)
        return HTMLResponse(content=html_data)
    except Exception as e:
        logger.exception("Error converting notebook to HTML.")
        raise HTTPException(status_code=500, detail=f"HTML Conversion error: {str(e)}")


@app.post("/convert/markdown", response_class=PlainTextResponse, tags=["Conversion"])
def convert_notebook_to_markdown(
    file: UploadFile = File(..., description="The .ipynb file to convert to Markdown"),
    exclude_input: bool = Query(False, description="Hide code cells"),
    exclude_output: bool = Query(False, description="Hide cell outputs"),
):
    """Convert an uploaded .ipynb notebook to clean Markdown completely in-memory."""
    notebook = _read_and_parse_notebook(file)
    try:
        exporter = MarkdownExporter(exclude_input=exclude_input, exclude_output=exclude_output)
        md_data, _ = exporter.from_notebook_node(notebook)
        return PlainTextResponse(content=md_data, media_type="text/markdown; charset=utf-8")
    except Exception as e:
        logger.exception("Error converting notebook to Markdown.")
        raise HTTPException(status_code=500, detail=f"Markdown conversion error: {str(e)}")


@app.post("/convert/python", response_class=PlainTextResponse, tags=["Conversion"])
def convert_notebook_to_python(
    file: UploadFile = File(..., description="The .ipynb file to export as a Python script"),
):
    """Extract executable Python source code from an uploaded .ipynb notebook."""
    notebook = _read_and_parse_notebook(file)
    try:
        exporter = PythonExporter()
        py_data, _ = exporter.from_notebook_node(notebook)
        return PlainTextResponse(content=py_data, media_type="text/x-python; charset=utf-8")
    except Exception as e:
        logger.exception("Error converting notebook to Python.")
        raise HTTPException(status_code=500, detail=f"Python export error: {str(e)}")


@app.post("/strip-outputs", response_class=JSONResponse, tags=["Utilities"])
def strip_notebook_outputs(
    file: UploadFile = File(..., description="The .ipynb file to strip outputs from"),
    reset_execution_count: bool = Query(True, description="Reset code cell execution_count to null"),
):
    """Strip all cell outputs (and optionally execution counts) for clean Git commits."""
    notebook = _read_and_parse_notebook(file)
    stripped_cells = 0
    for cell in notebook.cells:
        if cell.cell_type == "code":
            if cell.get("outputs"):
                stripped_cells += 1
            cell["outputs"] = []
            if reset_execution_count:
                cell["execution_count"] = None

    return JSONResponse(
        content=json.loads(nbformat.writes(notebook)),
        headers={"X-Stripped-Cells": str(stripped_cells)},
    )


@app.post("/inspect", tags=["Utilities"])
def inspect_notebook(
    file: UploadFile = File(..., description="The .ipynb file to inspect"),
):
    """Return structured metadata, cell statistics, image counts, and Markdown TOC headings."""
    notebook = _read_and_parse_notebook(file)
    code_cells = 0
    markdown_cells = 0
    raw_cells = 0
    code_lines = 0
    image_outputs = 0
    has_slideshow = False
    headings = []

    for cell in notebook.cells:
        if cell.metadata.get("slideshow", {}).get("slide_type") not in (None, "", "-"):
            has_slideshow = True

        if cell.cell_type == "code":
            code_cells += 1
            code_lines += sum(1 for ln in cell.source.splitlines() if ln.strip())
            for output in cell.get("outputs", []):
                data = output.get("data", {}) if isinstance(output, dict) else {}
                if any(mime.startswith("image/") for mime in data.keys()):
                    image_outputs += 1
        elif cell.cell_type == "markdown":
            markdown_cells += 1
            for ln in cell.source.splitlines():
                stripped = ln.strip()
                if stripped.startswith("#"):
                    hashes = len(stripped) - len(stripped.lstrip("#"))
                    title = stripped[hashes:].strip()
                    if 1 <= hashes <= 6 and title:
                        headings.append({"level": hashes, "text": title})
        else:
            raw_cells += 1

    kernelspec = notebook.metadata.get("kernelspec", {})
    lang_info = notebook.metadata.get("language_info", {})

    return {
        "filename": file.filename,
        "nbformat": f"{notebook.nbformat}.{notebook.nbformat_minor}",
        "kernel": kernelspec.get("display_name") or kernelspec.get("name") or "unknown",
        "language": lang_info.get("name") or kernelspec.get("language") or "unknown",
        "total_cells": len(notebook.cells),
        "code_cells": code_cells,
        "markdown_cells": markdown_cells,
        "raw_cells": raw_cells,
        "code_lines": code_lines,
        "image_outputs": image_outputs,
        "has_slideshow_metadata": has_slideshow,
        "headings": headings,
    }


@app.get("/playground", response_class=HTMLResponse, tags=["Playground"])
def interactive_playground():
    """Built-in interactive drag-and-drop web UI for testing notebook conversion & inspection."""
    return HTMLResponse(
        content="""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ipynb-converter-fastapi · Interactive Playground</title>
<style>
  body{font-family:Inter,system-ui,sans-serif;background:#09090b;color:#f4f4f5;margin:0;padding:32px}
  .wrap{max-width:860px;margin:0 auto}
  .card{background:#111318;border:1px solid #27272a;border-radius:16px;padding:24px;margin-top:20px}
  h1{margin:0;font-size:24px} p{color:#a1a1aa;font-size:14px}
  .row{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;align-items:center}
  select,input[type=file]{background:#18181b;color:#f4f4f5;border:1px solid #3f3f46;border-radius:8px;padding:8px 12px}
  button{background:#10b981;color:#09090b;border:none;border-radius:8px;padding:9px 16px;font-weight:700;cursor:pointer}
  button.sec{background:#2563eb;color:#fff}
  pre{background:#09090b;border:1px solid #27272a;border-radius:10px;padding:14px;overflow:auto;max-height:360px;font-size:12.5px}
</style>
</head>
<body>
<div class="wrap">
  <h1>Jupyter Notebook Converter &amp; Inspector Playground</h1>
  <p>100% in-memory pure-Python FastAPI service — convert .ipynb files to HTML, Reveal.js Slides, Markdown, Python, or inspect metadata.</p>
  <div class="card">
    <div class="row">
      <input id="nbFile" type="file" accept=".ipynb" />
      <select id="action">
        <option value="/inspect">Inspect Metadata (JSON)</option>
        <option value="/convert?template=lab">Convert to HTML (Lab)</option>
        <option value="/convert?template=reveal&auto_slides=true">Convert to Reveal.js Slides</option>
        <option value="/convert/markdown">Convert to Markdown</option>
        <option value="/convert/python">Convert to Python (.py)</option>
        <option value="/strip-outputs">Strip Outputs (.ipynb)</option>
      </select>
      <button onclick="run()">Run</button>
      <a href="/docs" style="color:#38bdf8;font-size:13px;margin-left:auto">Open Swagger /docs ↗</a>
    </div>
    <pre id="out" style="margin-top:16px">Select a .ipynb file and click Run.</pre>
  </div>
</div>
<script>
async function run(){
  const f=document.getElementById('nbFile').files[0];
  const out=document.getElementById('out');
  if(!f){out.textContent='Please choose a .ipynb file first.';return;}
  const ep=document.getElementById('action').value;
  out.textContent='Processing '+f.name+'...';
  const fd=new FormData(); fd.append('file',f);
  const res=await fetch(ep,{method:'POST',body:fd});
  const txt=await res.text();
  out.textContent='HTTP '+res.status+'\\n\\n'+txt.slice(0,4000);
}
</script>
</body></html>"""
    )


@app.post("/convert/batch", tags=["Conversion"])
def convert_notebooks_batch(
    files: List[UploadFile] = File(..., description="Multiple .ipynb files to convert into a ZIP archive"),
    output_format: str = Query("html", description="Target format: 'html', 'markdown', or 'python'"),
    template: str = Query("basic", description="HTML template when output_format='html'"),
):
    """Convert multiple .ipynb files in-memory and return a downloadable ZIP archive + manifest.json."""
    if output_format not in {"html", "markdown", "python"}:
        raise HTTPException(status_code=400, detail="output_format must be 'html', 'markdown', or 'python'.")
    if output_format == "html" and template not in VALID_TEMPLATES:
        raise HTTPException(status_code=400, detail=f"Invalid template: {template}")

    buf = io.BytesIO()
    manifest = []
    ext_map = {"html": ".html", "markdown": ".md", "python": ".py"}

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for upload in files:
            nb = _read_and_parse_notebook(upload)
            stem = (upload.filename or "notebook.ipynb").rsplit(".", 1)[0]
            out_name = f"{stem}{ext_map[output_format]}"
            if output_format == "html":
                exp = SlidesExporter() if template == "reveal" else HTMLExporter(template_name=template)
            elif output_format == "markdown":
                exp = MarkdownExporter()
            else:
                exp = PythonExporter()
            rendered, _ = exp.from_notebook_node(nb)
            zf.writestr(out_name, rendered)
            manifest.append({"source": upload.filename, "output": out_name, "cells": len(nb.cells)})
        zf.writestr("manifest.json", json.dumps({"count": len(manifest), "files": manifest}, indent=2))

    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=converted-notebooks.zip"},
    )


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 5000))
    logger.info(f"Starting server on port {port}...")
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
