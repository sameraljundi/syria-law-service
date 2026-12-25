# خدمة قانون سوريا (`syria-law-service`)

خدمة تشريعية مستقلة، بلا نماذج لغوية كبيرة، ذات حالة مستمرة (**الوحدة أ**). تُستخدم كمصدر موثوق للحقيقة القانونية الوطنية ضمن أنظمة الذكاء الاصطناعي الحكومية وشبه الحكومية والخاصة.

**الحزمة / كود الوحدة أ:** `national-law-service` (تحت `backend/law_service/`)  
**English README:** [`README.md`](README.md)  
**البنية المعمارية:** [`docs/national_law_service_architecture.md`](docs/national_law_service_architecture.md)

النسخة الحية (خدمة Render باسم `syria-law-service`): [https://syrian-legal-ai.onrender.com/](https://syrian-legal-ai.onrender.com/)  
- لوحة التحكم بالعربية: `/dashboard/ar/`  
- لوحة التحكم بالإنجليزية: `/dashboard/`  
- واجهة OpenAPI: `/docs`

> عنوان Render العام ما زال `syrian-legal-ai.onrender.com` حتى يُغيَّر النطاق الفرعي من لوحة Render.

---

## ماذا تفعل الخدمة؟

- **آلة حالة لدورة حياة القانون:** `DRAFT` → `SCHEDULED` → `ACTIVE` → `MODIFIED` / `SUSPENDED` → `CANCELLED` / `REPLACED`
- **حقيقة عند نقطة زمنية (`as_of`)** للنص الموحّد وإصدارات المواد
- **صلاحيات متدرجة:** الكتابة مقصورة على `central_authority`؛ بقية المستويات قراءة فقط
- **سجل تدقيق متسلسل بتجزئة (WORM)** غير قابل للتلاعب
- **واجهات:** REST (`/v1/*`)، أدوات MCP، حزمة Python SDK، لقطات موقعة للاستخدام دون اتصال
- **لوحة تشغيل** (إنجليزي + عربي / اتجاه من اليمين لليسار)

---

## المتطلبات

- Python **3.12+**
- [`uv`](https://github.com/astral-sh/uv) (مُفضَّل) أو `pip`
- أداة النظام `pdftotext` من Poppler (`brew install poppler`) لاستيعاب ملفات PDF الخام
- حزمة `pypdf` لإصلاح ترتيب حروف ملفات PDF
- اختياري: Docker / Docker Compose (مكدس Postgres + Qdrant)
- اختياري: متن خام تحت `data/raw/` (مستبعد من git؛ يُوضع محلياً)

---

## التثبيت

استنساخ المستودع وتثبيت الاعتماديات:

```bash
git clone https://github.com/sameraljundi/syria-law-service.git
cd syria-law-service

# الخيار أ — uv
uv run --no-project --python 3.12 \
  --with-requirements backend/law_service/requirements.txt \
  python -c "import fastapi; print(fastapi.__version__)"

# الخيار ب — pip داخل بيئة افتراضية
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/law_service/requirements.txt
export PYTHONPATH=backend
```

انسخ قوالب المتغيرات البيئية عند الحاجة:

```bash
cp .env.example .env
# عيّن على الأقل:
#   LAW_SERVICE_CENTRAL_API_KEY=...
#   LAW_SERVICE_GOV_ECONOMY_API_KEY=...
```

إعدادات المستهلكين والصلاحيات: [`config/law_service_consumers.yaml`](config/law_service_consumers.yaml).

---

## التشغيل

### لوحة تحكم سريعة (SQLite + مفاتيح تجريبية)

```bash
./scripts/run_law_dashboard.sh
```

- اللوحة (إنجليزي): http://127.0.0.1:8015/dashboard/  
- اللوحة (عربي): http://127.0.0.1:8015/dashboard/ar/  
- التوثيق: http://127.0.0.1:8015/docs  
- مفتاح السلطة المركزية التجريبي: `demo-central-key`

تعتمد لوحة التحكم افتراضيًا على `data/demo_law_service.sqlite`. إذا لم يوجد هذا الملف يزرع السكربت متنًا تجريبيًا صغيرًا. المتن الحقيقي المعتمد هو `data/national_law_service.sqlite`.

### خادم SQLite يدوياً

```bash
export LAW_SERVICE_STORAGE=sqlite
export LAW_SERVICE_SQLITE_PATH=data/national_law_service.sqlite
export LAW_SERVICE_CENTRAL_API_KEY=central-secret-key
export LAW_SERVICE_GOV_ECONOMY_API_KEY=gov-economy-key
export PYTHONPATH=backend

uv run --no-project --python 3.12 \
  --with fastapi --with "uvicorn[standard]" --with pyyaml --with numpy \
  --with pydantic --with cryptography --with httpx \
  uvicorn law_service.interfaces.http.app:create_app \
  --factory --host 0.0.0.0 --port 8015
```

### مكدس Docker كامل (Postgres + Qdrant + الخدمة)

```bash
export LAW_SERVICE_CENTRAL_API_KEY=central-secret-key
export LAW_SERVICE_GOV_ECONOMY_API_KEY=gov-economy-key
docker compose -f docker-compose.law.yml up --build -d
```

الخدمة: http://localhost:8015

### مسارات مفيدة

| المسار | الغرض |
|------|---------|
| `GET /health` | فحص الحيوية |
| `GET /docs` | واجهة OpenAPI |
| `GET /dashboard/` | لوحة التشغيل بالإنجليزية |
| `GET /dashboard/ar/` | لوحة التشغيل بالعربية (RTL) |
| `GET /v1/laws` | فهرس القوانين (قراءة) |
| `POST /v1/admin/laws` | إصدار قانون (مفتاح السلطة المركزية) |

للعمليات الكتابية استخدم الترويسة: `X-API-Key: <LAW_SERVICE_CENTRAL_API_KEY>`.

---

## الإدخال / الاستيعاب (Ingestion)

ملفات PDF/TXT الخام **ليست** في git (`data/raw/*` و`data/*.sqlite` مستبعدان). ضع المتن محلياً ثم استوعبه.

### 1. بذرة تجريبية (صغيرة)

```bash
uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/seed_demo_laws.py --db data/demo_law_service.sqlite
```

### 2. إعادة بناء المتن الحقيقي من القوانين والمراسيم → SQLite

يتوقع:

- `data/raw/syrian_law_1920-2024_ar/`
- `data/raw/parlimant_laws_html/` (صفحات مجلس الشعب المحفوظة، وهي المصدر الأول لنص القانون)
- `data/raw/syrian_memory_marsoum/`
- أداة النظام `pdftotext`
- حزمة `pypdf`

```bash
uv run --no-project --python 3.12 --with-requirements backend/law_service/requirements.txt \
  python scripts/batch_ingest_raw.py \
    --sqlite-db data/national_law_service.sqlite
```

تكتب إعادة البناء قاعدة مؤقتة، تتحقق من المرسوم 107 والفحوص المرتبطة، ثم تستبدل `data/national_law_service.sqlite`. تُحفظ القاعدة السابقة كنسخة `.bak` مؤرخة محلية مستبعدة من git. وإذا كانت هناك قاعدة سابقة، تحتفظ النسخة الجديدة بسجل أحداثها وتضيف حدثاً واحداً لكل قانون تغيّر، فتقبل الجهات المستخدمة الإصدار التالي كتحديث. لا تُكتب معرّفات العرض التجريبي في الملف المعتمد. خيارات: `--limit N` (مع `--no-replace` إذا كانت القاعدة موجودة)، `--postgres-url …`، `--report …`، `--no-replace`.

اقرأ `content_review` في التقرير قبل قبول أي نسخة جديدة. فهو يسرد القوانين التي تنقصها أرقام مواد، والقوانين التي صار فيها عدد المواد أو الكلمات أقل من النسخة السابقة.

تاريخ الانتهاء لا يدخل في مدة السريان: `effective_to` هو أول يوم لا يسري فيه القانون. قواعد التواريخ والروابط في [القسم 5 من وثيقة البنية](docs/national_law_service_architecture.md#5-reading-dates-and-links-from-the-national-corpus).

### 2ب. تحديثات جَرد بعد المراجعة (اختياري)

جَرد أرشيف ثانوي وليس مسار الإجابة. اجمع المراسيم الرئاسية والتشريعية الجديدة في طابور مراجعة، ثم أصدرها فقط بعد المراجعة المركزية:

```bash
# اختياري: export JARD_API_KEY=jard_live_...
uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/fetch_jard_updates.py \
    --sqlite-db data/national_law_service.sqlite

uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/fetch_jard_updates.py \
    --sqlite-db data/national_law_service.sqlite \
    --approve data/pending_review/jard/presidential-decree-248-2026.json
```

### 3. دفع SQLite المحلي → واجهة HTTP حية (مثل Render)

لأن المستودع لا يشحن قاعدة البيانات، تبدأ السحابة فارغة. ازرع عبر واجهة الإدارة:

```bash
export LAW_SERVICE_CENTRAL_API_KEY=nls_central_...   # يجب أن يطابق الخدمة البعيدة

uv run --no-project --python 3.12 --with httpx \
  python scripts/push_sqlite_laws_to_http.py \
    --base-url https://syrian-legal-ai.onrender.com \  # عنوان Render العام لخدمة syria-law-service
    --sqlite-db data/national_law_service.sqlite \
    --batch-style-only \
    --sleep-ms 200
```

يُطبع تقدّم JSON كل N قانون. الإعادة تتخطى الموجود (`409`).

### 4. لقطة موقعة للاستخدام دون اتصال (اختياري)

```bash
uv run --no-project --python 3.12 --with cryptography --with numpy \
  python scripts/build_law_snapshot.py \
    --sqlite-db data/national_law_service.sqlite \
    --output-dir dist/snapshot-2026-12 \
    --release-id rel-2026-12-10 \
    --generate-keypair-dir dist/keys

uv run --no-project --python 3.12 --with cryptography --with numpy \
  python scripts/verify_law_snapshot.py \
    --snapshot-dir dist/snapshot-2026-12 \
    --public-key dist/keys/authority_public.pem
```

---

## الاختبار

```bash
uv run --no-project --python 3.12 \
  --with pytest --with fastapi --with "httpx<0.28" --with pyyaml \
  --with numpy --with pydantic --with cryptography \
  pytest tests/law_service/ -q
```

اختبارات اللوحة والمسارات الثابتة (بما فيها المدخل العربي):

```bash
uv run --no-project --python 3.12 \
  --with pytest --with fastapi --with "httpx<0.28" --with pyyaml \
  --with numpy --with pydantic \
  pytest tests/law_service/test_dashboard_api_and_static.py -q
```

يُضبط `PYTHONPATH=backend` عبر [`pyproject.toml`](pyproject.toml).

---

## النشر

### صورة الحاوية

```bash
docker build -f backend/Dockerfile.law-service -t syria-law-service:latest .
docker run --rm -p 8015:8015 \
  -e LAW_SERVICE_CENTRAL_API_KEY=... \
  -e LAW_SERVICE_GOV_ECONOMY_API_KEY=... \
  -e LAW_SERVICE_STORAGE=sqlite \
  syria-law-service:latest
```

الصورة تضمّ `law_service/` وإعداد المستهلكين وSQL الترحيل. اربط HTTP على `0.0.0.0`. على منصات PaaS يُفضَّل استخدام `$PORT` (انظر ملاحظة Render أدناه).

### Render (الشكل الإنتاجي الحالي)

المستودع: `https://github.com/sameraljundi/syria-law-service`  
اسم الخدمة: `syria-law-service` (Docker من `backend/Dockerfile.law-service`)  
الرابط العام: https://syrian-legal-ai.onrender.com/ (النطاق الفرعي في Render؛ غيّره من اللوحة إن أردت `syria-law-service.onrender.com`)

**متغيرات البيئة المطلوبة (لوحة Render → Environment):**

| المتغير | الدور |
|----------|------|
| `LAW_SERVICE_CENTRAL_API_KEY` | مسار الكتابة (`POST /v1/admin/laws`) |
| `LAW_SERVICE_GOV_ECONOMY_API_KEY` | مستهلك حكومي للقراءة |
| `LAW_SERVICE_STORAGE` | `sqlite` أو استخدم `POSTGRES_URL` |
| `LAW_SERVICE_DEMO_MODE` | `1` لإظهار مُنتقي الهويات التجريبية |
| `LAW_SERVICE_DASHBOARD` | `0` لتعطيل اللوحة |

اختياري: بقية مفاتيح المستهلكين، `POSTGRES_URL`، `QDRANT_URL`.

**مهم (القرص المجاني / المؤقت):**

- `data/*.sqlite` **مستبعد من git** — النشر لا يتضمن المتن.
- نظام ملفات Render المجاني **مؤقت** — إعادة النشر أو الإسبات تمسح SQLite.
- بعد كل إقلاع جديد أعد الزرع بـ `scripts/push_sqlite_laws_to_http.py` (أو اربط **قرصاً دائماً** / **Postgres** مدارًا عبر `POSTGRES_URL`).

**مسار النشر:**

1. ادفع إلى `main` (النشر التلقائي مفعّل).
2. انتظر اكتمال النشر و`GET /health` → `{"status":"ok"}`.
3. شغّل دفع الاستيعاب البعيد بنفس مفتاح السلطة المركزية.
4. افتح `/dashboard/` أو `/dashboard/ar/`.

### Compose شبه إنتاجي

```bash
docker compose -f docker-compose.law.yml up --build -d
# ثم ادفع القوانين إلى عنوان Compose بمفتاح السلطة المركزية
```

---

## خريطة المستودع

```text
backend/
├── Dockerfile.law-service
└── law_service/                 # الوحدة أ (DDD / سداسية)
config/law_service_consumers.yaml
docs/national_law_service_architecture.md
migrations/
scripts/
├── run_law_dashboard.sh
├── seed_demo_laws.py
├── batch_ingest_raw.py
├── fetch_jard_updates.py
├── push_sqlite_laws_to_http.py
├── build_law_snapshot.py
└── verify_law_snapshot.py
tests/law_service/
docker-compose.law.yml
```

---

## الترخيص / التواصل

خدمة الوحدة أ للقانون الوطني للاستخدام الداخلي. راجع مالك المستودع لمفاتيح النشر والوصول إلى المتن.
