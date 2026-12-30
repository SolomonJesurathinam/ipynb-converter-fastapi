<div align="center">

# ipynb-converter-fastapi (v2.5)

**Pure-Python, zero-disk FastAPI microservice converting, stripping, batch-archiving, and inspecting Jupyter Notebooks (`.ipynb`) completely in-memory.**

![CI](https://github.com/SolomonJesurathinam/ipynb-converter-fastapi/actions/workflows/ci.yml/badge.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=flat-square&logo=docker&logoColor=white)

</div>

---

## Architecture

```mermaid
flowchart LR
    Client["Android App · Browser · CLI"] --> API["FastAPI In-Memory Guardrails<br/>(UTF-8 + Size Cap HTTP 413)"]
    API --> HTML["/convert (Lab · Classic · Basic · Auto-Reveal Slides)"]
    API --> MD["/convert/markdown & /convert/python"]
    API --> Batch["/convert/batch -> ZIP + manifest.json"]
    API --> Utils["/strip-outputs & /inspect (Cell Stats + TOC)"]
    API --> UI["/playground (Built-In Drag & Drop UI)"]
```

---

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/playground` | Built-in interactive drag-and-drop web playground |
| `GET` | `/health` | Health status, version, upload cap & endpoint index |
| `POST` | `/convert` | `.ipynb` → HTML (`lab`, `classic`, `basic`) or auto-structured Reveal.js slides (`reveal`), with `exclude_input` & `exclude_output` |
| `POST` | `/convert/markdown` | `.ipynb` → clean Markdown |
| `POST` | `/convert/python` | `.ipynb` → executable `.py` script |
| `POST` | `/convert/batch` | Multi-file `.ipynb` batch export → in-memory `.zip` + `manifest.json` |
| `POST` | `/strip-outputs` | Strip cell outputs & execution counts for clean Git diffs |
| `POST` | `/inspect` | Notebook analytics JSON (kernel, language, cell counts, code lines, images & Markdown TOC) |

## Quick Start & Tests

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000/playground or http://localhost:8000/docs

# Run full API test suite
pip install pytest httpx
pytest -v
```
