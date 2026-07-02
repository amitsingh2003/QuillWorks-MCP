# syntax=docker/dockerfile:1.7
# MS Office Automation MCP Server — Container image (Linux/Pandoc fallback renderer)
#
# NOTE: Microsoft Office COM automation is Windows-only.
# In this container, document generation uses the Pandoc/Quarto fallback path.
# For full-fidelity .docx/.pptx/.xlsx output, run on Windows with Office installed.
#
# Build:
#   docker build -t ms-office-automation-mcp:latest .
#
# Run (stdio MCP mode, default):
#   docker run --rm -i ms-office-automation-mcp:latest
#
# Run (HTTP API mode):
#   docker run --rm -p 8000:8000 -v /my/project:/workspace ms-office-automation-mcp:latest \
#     uvicorn server:app --host 0.0.0.0 --port 8000

# ── Stage 1: dependency builder ──────────────────────────────────────────────
FROM python:3.13-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# System dependencies for building Python packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install uv for fast dependency resolution
RUN pip install uv

# Copy only dependency descriptors first (better layer caching)
COPY pyproject.toml ./
# Create a minimal package structure so uv can resolve deps
RUN mkdir -p main.py config.py server.py || true

# Install all Python dependencies (skip pywin32 — Windows only)
# Using --no-deps for pywin32 to avoid install failure on Linux
RUN uv pip install \
    --system \
    --no-cache \
    --compile-bytecode \
    "mcp>=1.0.0" \
    "pydantic>=2.7.0" \
    "pydantic-settings>=2.2.0" \
    "python-dotenv>=1.0.1" \
    "aiofiles>=23.2.1" \
    "fastapi>=0.111.0" \
    "uvicorn[standard]>=0.29.0" \
    "duckdb>=1.0.0" \
    "python-docx>=1.1.0" \
    "python-pptx>=1.0.0" \
    "openpyxl>=3.1.0" \
    "Pillow>=10.0.0" \
    "psutil>=5.9" \
    "orjson>=3.9" \
    "fastembed>=0.3.0" \
    "faiss-cpu>=1.7.0" \
    # Charts, PDF rasterization, and cross-platform "lite" renderers
    "matplotlib>=3.8.0" \
    "numpy>=1.26.0" \
    "pymupdf>=1.24.0" \
    "typst>=0.11.0" \
    "pypandoc-binary>=1.13" \
    # Playwright drives Chromium for high-quality Mermaid diagrams
    "playwright>=1.60.0"


# ── Stage 2: runtime image ───────────────────────────────────────────────────
FROM python:3.13-slim-bookworm AS runtime

LABEL org.opencontainers.image.title="MS Office Automation MCP Server" \
      org.opencontainers.image.description="Generate Word, PowerPoint and Excel documents from natural language via MCP (Pandoc fallback renderer)" \
      org.opencontainers.image.version="2.0.0" \
      org.opencontainers.image.vendor="MAQ Software" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/your-org/ms-office-automation-mcp"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MS_MCP_DEFAULT_WORKSPACE=/workspace \
    OUTPUT_DIR=/workspace/outputs \
    # Disable COM-dependent code paths on Linux
    MS_MCP_NO_COM=1 \
    # Shared, world-readable location for the Playwright Chromium build so the
    # non-root mcp user can find the browser installed below.
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Runtime system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Pandoc for document generation fallback
    pandoc \
    # Git for remote repo scanning
    git \
    # curl for health check probe
    curl \
    # Fonts for document rendering
    fonts-liberation \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder
COPY --from=builder /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Provision Chromium for the Mermaid Playwright renderer (high-quality diagrams).
# Installed as root into the shared PLAYWRIGHT_BROWSERS_PATH and made readable to
# the non-root mcp user. Without this, Mermaid falls back to the Pillow backend.
RUN playwright install --with-deps chromium \
    && chmod -R a+rX "$PLAYWRIGHT_BROWSERS_PATH"

# Create non-root user
RUN groupadd -r mcp && useradd -r -g mcp -u 1000 -d /app -s /sbin/nologin mcp

# Copy application source
COPY --chown=mcp:mcp . .

# Create required runtime directories
RUN mkdir -p /workspace /workspace/outputs /app/.ms-word-mcp/logs /app/.ms-word-mcp/cache \
    && chown -R mcp:mcp /workspace /app/.ms-word-mcp

USER mcp

VOLUME ["/workspace", "/app/.ms-word-mcp"]

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Default: run as MCP stdio server
CMD ["python", "-m", "main"]
