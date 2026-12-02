"""
Cotton Bombs — FastAPI Backend
Persists data in Supabase when credentials are configured; otherwise it
falls back to a local SQLite store (see local_db.py) so the API runs
out of the box. The active mode is exposed at GET /health.
"""

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import products, deals, cart, orders, admin
from config import MODE

app = FastAPI(
    title="Cotton Bombs API",
    description="Backend API for the Cotton Bombs e-commerce experience",
    version="1.1.0",
)

# CORS — allow the Vite dev server and any Netlify/Vercel preview URL
# used during deployment (tighten to your real domain in production).
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(products.router)
app.include_router(deals.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(admin.router)


@app.get("/")
async def root():
    return {
        "message": "Cotton Bombs API 🎆",
        "docs": "/docs",
        "version": "1.1.0",
    }


@app.get("/health")
async def health():
    return {"status": "ok", "datastore": MODE}
