"""
Official Seeder & Program-Track Resolver for the Yemeni CAQA
«دليل استحداث برنامج أكاديمي — نسخة مايو 2023م» (Program Establishment Guide 2023):
  - 8 Weighted Main Standards (Total = 100.00%):
      1. رسالة البرنامج وأهدافه ومخرجات التعلم (12%)
      2. البرنامج الأكاديمي والمقررات الدراسية (16%)
      3. إدارة البرنامج الأكاديمي (10%)
      4. أعضاء هيئة التدريس (20% — معيار حرج مانع للافتتاح)
      5. الطلبة (10%)
      6. مرافق ومنشآت البرنامج الأكاديمي (18% — مع قواعد إعادة التوزيع)
      7. موارد البرنامج الأكاديمي المالية (8%)
      8. ضمان الجودة والتحسين المستمر (6%)
  - 42 Sub-Standards, 126 Weighted Indicators (each Standard = 100 internal pts)
  - 190 Official Required Evidence & Document Checklist Items
  - Automatically purges obsolete legacy OPEN-STD-1..7 records (College/Dept/Postgrad removed).
"""
import json
import os
from decimal import Decimal

from django.db import transaction

from apps.institutions.models import (
    OpeningReadinessIndicator,
    OpeningReadinessStandard,
    OpeningRequiredEvidence,
    OpeningRequest,
)
from apps.standards.models import AcademicSector

DATA_JSON_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'data',
    'program_establishment_2023.json',
)

_CACHED_GUIDE_DATA = None


def load_program_establishment_2023_data():
    global _CACHED_GUIDE_DATA
    if _CACHED_GUIDE_DATA is None:
        with open(DATA_JSON_PATH, 'r', encoding='utf-8') as f:
            _CACHED_GUIDE_DATA = json.load(f)
    return _CACHED_GUIDE_DATA


def ensure_opening_standards_seeded(force_sync=False):
    """
    Idempotently seeds all 8 Standards, 126 Weighted Indicators, and 190 Required Evidences
    of «دليل استحداث برنامج أكاديمي 2023م», and removes legacy non-2023 OPEN-STD-* records.
    """
    # Fast-path check if already seeded with 2023 Guide and no legacy OPEN-STD-* exist
    if (
        not force_sync
        and OpeningReadinessStandard.objects.filter(code__startswith='EST-STD-').count() == 8
        and OpeningReadinessIndicator.objects.filter(code__startswith='EST-').count() >= 126
        and OpeningRequiredEvidence.objects.filter(code__startswith='EV-').count() >= 190
        and not OpeningReadinessStandard.objects.filter(code__startswith='OPEN-STD-').exists()
    ):
        return

    guide_data = load_program_establishment_2023_data()

    with transaction.atomic():
        # 1. Remove obsolete legacy OPEN-STD-* standards (College / Dept / Postgrad tracks removed)
        legacy_qs = OpeningReadinessStandard.objects.filter(code__startswith='OPEN-STD-')
        if legacy_qs.exists():
            legacy_qs.delete()

        # 2. Seed / sync the 8 Weighted Standards, 126 Indicators, and 190 Evidences
        for std_data in guide_data:
            std_obj, _ = OpeningReadinessStandard.objects.update_or_create(
                code=std_data['code'],
                defaults={
                    'title': std_data['title'],
                    'description': std_data.get('description', ''),
                    'weight_percent': Decimal(str(std_data['weight'])),
                    'order': std_data['num'],
                    'is_active': True,
                },
            )

            ind_order = 0
            for sub in std_data['sub_standards']:
                sub_code = sub['code']
                sub_title = sub['title']
                sub_desc = sub.get('description', '')
                evidences = sub.get('evidences', [])
                ev_summary = ' | '.join(evidences[:3])
                if len(evidences) > 3:
                    ev_summary += f" (+{len(evidences) - 3} وثائق أخرى في قائمة الأدلة)"

                # Seed indicators under this sub-standard
                for ind in sub['indicators']:
                    ind_order += 1
                    OpeningReadinessIndicator.objects.update_or_create(
                        code=ind['code'],
                        defaults={
                            'standard': std_obj,
                            'sub_standard_code': sub_code,
                            'sub_standard_title': sub_title,
                            'sub_standard_description': sub_desc,
                            'title': ind['title'],
                            'max_score': Decimal(str(ind['max_score'])),
                            'is_critical_veto': bool(ind.get('is_critical_veto', False)),
                            'facility_group': ind.get('facility_group', OpeningReadinessIndicator.FacilityGroup.NONE),
                            'entity_scope': OpeningReadinessIndicator.EntityScope.BACHELOR_PROGRAM,
                            'academic_sector': ind.get('academic_sector', AcademicSector.GENERAL),
                            'suggested_evidences': ev_summary,
                            'is_mandatory': True,
                            'is_active': True,
                            'order': ind_order,
                        },
                    )

                # Seed official numbered evidences under this sub-standard
                for ev_idx, ev_text in enumerate(evidences, start=1):
                    ev_code = f"EV-{sub_code}-{ev_idx:02d}"
                    OpeningRequiredEvidence.objects.update_or_create(
                        code=ev_code,
                        defaults={
                            'standard': std_obj,
                            'sub_standard_code': sub_code,
                            'sub_standard_title': sub_title,
                            'title': ev_text,
                            'facility_group': sub.get('facility_group', OpeningReadinessIndicator.FacilityGroup.NONE),
                            'academic_sector': sub.get('academic_sector', AcademicSector.GENERAL),
                            'order': ev_idx,
                            'is_active': True,
                        },
                    )


