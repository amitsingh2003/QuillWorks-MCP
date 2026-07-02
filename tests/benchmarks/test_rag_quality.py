"""
RAG quality benchmarks: Recall@k and MRR against a synthetic codebase.

These tests verify that the hybrid retriever surfaces expected files
for representative queries. They are marked with @pytest.mark.benchmark
and are excluded from the default test run (only run in CI on main branch).

Run with:
    pytest tests/benchmarks/test_rag_quality.py -v -m benchmark
"""
from __future__ import annotations

import time
from typing import List, Tuple

import pytest

try:
    from cache.rag_engine import LocalRAGEngine
    _RAG_AVAILABLE = True
except ImportError:
    _RAG_AVAILABLE = False

pytestmark = [
    pytest.mark.benchmark,
    pytest.mark.skipif(not _RAG_AVAILABLE, reason="cache.rag_engine not importable"),
]


# ── Synthetic codebase fixtures ───────────────────────────────────────────────

SYNTHETIC_FILES = [
    {
        "path": "api/users.py",
        "name": "users.py",
        "content": '''
from fastapi import APIRouter, Depends, HTTPException
from models.user import User
from auth.dependencies import get_current_user

router = APIRouter(prefix="/users", tags=["users"])

@router.get("/{user_id}", response_model=User)
async def get_user(user_id: int, current_user: User = Depends(get_current_user)):
    """Retrieve a user by ID. Requires authentication."""
    user = await User.get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user

@router.post("/", response_model=User)
async def create_user(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    """Create a new user account."""
    return await User.create(**user_data.dict())
''',
    },
    {
        "path": "components/Button.tsx",
        "name": "Button.tsx",
        "content": '''
import React, { ButtonHTMLAttributes } from "react";
import clsx from "clsx";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "danger";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
}

export const Button: React.FC<ButtonProps> = ({
  variant = "primary",
  size = "md",
  loading = false,
  children,
  className,
  ...props
}) => {
  return (
    <button
      className={clsx("btn", `btn-${variant}`, `btn-${size}`, { "btn-loading": loading }, className)}
      disabled={loading || props.disabled}
      {...props}
    >
      {loading ? <Spinner size="sm" /> : children}
    </button>
  );
};
''',
    },
    {
        "path": "models/user.py",
        "name": "user.py",
        "content": '''
from sqlalchemy import Column, Integer, String, Boolean, DateTime
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()

class User(Base):
    """SQLAlchemy model for application users."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String)
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r}>"
''',
    },
    {
        "path": "auth/middleware.py",
        "name": "middleware.py",
        "content": '''
from fastapi import Request, HTTPException
from jose import JWTError, jwt
from config import settings

async def verify_jwt_token(request: Request) -> dict:
    """Verify Bearer JWT token in Authorization header."""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth[7:]
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        return payload
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
''',
    },
    {
        "path": "database/connection.py",
        "name": "connection.py",
        "content": '''
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def get_db():
    """Dependency: yield an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
''',
    },
    {
        "path": "services/email.py",
        "name": "email.py",
        "content": '''
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from config import settings
import logging

logger = logging.getLogger(__name__)

class EmailService:
    """Send transactional emails via SMTP."""

    def __init__(self):
        self.host = settings.SMTP_HOST
        self.port = settings.SMTP_PORT
        self.from_addr = settings.FROM_EMAIL

    def send_welcome(self, to_email: str, user_name: str) -> bool:
        """Send welcome email to a new user."""
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"Welcome, {user_name}!"
        msg["From"] = self.from_addr
        msg["To"] = to_email
        try:
            with smtplib.SMTP(self.host, self.port) as smtp:
                smtp.sendmail(self.from_addr, to_email, msg.as_string())
            return True
        except Exception as exc:
            logger.error("Email send failed: %s", exc)
            return False
''',
    },
    {
        "path": "api/products.py",
        "name": "products.py",
        "content": '''
from fastapi import APIRouter, Query
from models.product import Product
from typing import List, Optional

router = APIRouter(prefix="/products", tags=["products"])

@router.get("/", response_model=List[Product])
async def list_products(
    category: Optional[str] = Query(None),
    min_price: Optional[float] = Query(None),
    max_price: Optional[float] = Query(None),
    skip: int = 0,
    limit: int = 100,
):
    """List products with optional filtering and pagination."""
    return await Product.filter(category=category, min_price=min_price).offset(skip).limit(limit)
''',
    },
    {
        "path": "components/DataTable.tsx",
        "name": "DataTable.tsx",
        "content": '''
import React, { useState, useMemo } from "react";

interface Column<T> {
  key: keyof T;
  header: string;
  render?: (value: T[keyof T], row: T) => React.ReactNode;
  sortable?: boolean;
}

interface DataTableProps<T> {
  data: T[];
  columns: Column<T>[];
  pageSize?: number;
}

export function DataTable<T extends { id: number }>({
  data,
  columns,
  pageSize = 25,
}: DataTableProps<T>) {
  const [sortKey, setSortKey] = useState<keyof T | null>(null);
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!sortKey) return data;
    return [...data].sort((a, b) => (a[sortKey] < b[sortKey] ? -1 : 1));
  }, [data, sortKey]);

  const paged = sorted.slice(page * pageSize, (page + 1) * pageSize);

  return (
    <table className="data-table">
      <thead>...</thead>
      <tbody>{paged.map(row => <tr key={row.id}>...</tr>)}</tbody>
    </table>
  );
}
''',
    },
    {
        "path": "config.py",
        "name": "config.py",
        "content": '''
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://user:pass@localhost/db"
    SECRET_KEY: str = "change-me-in-production"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 587
    FROM_EMAIL: str = "noreply@example.com"
    DEBUG: bool = False
    ALLOWED_ORIGINS: list[str] = ["http://localhost:3000"]

settings = Settings()
''',
    },
    {
        "path": "tests/test_users.py",
        "name": "test_users.py",
        "content": '''
import pytest
from httpx import AsyncClient
from main import app

@pytest.mark.asyncio
async def test_get_user_not_found():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/users/999")
    assert response.status_code == 404

@pytest.mark.asyncio
async def test_create_user():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post("/users/", json={"email": "test@example.com", "password": "secret"})
    assert response.status_code == 200
    assert response.json()["email"] == "test@example.com"
''',
    },
]

