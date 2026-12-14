"""
Groq Chat Proxy - FastAPI
-------------------------
یک پروکسی سبک برای چت با سرور Groq که می‌تواند از هر صفحه HTML ای
(از هر دامنه‌ای) فراخوانی شود. برای استقرار روی Render ساخته شده است.

کلید API گروک روی سرور ذخیره نمی‌شود؛ هر کلاینت کلید خودش را می‌فرستد.
"""

import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

BASE_DIR = Path(__file__).resolve().parent

# آدرس پایه API گروک (قابل تغییر برای تست محلی با سرور ماک)
GROQ_API_BASE = os.getenv("GROQ_API_BASE", "https://api.groq.com/openai/v1").rstrip("/")
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "openai/gpt-oss-120b")

# اختیاری: اگر روی سرور تنظیم شود، فقط وقتی کلاینت هیچ کلیدی نفرستاده است استفاده می‌شود
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

# فاصله ارسال ping در اتصال WebSocket (برای زنده نگه‌داشتن اتصال و سرویس)
WS_PING_INTERVAL = float(os.getenv("WS_PING_INTERVAL", "25"))

# اگر گروک این‌قدر ثانیه هیچ داده‌ای نفرستاد، استریم قطع و خطا به کلاینت اعلام می‌شود
# (جلوی «گیر کردن برای همیشه» وسط پاسخ را می‌گیرد)
STREAM_IDLE_TIMEOUT = float(os.getenv("STREAM_IDLE_TIMEOUT", "75"))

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


