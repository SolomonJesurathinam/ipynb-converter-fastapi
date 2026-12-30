# ipynb-converter-fastapi

Lightweight, pure-Python **FastAPI** service that converts Jupyter Notebooks (`.ipynb`) into rendered HTML or Reveal.js slides completely in memory using `nbformat` and `nbconvert`.

## Features

- **In-Memory Conversion:** Converts uploaded `.ipynb` files without persisting user notebooks on disk
- **Multiple Formats:** Supports standard HTML (`HTMLExporter`) and slide deck output (`SlidesExporter`)
- **CORS Enabled:** Ready to serve mobile apps, browser tools, or web frontends
- **Docker Ready:** Includes a `Dockerfile` for one-step cloud or Hugging Face Spaces deployment

## Tech Stack

- Python, `FastAPI`, `nbformat`, `nbconvert`, Docker

## Local Run

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Or with Docker:

```bash
docker build -t ipynb-converter-fastapi .
docker run -p 8000:8000 ipynb-converter-fastapi
```

Health check endpoint: `GET /health`
