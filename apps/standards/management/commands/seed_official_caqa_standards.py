from datetime import date
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.standards.models import (
    AcademicSector,
    AccreditationTrackType,
    StandardCategory,
    StandardIndicator,
    StandardRequiredEvidence,
    StandardVersion,
)
from apps.standards.official_caqa_data_institutional import (
    INSTITUTIONAL_STANDARDS_2022,
    INSTITUTIONAL_VERSION_META,
)
from apps.standards.official_caqa_data_programmatic import (
    PROGRAMMATIC_STANDARDS_2021,
    PROGRAMMATIC_VERSION_META,
)
from apps.standards.official_caqa_data_medical_2022 import (
    MEDICAL_2022_VERSION_META,
    MEDICAL_STANDARDS_2022,
)
from apps.standards.official_caqa_indicator_scores import (
    INSTITUTIONAL_INDICATOR_MAX_SCORES,
    PROGRAMMATIC_INDICATOR_MAX_SCORES,
)
from apps.standards.official_caqa_evidences import (
    INSTITUTIONAL_REQUIRED_EVIDENCES_2022,
    PROGRAMMATIC_REQUIRED_EVIDENCES_2021,
)


class Command(BaseCommand):
    help = (
        'تغذية وتفعيل الوثيقتين الرسميتين لمجلس الاعتماد الأكاديمي اليمني (CAQA): '
        'معايير الاعتماد المؤسسي (يناير 2022م — 9 معايير / 30 فرعياً / 155 مؤشراً) '
        'ومعايير الاعتماد البرامجي (يناير 2021م — 8 معايير / 42 فرعياً / 135 مؤشراً)، '
        'مع ترحيل الإصدارات العامة المختصرة السابقة إلى RETIRED لحماية الطلبات القائمة.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--quiet',
            action='store_true',
            help='تقليل المخرجات أثناء التشغيل في الاختبارات.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        quiet = options.get('quiet', False)

        inst_v, inst_cats, inst_subs, inst_inds, inst_evs = self._seed_institutional()
        prog_v, prog_cats, prog_subs, prog_inds, prog_evs = self._seed_programmatic()
        med_v, med_cats, med_subs, med_inds = self._seed_medical_2022()

        if not quiet:
            self.stdout.write(self.style.SUCCESS(
                f'[OK] الاعتماد المؤسسي ({inst_v.version_number}): '
                f'{inst_cats} معايير رئيسية | {inst_subs} معياراً فرعياً | {inst_inds} مؤشر أداء | '
                f'{inst_evs} شاهداً مرجعياً | الوزن الكلي={inst_v.total_weight}% | الحالة={inst_v.status}'
            ))
            self.stdout.write(self.style.SUCCESS(
                f'[OK] الاعتماد البرامجي ({prog_v.version_number}): '
                f'{prog_cats} معايير رئيسية | {prog_subs} معياراً فرعياً | {prog_inds} مؤشر أداء | '
                f'{prog_evs} شاهداً مرجعياً | الوزن الكلي={prog_v.total_weight}% | الحالة={prog_v.status}'
            ))
            self.stdout.write(self.style.SUCCESS(
                f'[OK] الطب والجراحة WFME-Y ({med_v.version_number}): '
                f'{med_cats} معايير رئيسية | {med_subs} معياراً فرعياً | {med_inds} مؤشر أداء | '
                f'الوزن الكلي={med_v.total_weight}% | الحالة={med_v.status}'
            ))

    def _seed_institutional(self):
        meta = INSTITUTIONAL_VERSION_META
        version, _ = StandardVersion.objects.update_or_create(
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_sector=AcademicSector.GENERAL,
            version_number=meta['version_number'],
            defaults={
                'title': meta['title'],
                'adoption_decree': meta['adoption_decree'],
                'governing_regulation_ref': meta['governing_regulation_ref'],
                'issue_date': date.fromisoformat(meta['issue_date']),
                'effective_date': date.fromisoformat(meta['effective_date']),
                'status': StandardVersion.VersionStatus.ACTIVE,
                'passing_score_threshold': meta['passing_score_threshold'],
                'conditional_score_threshold': meta['conditional_score_threshold'],
                'require_all_core_standards': True,
                'changelog': meta['changelog'],
            },
        )
        # ترحيل أي إصدار مؤسسي عام سابق (مثل الإصدار المختصر 2.0) إلى RETIRED دون حذفه لحماية الطلبات القائمة
        StandardVersion.objects.filter(
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_sector=AcademicSector.GENERAL,
            status=StandardVersion.VersionStatus.ACTIVE,
        ).exclude(pk=version.pk).update(status=StandardVersion.VersionStatus.RETIRED)

        total_subs = 0
        total_inds = 0
        cat_map = {}
        for cat_idx, (cat_code, cat_title, weight, desc, evidences, sub_list) in enumerate(INSTITUTIONAL_STANDARDS_2022, start=1):
            category, _ = StandardCategory.objects.update_or_create(
                version=version,
                code=cat_code,
                defaults={
                    'track': AccreditationTrackType.INSTITUTIONAL,
                    'title': cat_title,
                    'description': desc,
                    'weight_percentage': weight,
                    'order': cat_idx,
                    'is_active': True,
                },
            )
            cat_map[cat_code] = category
            ind_order = 1
            for sub_code, sub_title, indicators in sub_list:
                total_subs += 1
                for ind_code, ind_title, is_core in indicators:
                    StandardIndicator.objects.update_or_create(
                        category=category,
                        code=ind_code,
                        defaults={
                            'sub_standard_code': sub_code,
                            'sub_standard_title': sub_title,
                            'applicable_sector': AcademicSector.GENERAL,
                            'title': ind_title,
                            'explanation': f'المعيار الفرعي ({sub_code}): {sub_title}',
                            'suggested_evidences': evidences,
                            'is_core_standard': is_core,
                            'max_score': INSTITUTIONAL_INDICATOR_MAX_SCORES.get(ind_code, Decimal('5.00')),
                            'order': ind_order,
                        },
                    )
                    ind_order += 1
                    total_inds += 1

        from apps.accreditation.readiness_2024_schema import (
            INSTITUTIONAL_ATTACHMENT_TO_INDICATOR,
            READINESS_FOUNDATIONAL_6_ITEMS,
        )

        total_evs = 0
        # 6 وثائق تأسيسية عامة (مرفق أ حتى مرفق و — نموذج التحقق أكتوبر 2024م) تُدرج في صدر المعيار الأول
        first_cat = cat_map.get('INST-2022-01')
        if first_cat:
            for f_idx, (f_code, f_ref, f_group, f_title) in enumerate(READINESS_FOUNDATIONAL_6_ITEMS, start=1):
                StandardRequiredEvidence.objects.update_or_create(
                    category=first_cat,
                    code=f_code,
                    defaults={
                        'sub_standard_code': f_ref,
                        'indicator_code': 'FOUNDATIONAL',
                        'is_foundational': True,
                        'attachment_number': None,
                        'title': f"[{f_ref}] {f_group}: {f_title}",
                        'applicable_sector': AcademicSector.GENERAL,
                        'order': f_idx,
                        'is_active': True,
                    },
                )
                total_evs += 1

        for cat_code, sub_code, ev_code, att_no, ev_title, sector_code, ev_order in INSTITUTIONAL_REQUIRED_EVIDENCES_2022:
            cat_obj = cat_map.get(cat_code)
            if not cat_obj:
                continue
            ind_code = INSTITUTIONAL_ATTACHMENT_TO_INDICATOR.get(att_no, '') if att_no else ''
            StandardRequiredEvidence.objects.update_or_create(
                category=cat_obj,
                code=ev_code,
                defaults={
                    'sub_standard_code': sub_code,
                    'indicator_code': ind_code,
                    'is_foundational': False,
                    'attachment_number': att_no,
                    'title': ev_title,
                    'applicable_sector': sector_code,
                    'order': ev_order + (10 if cat_code == 'INST-2022-01' else 0),
                    'is_active': True,
                },
            )
            total_evs += 1

        return version, len(INSTITUTIONAL_STANDARDS_2022), total_subs, total_inds, total_evs

    def _seed_programmatic(self):
        meta = PROGRAMMATIC_VERSION_META
        version, _ = StandardVersion.objects.update_or_create(
            track=AccreditationTrackType.PROGRAMMATIC,
            academic_sector=AcademicSector.GENERAL,
            version_number=meta['version_number'],
            defaults={
                'title': meta['title'],
                'adoption_decree': meta['adoption_decree'],
                'governing_regulation_ref': meta['governing_regulation_ref'],
                'issue_date': date.fromisoformat(meta['issue_date']),
                'effective_date': date.fromisoformat(meta['effective_date']),
                'status': StandardVersion.VersionStatus.ACTIVE,
                'passing_score_threshold': meta['passing_score_threshold'],
                'conditional_score_threshold': meta['conditional_score_threshold'],
                'require_all_core_standards': True,
                'changelog': meta['changelog'],
            },
        )
        # ترحيل الإصدار البرامجي العام المختصر السابق (2.0) إلى RETIRED مع الإبقاء على أدلة القطاعات المتخصصة كما هي
        StandardVersion.objects.filter(
            track=AccreditationTrackType.PROGRAMMATIC,
            academic_sector=AcademicSector.GENERAL,
            status=StandardVersion.VersionStatus.ACTIVE,
        ).exclude(pk=version.pk).update(status=StandardVersion.VersionStatus.RETIRED)

        total_subs = 0
        total_inds = 0
        cat_map = {}
        for cat_idx, (cat_code, cat_title, weight, desc, evidences, sub_list) in enumerate(PROGRAMMATIC_STANDARDS_2021, start=1):
            category, _ = StandardCategory.objects.update_or_create(
                version=version,
                code=cat_code,
                defaults={
                    'track': AccreditationTrackType.PROGRAMMATIC,
                    'title': cat_title,
                    'description': desc,
                    'weight_percentage': weight,
                    'order': cat_idx,
                    'is_active': True,
                },
            )
            cat_map[cat_code] = category
            ind_order = 1
            for sub_code, sub_title, sector_code, indicators in sub_list:
                total_subs += 1
                for ind_code, ind_title, is_core in indicators:
                    StandardIndicator.objects.update_or_create(
                        category=category,
                        code=ind_code,
                        defaults={
                            'sub_standard_code': sub_code,
                            'sub_standard_title': sub_title,
                            'applicable_sector': sector_code,
                            'title': ind_title,
                            'explanation': f'المعيار الفرعي ({sub_code}): {sub_title}',
                            'suggested_evidences': evidences,
                            'is_core_standard': is_core,
                            'max_score': PROGRAMMATIC_INDICATOR_MAX_SCORES.get(ind_code, Decimal('5.00')),
                            'order': ind_order,
                        },
                    )
                    ind_order += 1
                    total_inds += 1

        total_evs = 0
        for cat_code, sub_code, ev_code, att_no, ev_title, sector_code, ev_order in PROGRAMMATIC_REQUIRED_EVIDENCES_2021:
            cat_obj = cat_map.get(cat_code)
            if not cat_obj:
                continue
            StandardRequiredEvidence.objects.update_or_create(
                category=cat_obj,
                code=ev_code,
                defaults={
                    'sub_standard_code': sub_code,
                    'attachment_number': att_no,
                    'title': ev_title,
                    'applicable_sector': sector_code,
                    'order': ev_order,
                    'is_active': True,
                },
            )
            total_evs += 1

        return version, len(PROGRAMMATIC_STANDARDS_2021), total_subs, total_inds, total_evs

    def _seed_medical_2022(self):
        meta = MEDICAL_2022_VERSION_META
        version, _ = StandardVersion.objects.update_or_create(
            track=AccreditationTrackType.MEDICAL_PROGRAMMATIC,
            academic_sector=AcademicSector.MEDICAL_HEALTH,
            version_number=meta['version_number'],
            defaults={
                'specialization_or_field': 'بكالوريوس الطب والجراحة',
                'title': meta['title'],
                'adoption_decree': meta['adoption_decree'],
                'governing_regulation_ref': meta['governing_regulation_ref'],
                'issue_date': date.fromisoformat(meta['issue_date']),
                'effective_date': date.fromisoformat(meta['effective_date']),
                'status': StandardVersion.VersionStatus.ACTIVE,
                'passing_score_threshold': meta['passing_score_threshold'],
                'conditional_score_threshold': meta['conditional_score_threshold'],
                'require_all_core_standards': True,
                'changelog': meta['changelog'],
            },
        )
        # ترحيل النسخة الأولى القديمة (9 معايير) إلى RETIRED دون حذفها
        StandardVersion.objects.filter(
            track=AccreditationTrackType.MEDICAL_PROGRAMMATIC,
            status=StandardVersion.VersionStatus.ACTIVE,
        ).exclude(pk=version.pk).update(status=StandardVersion.VersionStatus.RETIRED)

        total_subs = 0
        total_inds = 0
        for cat_idx, (cat_code, cat_title, weight, desc, evidences, sub_list) in enumerate(MEDICAL_STANDARDS_2022, start=1):
            category, _ = StandardCategory.objects.update_or_create(
                version=version,
                code=cat_code,
                defaults={
                    'track': AccreditationTrackType.MEDICAL_PROGRAMMATIC,
                    'title': cat_title,
                    'description': desc,
                    'weight_percentage': weight,
                    'order': cat_idx,
                    'is_active': True,
                },
            )
            ind_order = 1
            for sub_code, sub_title, indicators in sub_list:
                total_subs += 1
                for ind_code, ind_title, crit_level in indicators:
                    StandardIndicator.objects.update_or_create(
                        category=category,
                        code=ind_code,
                        defaults={
                            'sub_standard_code': sub_code,
                            'sub_standard_title': sub_title,
                            'applicable_sector': AcademicSector.MEDICAL_HEALTH,
                            'criticality_level': crit_level,
                            'title': ind_title,
                            'explanation': f'المعيار الفرعي ({sub_code}): {sub_title}',
                            'suggested_evidences': evidences,
                            'is_core_standard': crit_level in (
                                StandardIndicator.CriticalityLevel.CRITICAL,
                                StandardIndicator.CriticalityLevel.VERY_CRITICAL,
                            ),
                            'order': ind_order,
                        },
                    )
                    ind_order += 1
                    total_inds += 1

        return version, len(MEDICAL_STANDARDS_2022), total_subs, total_inds