@app.websocket("/ws")
async def ws_chat(ws: WebSocket):
    """اتصال دائمی WebSocket: کلاینت یک بار وصل می‌شود و همه پیام‌ها و
    استریم‌های پاسخ از روی همین یک اتصال رد و بدل می‌شوند.

    پروتکل پیام‌ها:
      کلاینت → سرور:
        {"type": "chat", "api_key": "...", "model": "...", "messages": [...],
         "temperature": 1, "max_tokens": 800, "reasoning_effort": "low", ...}
        {"type": "cancel"}                       توقف پاسخ جاری
        {"type": "ping"}                         تست زنده بودن
      سرور → کلاینت:
        {"type": "delta", "content": "..."}      تکه جدید متن پاسخ
        {"type": "reasoning", "delta": "..."}    تکه جدید زنجیره فکری
        {"type": "usage", "usage": {...}}        آمار توکن (در صورت وجود)
        {"type": "done", "ms": 123}              پایان پاسخ
        {"type": "error", "message": "..."}      خطا
        {"type": "ping"} / {"type": "pong"}      زنده نگه‌داشتن اتصال
    """
    await ws.accept()
    cancel_event = asyncio.Event()
    incoming: asyncio.Queue = asyncio.Queue()
    outbox: asyncio.Queue = asyncio.Queue()
    closed = False
    peer_gone = False
    streaming = False  # اگر true باشد، پاسخ در جریان است و ping لازم نیست (خود داده‌ها اتصال را زنده نگه می‌دارند)

    # ⋆ مهم‌ترین اصلاح پایداری: همهٔ ارسال‌ها از «یک صف واحد» و «یک تسک» رد می‌شوند.
    # قبلاً ping دوره‌ای و تکه‌های استریم هم‌زمان مستقیماً ws.send_json را صدا می‌زدند؛
    # ارسال موازی روی یک WebSocket در uvicorn ایمن نیست و می‌توانست اتصال را وسط
    # جواب‌های طولانی (بیش از WS_PING_INTERVAL ثانیه) بیندازد.
    async def writer():
        nonlocal peer_gone
        while True:
            obj = await outbox.get()
            try:
                await ws.send_json(obj)
            except Exception:
                peer_gone = True
                return

    def safe_send(obj) -> bool:
        if peer_gone:
            return False
        outbox.put_nowait(obj)
        return True

    async def keepalive():
        nonlocal streaming
        try:
            while True:
                await asyncio.sleep(WS_PING_INTERVAL)
                if not streaming and not peer_gone:
                    safe_send({"type": "ping"})
        except Exception:
            return

    async def reader():
        """همه پیام‌های ورودی را می‌خواند؛ cancel را بلافاصله ثبت می‌کند
        تا توقف وسط استریم هم کار کند."""
        nonlocal closed
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    data = json.loads(raw)
                except Exception:
                    safe_send({"type": "error", "message": "Invalid JSON payload"})
                    continue
                if not isinstance(data, dict):
                    safe_send({"type": "error", "message": "Payload must be a JSON object"})
                    continue
                mtype = data.get("type")
                if mtype == "ping":
                    safe_send({"type": "pong"})
                elif mtype == "cancel":
                    cancel_event.set()
                else:
                    await incoming.put(data)
        except WebSocketDisconnect:
            closed = True
        except Exception:
            closed = True

    reader_task = asyncio.create_task(reader())
    ping_task = asyncio.create_task(keepalive())
    writer_task = asyncio.create_task(writer())

    try:
        while not closed and not peer_gone:
            try:
                data = await asyncio.wait_for(incoming.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            if not isinstance(data, dict) or data.get("type") != "chat":
                continue

            messages = data.get("messages")
            if not messages:
                safe_send({"type": "error", "message": "'messages' is required"})
                continue

            api_key = (str(data.get("api_key") or "")).strip() or GROQ_API_KEY
            if not api_key:
                safe_send({"type": "error", "message": "No Groq API key (send 'api_key' in the chat message)"})
                continue
            payload = {
                "model": data.get("model") or DEFAULT_MODEL,
                "messages": messages,
                "stream": True,  # روی WS همیشه استریم می‌کنیم تا تکه‌ها زنده برسند
            }
            reserved = {"type", "api_key", "model", "messages", "stream"}
            for k, v in data.items():
                if k in reserved or v is None:
                    continue
                payload.setdefault(k, v)  # temperature, max_tokens, reasoning_effort و...

            cancel_event.clear()
            t0 = time.monotonic()

            try:
                req = client.build_request(
                    "POST", f"{GROQ_API_BASE}/chat/completions",
                    json=payload, headers=key_headers(api_key),
                )
                streaming = True
                upstream = await client.send(req, stream=True)
            except httpx.HTTPError as e:
                streaming = False
                safe_send({"type": "error", "message": f"Groq connection error: {e}"})
                continue

            if upstream.status_code != 200:
                streaming = False
                body = await upstream.aread()
                await upstream.aclose()
                msg = f"HTTP {upstream.status_code}"
                try:
                    msg = json.loads(body).get("error", {}).get("message") or msg
                except Exception:
                    pass
                safe_send({"type": "error", "message": msg})
                continue

            try:
                buf = b""
                stalled = False
                aiter = upstream.aiter_bytes()
                while not cancel_event.is_set() and not peer_gone:
                    # منتظرِ تکه بعدیِ گروک و درخواست cancel به‌طور هم‌زمان می‌مانیم؛
                    # هرکدام زودتر رخ داد همان برنده است (cancel وسط stall هم فوری کار می‌کند)
                    next_task = asyncio.ensure_future(aiter.__anext__())
                    cancel_task = asyncio.ensure_future(cancel_event.wait())
                    done_set, _ = await asyncio.wait(
                        {next_task, cancel_task},
                        timeout=STREAM_IDLE_TIMEOUT,
                        return_when=asyncio.FIRST_COMPLETED,
                    )

                    if cancel_task in done_set:  # کلاینت توقف خواست
                        next_task.cancel()
                        break

                    if next_task in done_set:  # تکه جدید رسید
                        cancel_task.cancel()
                        try:
                            chunk = next_task.result()
                        except StopAsyncIteration:
                            break
                        except httpx.HTTPError as e:
                            stalled = True
                            safe_send({"type": "error", "message": f"Groq stream error: {e}"})
                            break
                        buf += chunk
                    else:  # تایم‌اوت: گروک این‌قدر ثانیه هیچ داده‌ای نفرستاد
                        next_task.cancel()
                        cancel_task.cancel()
                        stalled = True
                        safe_send({
                            "type": "error",
                            "message": f"استریم گروک قطع شد: {int(STREAM_IDLE_TIMEOUT)} ثانیه هیچ داده‌ای نرسید — دوباره بفرست",
                        })
                        break

                    while b"\n\n" in buf and not cancel_event.is_set():
                        raw_evt, buf = buf.split(b"\n\n", 1)
                        for line in raw_evt.decode(errors="replace").split("\n"):
                            line = line.strip()
                            if not line.startswith("data:"):
                                continue
                            payload_str = line[5:].strip()
                            if not payload_str or payload_str == "[DONE]":
                                continue
                            try:
                                j = json.loads(payload_str)
                            except Exception:
                                continue
                            choices = j.get("choices") or []
                            delta = (choices[0].get("delta") if choices else None) or {}
                            if delta.get("reasoning"):
                                safe_send({"type": "reasoning", "delta": delta["reasoning"]})
                            if delta.get("content"):
                                safe_send({"type": "delta", "content": delta["content"]})
                            usage = j.get("usage") or (j.get("x_groq") or {}).get("usage")
                            if usage:
                                safe_send({"type": "usage", "usage": usage})
                ms = int((time.monotonic() - t0) * 1000)
                if cancel_event.is_set():
                    safe_send({"type": "cancelled", "ms": ms})
                elif not stalled and not peer_gone:
                    safe_send({"type": "done", "ms": ms})
            finally:
                streaming = False
                await upstream.aclose()
    finally:
        reader_task.cancel()
        ping_task.cancel()
        writer_task.cancel()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