def _infer_facility_track(program_facility_track=None, academic_sector=None):
    Track = OpeningRequest.ProgramFacilityTrack
    if program_facility_track and program_facility_track in dict(Track.choices):
        return program_facility_track
    if academic_sector == AcademicSector.ENGINEERING_TECH:
        return Track.ENGINEERING_TECH
    if academic_sector == AcademicSector.MEDICAL_HEALTH:
        return Track.MEDICAL_HEALTH
    if academic_sector == AcademicSector.HUMANITIES_ADMIN:
        return Track.HUMANITIES_ADMIN
    return Track.GENERAL_SCIENTIFIC


def _allowed_facility_groups(program_facility_track, has_labs=True):
    FG = OpeningReadinessIndicator.FacilityGroup
    Track = OpeningRequest.ProgramFacilityTrack

    allowed = [FG.NONE, FG.CLASSROOMS, FG.OTHER_FACILITY]
    if has_labs:
        allowed.append(FG.LABS)

    if program_facility_track == Track.ENGINEERING_TECH:
        allowed.append(FG.WORKSHOPS_ENG)
    elif program_facility_track == Track.AGRICULTURAL:
        allowed.append(FG.FARMS_AGRI)
    elif program_facility_track in (Track.MEDICAL_HEALTH, Track.MEDICAL_SURGERY):
        allowed.append(FG.HOSPITALS_MED)
    return allowed


def get_indicators_for_entity_type(
    entity_type=None,
    academic_sector=None,
    program_facility_track=None,
    has_labs=True,
):
    """
    Returns the exact active OpeningReadinessIndicators from the 2023 Program Establishment Guide
    matching (program_facility_track, has_labs):
      - All indicators of Standards 1, 2, 3, 4, 5, 7, 8
      - Standard 6 baseline + LABS (if has_labs) + ONE sector-specific sub-standard
        (6-4 Workshops for Engineering / 6-9 Farms for Agricultural / 6-10 Hospitals for Medical).
    """
    ensure_opening_standards_seeded()
    track = _infer_facility_track(program_facility_track, academic_sector)
    allowed_fg = _allowed_facility_groups(track, has_labs=has_labs)

    return OpeningReadinessIndicator.objects.select_related('standard').filter(
        is_active=True,
        standard__is_active=True,
        facility_group__in=allowed_fg,
    ).order_by('standard__order', 'order', 'code')


def get_evidences_for_program(
    academic_sector=None,
    program_facility_track=None,
    has_labs=True,
):
    """
    Returns the exact active OpeningRequiredEvidence items (~175–180 items)
    matching (program_facility_track, has_labs).
    """
    ensure_opening_standards_seeded()
    track = _infer_facility_track(program_facility_track, academic_sector)
    allowed_fg = _allowed_facility_groups(track, has_labs=has_labs)

    return OpeningRequiredEvidence.objects.select_related('standard').filter(
        is_active=True,
        standard__is_active=True,
        facility_group__in=allowed_fg,
    ).order_by('standard__order', 'sub_standard_code', 'order', 'code')
