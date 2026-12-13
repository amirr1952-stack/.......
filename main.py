"""
Groq Chat Proxy - FastAPI
-------------------------
یک پروکسی سبک برای چت با سرور Groq که می‌تواند از هر صفحه HTML ای
(از هر دامنه‌ای) فراخوانی شود. برای استقرار روی Render ساخته شده است.

کلید API گروک روی سرور ذخیره نمی‌شود؛ هر کلاینت کلید خودش را می‌فرستد.
"""

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

BASE_DIR = Path(__file__).resolve().parent

# آدرس پایه API گروک (قابل تغییر برای تست محلی با سرور ماک)
GROQ_API_BASE = os.getenv("GROQ_API_BASE", "https://api.groq.com/openai/v1").rstrip("/")
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "openai/gpt-oss-120b")

# اختیاری: اگر روی سرور تنظیم شود، فقط وقتی کلاینت هیچ کلیدی نفرستاده است استفاده می‌شود
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

app = FastAPI(title="Groq Chat Proxy", version="1.0.0")

# CORS کاملاً باز: هر صفحه HTML از هر دامنه‌ای می‌تواند این پروکسی را صدا بزند
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# یک کلاینت httpx مشترک برای همه درخواست‌ها
client = httpx.AsyncClient(
    timeout=httpx.Timeout(30.0, read=300.0, write=60.0, pool=10.0),
    limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
)


def extract_api_key(request: Request, body: dict | None) -> str | None:
    """استخراج کلید گروک از درخواست.
    اولویت: هدر Authorization > هدر X-Groq-Key > فیلد api_key در بدنه > متغیر محیطی سرور
    """
    auth = (request.headers.get("authorization") or "").strip()
    if auth:
        if auth.lower().startswith("bearer "):
            auth = auth[7:].strip()
        return auth or None

    xkey = (request.headers.get("x-groq-key") or "").strip()
    if xkey:
        return xkey

    if body and isinstance(body.get("api_key"), str) and body["api_key"].strip():
        return body["api_key"].strip()

    return GROQ_API_KEY or None


def key_headers(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


@app.get("/")
async def home():
    """صفحه چت نمونه (کلاینت HTML)"""
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
async def health():
    """Health check برای Render"""
    return {"status": "ok"}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """پروکسی کامل برای اندپوینت چت گروک (سازگار با OpenAI).

    - با stream: true در بدنه، پاسخ SSE گروک بایت‌به‌بایت به کلاینت جریان داده می‌شود.
    - بقیه پارامترها (model, messages, temperature, max_tokens, top_p, ...) مستقیم پاس داده می‌شوند.
    """
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": {"message": "Invalid JSON body"}})

    if not isinstance(body, dict) or not body.get("messages"):
        return JSONResponse(
            status_code=400,
            content={"error": {"message": "'messages' field is required (array of {role, content})"}},
        )

    api_key = extract_api_key(request, body)
    if not api_key:
        return JSONResponse(
            status_code=401,
            content={
                "error": {
                    "message": "No Groq API key. Send 'Authorization: Bearer <key>' header, "
                               "'X-Groq-Key' header, or 'api_key' field in the JSON body."
                }
            },
        )

    # فیلد api_key نباید به گروک پاس داده شود
    payload = {k: v for k, v in body.items() if k != "api_key"}
    payload.setdefault("model", DEFAULT_MODEL)
    headers = key_headers(api_key)
    url = f"{GROQ_API_BASE}/chat/completions"

    # --- حالت استریم (SSE) ---
    if payload.get("stream"):
        req = client.build_request("POST", url, json=payload, headers=headers)
        try:
            upstream = await client.send(req, stream=True)
        except httpx.HTTPError as e:
            return JSONResponse(status_code=502, content={"error": {"message": f"Groq connection error: {e}"}})

        async def gen():
            try:
                async for chunk in upstream.aiter_bytes():
                    yield chunk
            finally:
                await upstream.aclose()

        return StreamingResponse(
            gen(),
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "text/event-stream"),
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    # --- حالت عادی (JSON یک‌جا) ---
    try:
        resp = await client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as e:
        return JSONResponse(status_code=502, content={"error": {"message": f"Groq connection error: {e}"}})

    try:
        return JSONResponse(status_code=resp.status_code, content=resp.json())
    except Exception:
        return JSONResponse(status_code=resp.status_code, content={"error": {"message": resp.text[:2000]}})


@app.get("/v1/models")
async def list_models(request: Request):
    """پروکسی لیست مدل‌های گروک"""
    api_key = extract_api_key(request, None)
    if not api_key:
        return JSONResponse(
            status_code=401,
            content={"error": {"message": "No Groq API key. Send 'Authorization: Bearer <key>' or 'X-Groq-Key' header."}},
        )

    try:
        resp = await client.get(f"{GROQ_API_BASE}/models", headers=key_headers(api_key))
    except httpx.HTTPError as e:
        return JSONResponse(status_code=502, content={"error": {"message": f"Groq connection error: {e}"}})

    try:
        return JSONResponse(status_code=resp.status_code, content=resp.json())
    except Exception:
        return JSONResponse(status_code=resp.status_code, content={"error": {"message": resp.text[:2000]}})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
