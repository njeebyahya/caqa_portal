"""
Management command to seed the official numbered Required Evidences
(StandardRequiredEvidence) for all Programmatic NARS Sector Versions
(Engineering/CS, Humanities/Admin, Allied Health, Postgraduate, and General)
by semantically mapping the official CAQA 2021 Programmatic Guide (187 evidences)
plus sector-specific NARS evidences.

Idempotent: safe to run multiple times without creating duplicates.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.standards.models import (
    AcademicSector,
    StandardCategory,
    StandardRequiredEvidence,
    StandardVersion,
)


# Sector-specific extra NARS evidences appended to the matching category code
SECTOR_EXTRA_EVIDENCES = {
    'ENG-STD-02': [
        ('ENG-CAP-01', 'مصفوفة مواءمة مشاريع التخرج الهندسية/الحاسوبية (Capstone Design) مع مخرجات التعلم NARS.'),
        ('ENG-CAP-02', 'نماذج محكّمة وموثّقة لمشاريع التخرج التطبيقية وتقارير لجان المناقشة.'),
    ],
    'ENG-STD-03': [
        ('ENG-ASM-01', 'نماذج اختبارات عملية ومشاريع برمجية/هندسية تقيس مهارات حل المشكلات المعقدة.'),
        ('ENG-ASM-02', 'تقارير المراجعة الداخلية لأوراق الامتحانات وسلالم التقدير (Rubrics) المعتمدة.'),
    ],
    'ENG-STD-05': [
        ('ENG-LAB-01', 'سجل تراخيص البرمجيات التخصصية وأدوات التطوير والحوسبة المستخدمة في المختبرات.'),
        ('ENG-LAB-02', 'دليل السلامة المهنية والوقاية المخبرية وتقارير الفحص الدوري لتجهيزات المعامل والورش.'),
    ],
    'HUM-STD-02': [
        ('HUM-FLD-01', 'اتفاقيات وسجلات التدريب الميداني/التربوي أو التطبيقي للطلبة في الجهات المستفيدة.'),
    ],
    'HUM-STD-03': [
        ('HUM-ASM-01', 'نماذج التكليفات البحثية وأدوات تقويم التفكير النقدي والتحليلي ومناقشات الحالات الدراسية.'),
        ('HUM-ASM-02', 'تقارير المراجعة الداخلية للامتحانات وتوزيع الدرجات وفق نواتج التعلم المستهدفة.'),
    ],
    'HUM-STD-06': [
        ('HUM-LIB-01', 'قائمة الاشتراكات النشطة في قواعد البيانات والمراجع التخصصية الإنسانية والإدارية والتربوية.'),
    ],
    'HLT-STD-03': [
        ('HLT-OSC-01', 'قوائم التحقق المعتمدة لاختبارات الكفاية السريرية والعملية (OSCE / OSPE) ونماذج تقييمها.'),
        ('HLT-OSC-02', 'سجلات الأداء السريري للطلبة (Logbooks) الموقّعة من المشرفين السريريين.'),
    ],
    'HLT-STD-05': [
        ('HLT-INF-01', 'دليل مكافحة العدوى والسلامة الحيوية وإدارة النفايات الطبية في العيادات والمختبرات التدريبية.'),
        ('HLT-INF-02', 'اتفاقيات التدريب السريري السارية مع المستشفيات والمراكز الصحية المعتمدة.'),
    ],
    'HLT-STD-06': [
        ('HLT-VAC-01', 'سجل الفحص الطبي والتطعيمات الوقائية للطلبة قبل النزول للتدريب السريري.'),
    ],
    'PG-STD-02': [
        ('PG-THS-01', 'دليل إعداد وكتابة الرسائل والأطروحات العلمية وقواعد التوثيق والأمانة العلمية.'),
    ],
    'PG-STD-03': [
        ('PG-SUP-01', 'سجل توزيع النصاب الإشرافي لأعضاء هيئة التدريس وتقارير التقدم الدوري للباحثين.'),
    ],
    'PG-STD-06': [
        ('PG-EXT-01', 'قائمة المحكمين والمناقشين الخارجيين المعتمدين ومحاضر إقرار لجان المناقشة للرسائل العلمية.'),
        ('PG-EXT-02', 'تقارير فحص الاستلال العلمي (Plagiarism Reports) وموافقات لجان أخلاقيات البحث العلمي.'),
    ],
    'PG-STD-08': [
        ('PG-PUB-01', 'سجل الأبحاث العلمية المنشورة لطلبة الدراسات العليا وأعضاء هيئة التدريس في مجلات علمية محكّمة.'),
    ],
}


# Semantic mapping: target_cat_code -> list of (source_cat_code, optional set of sub_standard_codes or None for all)
SEMANTIC_MAPS = {
    # SV 5: NARS Engineering / Tech / CS
    'ENG': {
        'ENG-STD-01': [('PROG-2021-01', None)],
        'ENG-STD-02': [('PROG-2021-02', {'1-2', '2-2', '3-2', '4-2'})],
        'ENG-STD-03': [('PROG-2021-02', {'5-2'})],
        'ENG-STD-04': [('PROG-2021-04', None)],
        'ENG-STD-05': [('PROG-2021-06', None)],
        'ENG-STD-06': [('PROG-2021-05', None)],
        'ENG-STD-07': [('PROG-2021-03', None), ('PROG-2021-07', None)],
        'ENG-STD-08': [('PROG-2021-08', None)],
    },
    # SV 6: NARS Humanities / Education / Admin / Sharia
    'HUM': {
        'HUM-STD-01': [('PROG-2021-01', None)],
        'HUM-STD-02': [('PROG-2021-02', {'1-2', '2-2', '3-2', '4-2'})],
        'HUM-STD-03': [('PROG-2021-02', {'5-2'})],
        'HUM-STD-04': [('PROG-2021-04', None)],
        'HUM-STD-05': [('PROG-2021-05', None)],
        'HUM-STD-06': [('PROG-2021-06', None)],
        'HUM-STD-07': [('PROG-2021-03', None), ('PROG-2021-07', None)],
        'HUM-STD-08': [('PROG-2021-08', None)],
    },
    # SV 7: NARS Allied Health
    'HLT': {
        'HLT-STD-01': [('PROG-2021-01', None)],
        'HLT-STD-02': [('PROG-2021-02', {'1-2', '2-2', '3-2', '4-2'})],
        'HLT-STD-03': [('PROG-2021-02', {'5-2'})],
        'HLT-STD-04': [('PROG-2021-04', None)],
        'HLT-STD-05': [('PROG-2021-06', None)],
        'HLT-STD-06': [('PROG-2021-05', None)],
        'HLT-STD-07': [('PROG-2021-03', None), ('PROG-2021-07', None)],
        'HLT-STD-08': [('PROG-2021-08', None)],
    },
    # SV 8: Postgraduate (Master / PhD)
    'PG': {
        'PG-STD-01': [('PROG-2021-01', None)],
        'PG-STD-02': [('PROG-2021-02', {'1-2', '2-2', '3-2', '4-2'})],
        'PG-STD-03': [('PROG-2021-04', None)],
        'PG-STD-04': [('PROG-2021-05', None)],
        'PG-STD-05': [('PROG-2021-06', None)],
        'PG-STD-06': [('PROG-2021-02', {'5-2'})],
        'PG-STD-07': [('PROG-2021-03', None), ('PROG-2021-07', None)],
        'PG-STD-08': [('PROG-2021-08', None)],
    },
    # SV 2: General National Programmatic
    'PROG': {
        'PROG-STD-01': [('PROG-2021-01', None)],
        'PROG-STD-02': [('PROG-2021-02', {'1-2', '2-2', '3-2', '4-2'})],
        'PROG-STD-03': [('PROG-2021-02', {'5-2'})],
        'PROG-STD-04': [('PROG-2021-04', None)],
        'PROG-STD-05': [('PROG-2021-05', None)],
        'PROG-STD-06': [('PROG-2021-06', None)],
        'PROG-STD-07': [('PROG-2021-03', None), ('PROG-2021-07', None)],
        'PROG-STD-08': [('PROG-2021-08', None)],
    },
}


class Command(BaseCommand):
    help = "بذر وربط قائمة الشواهد المرجعية المرقّمة (StandardRequiredEvidence) لجميع نسخ معايير NARS البرامجية."

    def handle(self, *args, **options):
        source_cats = {
            c.code: c
            for c in StandardCategory.objects.filter(code__startswith='PROG-2021-').prefetch_related('required_evidences')
        }
        if not source_cats:
            self.stderr.write(self.style.ERROR("لم يتم العثور على نسخة المرجع البرامجي PROG-2021-01..08."))
            return

        # Pre-load ordered source required evidences per PROG-2021 category
        source_evs_by_code = {
            code: list(cat.required_evidences.filter(is_active=True).order_by('order', 'code'))
            for code, cat in source_cats.items()
        }

        target_configs = [
            ('ENG', AcademicSector.ENGINEERING_TECH, {AcademicSector.GENERAL, AcademicSector.ENGINEERING_TECH}),
            ('HUM', AcademicSector.HUMANITIES_ADMIN, {AcademicSector.GENERAL, AcademicSector.HUMANITIES_ADMIN}),
            ('HLT', AcademicSector.MEDICAL_HEALTH, {AcademicSector.GENERAL, AcademicSector.MEDICAL_HEALTH}),
            ('PG', AcademicSector.POSTGRADUATE, {AcademicSector.GENERAL, AcademicSector.POSTGRADUATE}),
            ('PROG', AcademicSector.GENERAL, {AcademicSector.GENERAL}),
        ]

        total_created = 0
        total_updated = 0

        with transaction.atomic():
            for prefix, sector_tag, allowed_source_sectors in target_configs:
                sem_map = SEMANTIC_MAPS[prefix]
                target_cats = {
                    c.code: c
                    for c in StandardCategory.objects.filter(code__in=list(sem_map.keys())).order_by('order', 'code')
                }
                if not target_cats:
                    self.stdout.write(self.style.WARNING(f"تخطّي البادئة {prefix}: لم تُوجد معايير مطابقة."))
                    continue

                ver_created = 0
                ver_updated = 0
                global_attach_num = 0

                for target_code, mappings in sem_map.items():
                    target_cat = target_cats.get(target_code)
                    if not target_cat:
                        continue
                    cat_order = 0

                    for src_code, allowed_subs in mappings:
                        for src_ev in source_evs_by_code.get(src_code, []):
                            if src_ev.applicable_sector not in allowed_source_sectors:
                                continue
                            if allowed_subs is not None and src_ev.sub_standard_code not in allowed_subs:
                                continue
                            cat_order += 1
                            global_attach_num += 1
                            new_code = f"{prefix}-{src_ev.code}"
                            _, created = StandardRequiredEvidence.objects.update_or_create(
                                category=target_cat,
                                code=new_code,
                                defaults={
                                    'sub_standard_code': src_ev.sub_standard_code,
                                    'indicator_code': src_ev.indicator_code,
                                    'is_foundational': src_ev.is_foundational,
                                    'attachment_number': str(global_attach_num),
                                    'title': src_ev.title,
                                    'applicable_sector': sector_tag if src_ev.applicable_sector != AcademicSector.GENERAL else AcademicSector.GENERAL,
                                    'order': cat_order,
                                    'is_active': True,
                                },
                            )
                            if created:
                                ver_created += 1
                            else:
                                ver_updated += 1

                    # Append sector-specific extra NARS evidences
                    for extra_code, extra_title in SECTOR_EXTRA_EVIDENCES.get(target_code, []):
                        cat_order += 1
                        global_attach_num += 1
                        _, created = StandardRequiredEvidence.objects.update_or_create(
                            category=target_cat,
                            code=extra_code,
                            defaults={
                                'sub_standard_code': target_code,
                                'indicator_code': '',
                                'is_foundational': False,
                                'attachment_number': str(global_attach_num),
                                'title': extra_title,
                                'applicable_sector': sector_tag,
                                'order': cat_order,
                                'is_active': True,
                            },
                        )
                        if created:
                            ver_created += 1
                        else:
                            ver_updated += 1

                total_created += ver_created
                total_updated += ver_updated
                self.stdout.write(
                    self.style.SUCCESS(
                        f"[{prefix}] تم بذر {global_attach_num} شاهداً مرجعياً مرقّماً (جديد: {ver_created}، محدّث: {ver_updated})."
                    )
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"اكتمل البذر بنجاح! الإجمالي: جديد={total_created}، محدّث={total_updated}."
            )
        )
