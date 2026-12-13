# پروکسی چت Groq برای Render

سرور سبک **FastAPI** که درخواست‌های چت را به **Groq API** پاس می‌دهد و به هر صفحه HTML ای (از هر دامنه‌ای) اجازه فراخوانی می‌دهد (CORS کاملاً باز). کلید API گروک روی سرور ذخیره نمی‌شود؛ هر کلاینت کلید خودش را با هدر ارسال می‌کند.

## امکانات

- پروکسی کامل `POST /v1/chat/completions` سازگار با OpenAI (پارامترهای `model`، `messages`، `temperature`، `max_tokens`، `top_p` و... مستقیم پاس داده می‌شوند)
- پشتیبانی **استریم SSE** (تایپ تدریجی) و پاسخ عادی JSON، هر دو
- `GET /v1/models` برای دریافت لیست مدل‌ها
- صفحه چت نمونه فارسی با رابط استریم که روی آدرس `/` سرو می‌شود
- CORS باز: هر HTML خارجی می‌تواند صدا بزند
- Health check در `/health` برای Render
- مدل پیش‌فرض: `openai/gpt-oss-120b` (قابل تغییر با متغیر `DEFAULT_MODEL`)

## ساختار پروژه

```text
groq-proxy-render/
├── main.py               # سرور FastAPI (پروکسی)
├── requirements.txt      # وابستگی‌ها
├── render.yaml           # Blueprint استقرار خودکار روی Render
├── static/
│   └── index.html        # صفحه چت نمونه (کلاینت)
├── .env.example          # نمونه متغیرهای محیطی برای اجرای محلی
├── .gitignore
├── LICENSE
└── README.md
```

## استقرار روی Render

### روش ۱: با Blueprint (پیشنهادی)

1. این پوشه را در یک ریپوی گیت‌هاب push کنید:

```bash
git init
git add .
git commit -m "Groq proxy for Render"
git branch -M main
git remote add origin https://github.com/USERNAME/REPO.git
git push -u origin main
```

