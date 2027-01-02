# دليل النشر التلقائي المجاني لبوابة CAQA Portal (Render + Neon PostgreSQL)

هذه الوثيقة تشرح ربط المكونات الثلاثة (**Antigravity ← GitHub ← Render + Neon PostgreSQL**) مجاناً وبدون بطاقة بنكية، بحيث يؤدي كل `git push` على فرع `main` إلى تحديث السيرفر الحي تلقائياً.

---

## الخطوة 1: إنشاء قاعدة بيانات PostgreSQL مجانية ودائمة على Neon.tech
1. افتح الموقع: https://neon.tech وسجّل دخولك عبر حسابك في **GitHub** (مجاناً بدون بطاقة بنكية).
2. أنشئ مشروعاً جديداً باسم `caqa-portal` (اختر المنطقة الأقرب مثل Europe / Frankfurt).
3. من لوحة المشروع اضغط **Connect** ثم انسخ رابط الاتصال (**Connection string**) — يبدأ بـ:
   ```text
   postgresql://neondb_owner:...@ep-....neon.tech/neondb?sslmode=require
   ```
   *(احتفظ بهذا الرابط للخطوة التالية).*

---

## الخطوة 2: ربط المستودع على Render.com للنشر التلقائي (Auto-Deploy)
1. افتح الموقع: https://render.com وسجّل دخولك عبر حسابك في **GitHub** (مجاناً بدون بطاقة بنكية).
2. اضغط **New +** ← اختر **Blueprint**.
3. اختر مستودعك `njeebyahya/caqa_portal` (تأكد أن الفرع هو `main`).
4. سيقرأ Render ملف `render.yaml` تلقائياً ويطلب منك لصق متغير واحد فقط:
   - **`DATABASE_URL`**: الصق رابط Neon الذي نسخته في الخطوة 1.
5. اضغط **Apply** وانتظر ~2–3 دقائق حتى ينتهي أول بناء (`Live`).
6. سيعطيك Render رابط موقعك الدائم مثل:
   ```text
   https://caqa-portal.onrender.com
   ```
   *(يتعرّف `settings.py` تلقائياً على `RENDER_EXTERNAL_HOSTNAME` ويضيفه إلى `ALLOWED_HOSTS` و`CSRF_TRUSTED_ORIGINS` دون أي تعديل يدوي).*

---

## الخطوة 3: كيف يعمل التحديث التلقائي لاحقاً؟
- بمجرد أن تطلب من **Antigravity** إضافة ميزة أو تعديل أو حذف ثم رفعه إلى GitHub (`git push origin main`):
  1. يستلم Render إشعار GitHub خلال ثوانٍ (`autoDeploy: true`).
  2. يُشغّل `bash build.sh` تلقائياً (`pip install` + `collectstatic` + `migrate`).
  3. يعيد تشغيل الموقع بالنسخة الجديدة تلقائياً دون مسح بيانات Neon PostgreSQL.

---

## اختياري: نقل بيانات جهازك المحلية (`caqa_db.sqlite3`) إلى Neon PostgreSQL
إذا أردت نقل بياناتك الحية الحالية (جامعة صنعاء والشهادات والطلبات الـ 9) من `caqa_db.sqlite3` إلى Neon بدلاً من البداية ببيانات التهيئة الأولية:
1. على جهازك (من داخل مجلد المشروع `caqa_portal`):
   ```powershell
   ..\venv\Scripts\python.exe manage.py dumpdata --natural-foreign --natural-primary --exclude contenttypes --exclude auth.permission --exclude sessions --indent 2 -o caqa_export.json
   ```
2. ثم ارفعها إلى Neon (بعد تعيين `DATABASE_URL` في PowerShell):
   ```powershell
   $env:DATABASE_URL="postgresql://...رابط_نيون_هنا..."
   ..\venv\Scripts\python.exe manage.py migrate
   ..\venv\Scripts\python.exe manage.py flush --no-input
   ..\venv\Scripts\python.exe manage.py loaddata caqa_export.json
   Remove-Item Env:DATABASE_URL
   Remove-Item caqa_export.json
   ```