# Ground truth: (query, expected_file_name)
QUERY_GROUND_TRUTH: List[Tuple[str, str]] = [
    ("FastAPI route handler user endpoint", "users.py"),
    ("React component button loading state", "Button.tsx"),
    ("SQLAlchemy model database user table", "user.py"),
    ("JWT authentication middleware bearer token", "middleware.py"),
    ("database connection async session SQLAlchemy pool", "connection.py"),
    ("email SMTP transactional send welcome", "email.py"),
    ("product listing pagination filtering API", "products.py"),
    ("React table component sorting pagination", "DataTable.tsx"),
    ("pydantic settings configuration database URL", "config.py"),
    ("pytest async test create user", "test_users.py"),
]


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def indexed_engine():
    """Build and index a LocalRAGEngine with the synthetic codebase."""
    engine = LocalRAGEngine()
    for f in SYNTHETIC_FILES:
        engine.index_text(f["content"], f["path"], f["name"])
    return engine


# ── Quality benchmarks ────────────────────────────────────────────────────────

@pytest.mark.benchmark
def test_recall_at_5(indexed_engine) -> None:
    """At least 70% of ground-truth files must appear in the top-5 results."""
    hits = 0
    for query, expected_name in QUERY_GROUND_TRUTH:
        results = indexed_engine.query(query, top_k=5)
        result_names = [r.file_name for r in results] if results else []
        if expected_name in result_names:
            hits += 1
    recall = hits / len(QUERY_GROUND_TRUTH)
    assert recall >= 0.7, f"Recall@5 = {recall:.2f} (need ≥ 0.70). Hits: {hits}/{len(QUERY_GROUND_TRUTH)}"


@pytest.mark.benchmark
def test_recall_at_10(indexed_engine) -> None:
    """At least 80% of ground-truth files must appear in the top-10 results."""
    hits = 0
    for query, expected_name in QUERY_GROUND_TRUTH:
        results = indexed_engine.query(query, top_k=10)
        result_names = [r.file_name for r in results] if results else []
        if expected_name in result_names:
            hits += 1
    recall = hits / len(QUERY_GROUND_TRUTH)
    assert recall >= 0.8, f"Recall@10 = {recall:.2f} (need ≥ 0.80). Hits: {hits}/{len(QUERY_GROUND_TRUTH)}"


@pytest.mark.benchmark
def test_mrr(indexed_engine) -> None:
    """Mean Reciprocal Rank must be ≥ 0.5."""
    reciprocal_ranks = []
    for query, expected_name in QUERY_GROUND_TRUTH:
        results = indexed_engine.query(query, top_k=10)
        result_names = [r.file_name for r in results] if results else []
        try:
            rank = result_names.index(expected_name) + 1  # 1-indexed
            reciprocal_ranks.append(1.0 / rank)
        except ValueError:
            reciprocal_ranks.append(0.0)  # not found
    mrr = sum(reciprocal_ranks) / len(reciprocal_ranks)
    assert mrr >= 0.5, f"MRR = {mrr:.3f} (need ≥ 0.50)"


@pytest.mark.benchmark
def test_empty_query_returns_empty(indexed_engine) -> None:
    """Querying with an empty string must return an empty list without errors."""
    result = indexed_engine.query("", top_k=5)
    assert isinstance(result, list)
    assert len(result) == 0


@pytest.mark.benchmark
def test_indexing_time() -> None:
    """Indexing 10 synthetic files must complete in under 5 seconds."""
    engine = LocalRAGEngine()
    start = time.perf_counter()
    for f in SYNTHETIC_FILES[:10]:
        engine.index_text(f["content"], f["path"], f["name"])
    elapsed = time.perf_counter() - start
    assert elapsed < 5.0, f"Indexing took {elapsed:.2f}s (limit: 5.0s)"