2. در [render.com](https://dashboard.render.com) وارد شوید → **New** → **Blueprint** → ریپو را انتخاب کنید → **Apply**. سرویس با تنظیمات `render.yaml` به‌صورت خودکار ساخته می‌شود.

### روش ۲: ساخت دستی Web Service

در Render: **New** → **Web Service** → ریپو را وصل کنید و این مقادیر را بدهید:

| تنظیم | مقدار |
| --- | --- |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/health` |

پس از Deploy، آدرس سرویس چیزی شبیه `https://groq-chat-proxy-xxxx.onrender.com` خواهد بود.

> نکته: در پلن رایگان Render، سرویس بعد از حدود ۱۵ دقیقه بی‌کاری می‌خوابد و اولین درخواست بعد از آن چند ثانیه کند می‌شود.

## گرفتن کلید API گروک

1. به [console.groq.com](https://console.groq.com) بروید و حساب بسازید (رایگان).
2. از منوی **API Keys** یک کلید جدید بسازید (با `gsk_` شروع می‌شود).
3. کلید را فقط در کلاینت نگه دارید؛ سرور نیازی به آن ندارد.

## مستندات اندپوینت‌ها

### ارسال کلید (سه روش)

- هدر `Authorization: Bearer gsk_...` (روش استاندارد و پیشنهادی)
- هدر `X-Groq-Key: gsk_...`
- فیلد `api_key` داخل بدنه JSON

اولویت: هدر Authorization، سپس X-Groq-Key، سپس api_key بدنه.

### `POST /v1/chat/completions`

بدنه دقیقاً مثل API گروک است:

```json
{
  "model": "openai/gpt-oss-120b",
  "messages": [
    {"role": "system", "content": "پاسخ‌ها را فارسی بده."},
    {"role": "user", "content": "سلام!"}
  ],
  "temperature": 1,
  "stream": true
}
```

مثال با curl (پاسخ عادی):

```bash
curl -X POST https://YOUR-SERVICE.onrender.com/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer gsk_..." \
  -d '{"model":"openai/gpt-oss-120b","messages":[{"role":"user","content":"سلام"}]}'
```

مثال استریم با curl:

```bash
curl -N -X POST https://YOUR-SERVICE.onrender.com/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer gsk_..." \
  -d '{"model":"openai/gpt-oss-120b","messages":[{"role":"user","content":"سلام"}],"stream":true}'
```

### `GET /v1/models`

لیست مدل‌های فعال حساب گروک (کلید لازم دارد).

### `GET /health`

بررسی سلامت سرویس (بدون کلید).

## فراخوانی از هر صفحه HTML خارجی

CORS باز است؛ هر صفحه‌ای از هر دامنه‌ای می‌تواند مستقیم fetch بزند:

```html
<script>
async function ask(text) {
  const res = await fetch("https://YOUR-SERVICE.onrender.com/v1/chat/completions", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": "Bearer gsk_..."
    },
    body: JSON.stringify({
      model: "openai/gpt-oss-120b",
      messages: [{ role: "user", content: text }],
      stream: false
    })
  });
  const data = await res.json();
  console.log(data.choices[0].message.content);
}
ask("سلام!");
</script>
```

نمونه ساده استریم از HTML خارجی:

```html
<script>
const res = await fetch("https://YOUR-SERVICE.onrender.com/v1/chat/completions", {
  method: "POST",
  headers: { "Content-Type": "application/json", "Authorization": "Bearer gsk_..." },
  body: JSON.stringify({ model: "openai/gpt-oss-120b", messages: [...], stream: true })
});
const reader = res.body.getReader();
const dec = new TextDecoder();
let buf = "";
while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buf += dec.decode(value, { stream: true });
  const parts = buf.split("\n\n");
  buf = parts.pop();
  for (const part of parts) {
    const line = part.split("\n").find(l => l.startsWith("data:"));
    if (!line) continue;
    const data = line.slice(5).trim();
    if (data === "[DONE]") continue;
    const delta = JSON.parse(data).choices[0].delta;
    if (delta.content) document.body.append(delta.content);
  }
}
</script>
```

## صفحه چت نمونه

پس از Deploy، آدرس اصلی سرویس را در مرورگر باز کنید (مثلاً `https://YOUR-SERVICE.onrender.com/`):

- آدرس پروکسی به‌صورت خودکار با آدرس خود سرویس پر می‌شود
- کلید گروک را یک بار در تنظیمات وارد کنید (در localStorage مرورگر ذخیره می‌شود و هر بار ارسال با هدر Authorization فرستاده می‌شود)
- با دکمه «دریافت مدل‌ها» لیست مدل‌ها از گروک لود می‌شود
- چک‌باکس استریم، پاسخ را به‌صورت تدریجی نمایش می‌دهد؛ مدل‌های استدلالی (مثل gpt-oss) بخش «زنجیره فکری» را جدا نمایش می‌دهند

## اجرای محلی

```bash
python -m venv .venv
source .venv/bin/activate        # ویندوز: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

سپس `http://127.0.0.1:8000` را باز کنید. مستندات تعاملی خودکار FastAPI هم در `/docs` فعال است.

### متغیرهای محیطی (همه اختیاری)

| متغیر | پیش‌فرض | توضیح |
| --- | --- | --- |
| `DEFAULT_MODEL` | `openai/gpt-oss-120b` | وقتی کلاینت مدل نفرستاده است |
| `GROQ_API_KEY` | خالی | پشتیبان: فقط وقتی کلاینت هیچ کلیدی نفرستاده |
| `GROQ_API_BASE` | `https://api.groq.com/openai/v1` | آدرس پایه گروک |
| `PORT` | `8000` | فقط برای `python main.py` (روی Render خودکار است) |

## نکات امنیتی

- این سرویس **بدون احراز هویت** است و CORS باز دارد؛ هر کسی می‌تواند آن را صدا بزند، اما چون کلید از کلاینت می‌آید، هر کاربر با کلید خودش هزینه می‌دهد و سرور چیزی افشا نمی‌کند.
- اگر خواستید فقط خودتان استفاده کنید، می‌توانید یک چک ساده هدر (مثلاً `X-Access-Token`) به `main.py` اضافه کنید یا در Render پلن اشتراکی با محدودیت‌های شبکه بگیرید.
- کلید واقعی گروک را هیچ‌وقت در کد یا ریپو کامیت نکنید.
